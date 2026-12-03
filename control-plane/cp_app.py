"""BrokerIQ control plane: an operator console for the fleet of dedicated instances (provision, health, verify, upgrade,
decommission, operator accounts). It is a SEPARATE service with its own operator accounts and audit log - it is not part of
any customer's instance and customers never reach it. Run it on the operator's own network (default bind 127.0.0.1).

Security design
* Named operator accounts (cp_auth.py), roles admin / operator / viewer. Sign-in is password -> (forced password change) ->
  (first-time authenticator enrolment) -> TOTP or one-time recovery code. MFA is mandatory; nobody gets a session without it.
* Session = HMAC-signed httpOnly SameSite=Strict cookie (30 min) carrying the account's `epoch`; deactivating, re-roling,
  resetting a password or MFA bumps the epoch, so existing sessions die on their next request. Role is read from the DB each time.
* Throttles: 5 failures per IP / 10 min (429) and 5 failures per account -> 15 min lock. Writes need `X-CP-Request: 1`.
* Optional OIDC single sign-on (cp_sso.py): authorization code + PKCE, IdP identity bound to a pre-registered operator, no
  auto-provisioning, roles stay local. `sso_only` accounts cannot use a password at all.
* Instance secrets (.env, database URLs, keys) are never returned or logged. A new instance's first admin password is shown once.
* Every state-changing action is appended to instances/_control/audit.jsonl with the operator's username and role.
* Destructive actions need explicit confirmation: upgrade -> confirm_backup, decommission -> typed slug (admin only).
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import instances as fleet  # noqa: E402
import provision_instance as prov  # noqa: E402
import cp_auth as auth  # noqa: E402
import cp_sso as sso  # noqa: E402
from cp_auth import cp_dir  # noqa: E402

SESSION_SECONDS, PENDING_SECONDS = 30 * 60, 10 * 60
LOGIN_LIMIT, LOGIN_WINDOW = 5, 600
_fail: dict[str, list[float]] = {}
_audit_lock = threading.Lock()
_slug_locks: dict[str, threading.Lock] = {}


# ---------------------------------------------------------------- sessions
_secret_cache: dict[str, str] = {}


def _session_secret() -> str:
    f = cp_dir() / "session.key"
    key = str(f)
    if key not in _secret_cache:
        if not f.exists():
            f.write_text(secrets.token_hex(32), encoding="utf-8")
            prov._private(f)
        _secret_cache[key] = f.read_text(encoding="utf-8").strip()
    return _secret_cache[key]


def _sign(payload: dict) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return body + "." + hmac.new(_session_secret().encode(), body.encode(), hashlib.sha256).hexdigest()


def _unsign(token: str) -> dict | None:
    body, _, sig = token.partition(".")
    if not hmac.compare_digest(sig, hmac.new(_session_secret().encode(), body.encode(), hashlib.sha256).hexdigest()):
        return None
    try:
        p = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except ValueError:
        return None
    return p if p.get("exp", 0) > time.time() else None


def _account(request: Request, kind: str):
    """The live account row behind a signed cookie of the given kind, or 401. Revoked epochs and disabled accounts fail here."""
    tok = request.cookies.get("cp_session" if kind == "session" else "cp_pending")
    p = _unsign(tok) if tok else None
    try:
        row = auth.get(p["u"]) if p and p.get("k") == kind else None
    except auth.AuthError as e:
        raise HTTPException(503, str(e))
    if not row or not row["active"] or row["epoch"] != p["ep"]:
        raise HTTPException(401, "Sign in required")
    return row


def operator(request: Request) -> dict:
    row = _account(request, "session")
    if request.method not in ("GET", "HEAD") and request.headers.get("X-CP-Request") != "1":
        raise HTTPException(403, "Missing X-CP-Request header")
    return {"user": row["username"], "role": row["role"]}


def need(*roles: str):
    def dep(op: dict = Depends(operator)) -> dict:
        if op["role"] not in roles:
            raise HTTPException(403, f"Requires role: {' or '.join(roles)}")
        return op
    return dep


def pending(request: Request):
    if request.headers.get("X-CP-Request") != "1":
        raise HTTPException(403, "Missing X-CP-Request header")
    return _account(request, "pending")


def _set_cookie(response: Response, name: str, payload: dict, seconds: int, path: str) -> None:
    response.set_cookie(name, _sign({**payload, "exp": time.time() + seconds, "n": secrets.token_hex(4)}), max_age=seconds,
                        httponly=True, samesite="strict", secure=os.environ.get("CP_SECURE_COOKIES") == "1", path=path)


def audit(actor: str, action: str, slug: str | None, result: str, request: Request | None = None) -> None:
    try:
        row = auth.get(actor)
    except auth.AuthError:
        row = None
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "actor": actor, "role": row["role"] if row else None,
           "action": action, "instance": slug, "result": result, "ip": request.client.host if request and request.client else None}
    with _audit_lock, open(cp_dir() / "audit.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")


# ---------------------------------------------------------------- instance helpers
def _meta(slug: str) -> dict:
    if not prov.SLUG.match(slug):
        raise HTTPException(404, "No such instance")
    try:
        meta, _ = fleet.load(slug)
    except SystemExit:
        raise HTTPException(404, "No such instance")
    return meta


def _probe(meta: dict) -> dict:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{meta['api_port']}/api/health", timeout=1.5) as r:
            body = json.loads(r.read())
        return {"reachable": True, "identity_ok": body.get("instance_id") == meta["instance_id"],
                "llm_mode": body.get("llm_mode"), "environment": body.get("environment")}
    except Exception:  # noqa: BLE001 - any failure just means "not reachable"
        return {"reachable": False, "identity_ok": None}


def _public(meta: dict, health: dict | None = None) -> dict:
    keep = ("slug", "instance_id", "name", "environment", "api_port", "ui_port", "database", "created_at")
    out = {k: meta[k] for k in keep}
    if health is not None:
        out["health"] = health
    return out


def _lock(slug: str) -> threading.Lock:
    return _slug_locks.setdefault(slug, threading.Lock())


def _run(slug: str, kind: str, timeout: int) -> tuple[bool, str]:
    meta, env = fleet.load(slug)
    if kind == "upgrade":
        cmd, cwd = [sys.executable, "-m", "alembic", "upgrade", "head"], ROOT
    else:
        cmd, cwd = [sys.executable, "-c", fleet._VERIFY], ROOT / "backend"
    try:
        r = subprocess.run(cmd, cwd=cwd, env=fleet.child_env(env), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"{kind} timed out after {timeout}s"
    if r.returncode == 0:
        return True, "ok"
    last = ((r.stderr or r.stdout).strip().splitlines() or ["failed"])[-1]
    return False, last[:300]  # last line only; child output could contain connection details


# ---------------------------------------------------------------- API
app = FastAPI(title="BrokerIQ control plane", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'"
    return resp


@app.get("/")
def page():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/static/app.js")
def script():
    return FileResponse(Path(__file__).parent / "static" / "app.js", media_type="text/javascript")


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def _issue_session(response: Response, row) -> None:
    response.delete_cookie("cp_pending", path="/cp")
    _set_cookie(response, "cp_session", {"u": row["username"], "ep": auth.get(row["username"])["epoch"], "k": "session"},
                SESSION_SECONDS, "/")


def _issue_pending(response: Response, username: str) -> str:
    row = auth.get(username)
    _set_cookie(response, "cp_pending", {"u": username, "ep": row["epoch"], "k": "pending"}, PENDING_SECONDS, "/cp")
    return auth.stage(row)


def _check_ip_limit(request: Request) -> list[float]:
    now = time.time()
    recent = [t for t in _fail.get(_ip(request), []) if now - t < LOGIN_WINDOW]
    if len(recent) >= LOGIN_LIMIT:
        raise HTTPException(429, "Too many failed sign-ins from this address; try again later")
    return recent


def _fail_ip(request: Request, recent: list[float]) -> None:
    _fail[_ip(request)] = recent + [time.time()]


class LoginIn(BaseModel):
    user: str
    password: str


@app.post("/cp/login")
def login(body: LoginIn, request: Request, response: Response):
    """Step 1 of 2+: password. Success gives a short-lived *pending* cookie and says what is still required
    (change_password -> enrol -> mfa). No session exists until the second factor is accepted."""
    recent = _check_ip_limit(request)
    try:
        row = auth.get(body.user)
    except auth.AuthError as e:
        raise HTTPException(503, str(e))
    if auth.locked(row):
        audit(body.user[:40], "login_blocked", None, "locked", request)
        raise HTTPException(429, "Account temporarily locked after repeated failures; try again in 15 minutes")
    ok = auth.verify_password(row, body.password) and bool(row and row["active"])
    if not ok:
        _fail_ip(request, recent)
        if row:
            auth.register_failure(row["username"])
        audit(body.user[:40], "login_failed", None, "denied", request)
        raise HTTPException(401, "Invalid credentials")
    if row["sso_only"]:
        audit(row["username"], "login_blocked", None, "account requires SSO", request)
        raise HTTPException(403, "This account must sign in with SSO")
    _fail.pop(_ip(request), None)
    return {"next": _issue_pending(response, row["username"])}


class NewPasswordIn(BaseModel):
    new_password: str


@app.post("/cp/auth/password")
def first_password(body: NewPasswordIn, request: Request, response: Response, row=Depends(pending)):
    if auth.stage(row) != "change_password":
        raise HTTPException(409, "No password change is required")
    try:
        auth.set_password(row["username"], body.new_password, must_change=False)
    except auth.AuthError as e:
        raise HTTPException(422, str(e))
    audit(row["username"], "password_changed", None, "ok", request)
    return {"next": _issue_pending(response, row["username"])}


@app.post("/cp/auth/mfa/enrol")
def enrol(row=Depends(pending)):
    if auth.stage(row) != "enrol":
        raise HTTPException(409, "Authenticator enrolment is not required")
    secret = auth.start_enrolment(row["username"])
    return {"secret": secret, "otpauth_uri": auth.otpauth_uri(row["username"], secret)}


class CodeIn(BaseModel):
    code: str = Field(max_length=32)


@app.post("/cp/auth/mfa/verify")
def mfa_verify(body: CodeIn, request: Request, response: Response, row=Depends(pending)):
    recent = _check_ip_limit(request)
    user, st = row["username"], auth.stage(row)
    if st == "change_password":
        raise HTTPException(409, "Change your password first")
    if auth.locked(row):
        raise HTTPException(429, "Account temporarily locked after repeated failures; try again in 15 minutes")
    codes = None
    if st == "enrol":
        codes = auth.finish_enrolment(user, body.code)
        ok = codes is not None
    else:
        kind = auth.check_second_factor(user, body.code)
        ok = kind is not None
        if kind == "recovery":
            audit(user, "recovery_code_used", None, f"{auth.recovery_left(user)} left", request)
    if not ok:
        _fail_ip(request, recent)
        auth.register_failure(user)
        audit(user, "mfa_failed", None, "denied", request)
        raise HTTPException(401, "That code was not accepted")
    _fail.pop(_ip(request), None)
    auth.register_success(user)
    _issue_session(response, auth.get(user))
    audit(user, "login", None, "ok", request)
    live = auth.get(user)
    out = {"user": user, "role": live["role"]}
    if codes:
        out["recovery_codes"] = codes
        audit(user, "mfa_enrolled", None, "ok", request)
    return out


# ---------------------------------------------------------------- SSO (OpenID Connect)
def _sso_cfg() -> dict | None:
    try:
        return sso.config()
    except sso.SSOError:
        return None


def _sso_redirect(error: str | None = None) -> RedirectResponse:
    r = RedirectResponse("/" + (f"?sso_error={error}" if error else ""), status_code=303)
    r.delete_cookie("cp_sso", path="/cp/sso")
    return r


@app.get("/cp/sso/config")
def sso_config():
    cfg = _sso_cfg()
    return {"enabled": bool(cfg), "name": cfg["name"] if cfg else None}


@app.get("/cp/sso/start")
def sso_start(request: Request):
    cfg = _sso_cfg()
    if not cfg:
        raise HTTPException(404, "SSO is not configured")
    try:
        url, saved = sso.start(cfg)
    except sso.SSOError as e:
        audit("sso", "sso_failed", None, e.detail, request)
        return _sso_redirect(e.code)
    r = RedirectResponse(url, status_code=302)
    # Lax (not Strict): the identity provider sends the browser back with a cross-site top-level GET, which must carry this cookie.
    r.set_cookie("cp_sso", _sign({**saved, "k": "sso", "exp": time.time() + PENDING_SECONDS}), max_age=PENDING_SECONDS, httponly=True,
                 samesite="lax", secure=os.environ.get("CP_SECURE_COOKIES") == "1", path="/cp/sso")
    return r


@app.get("/cp/sso/callback")
def sso_callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
    def fail(public: str, detail: str, actor: str = "sso"):
        audit(actor, "sso_failed", None, detail[:200], request)
        return _sso_redirect(public)

    cfg = _sso_cfg()
    if not cfg:
        raise HTTPException(404, "SSO is not configured")
    try:
        recent = _check_ip_limit(request)
    except HTTPException:
        return _sso_redirect("throttled")
    saved = _unsign(request.cookies.get("cp_sso") or "")
    if not saved or saved.get("k") != "sso":
        return fail("expired", "state cookie missing or expired")
    if error:
        return fail("denied", "identity provider returned an error")  # never echo IdP-supplied text
    if not code or not state or not hmac.compare_digest(state, saved["state"]):
        _fail_ip(request, recent)
        return fail("failed", "state mismatch")
    try:
        claims = sso.complete(cfg, code, saved)
    except sso.SSOError as e:
        _fail_ip(request, recent)
        return fail(e.code, e.detail)
    verified = claims.get("email_verified") in (True, "true") or cfg["trust_email"]
    row, why = auth.find_for_sso(cfg["issuer"], claims["sub"], claims.get("email"), bool(verified))
    if row is None:
        _fail_ip(request, recent)
        return fail("not_linked" if why != "identity_conflict" else "denied", f"no operator for this identity ({why})")
    if not row["active"]:
        return fail("denied", "account is deactivated", row["username"])
    if why == "bound":
        audit(row["username"], "sso_bound", None, "first SSO sign-in linked the account", request)
    _fail.pop(_ip(request), None)
    auth.register_success(row["username"])
    resp = _sso_redirect()
    _issue_session(resp, row)
    audit(row["username"], "login", None, "ok (sso)", request)
    return resp


@app.post("/cp/logout")
def logout(response: Response, request: Request, op: dict = Depends(operator)):
    response.delete_cookie("cp_session", path="/")
    audit(op["user"], "logout", None, "ok", request)
    return {"ok": True}


@app.get("/cp/me")
def me(op: dict = Depends(operator)):
    return {"user": op["user"], "role": op["role"]}


class ChangePwIn(BaseModel):
    current_password: str
    new_password: str


@app.post("/cp/me/password")
def change_password(body: ChangePwIn, request: Request, response: Response, op: dict = Depends(operator)):
    row = auth.get(op["user"])
    if not auth.verify_password(row, body.current_password):
        audit(op["user"], "password_change", None, "denied", request)
        raise HTTPException(401, "Current password is wrong")
    try:
        auth.set_password(op["user"], body.new_password, must_change=False)
    except auth.AuthError as e:
        raise HTTPException(422, str(e))
    response.delete_cookie("cp_session", path="/")  # every session of this account (this one too) is now revoked
    audit(op["user"], "password_changed", None, "ok", request)
    return {"ok": True, "note": "All your sessions were signed out; sign in again."}


# ---------------------------------------------------------------- operator administration (admin only)
@app.get("/cp/operators")
def operators(op: dict = Depends(need("admin"))):
    return auth.list_all()


class NewOperatorIn(BaseModel):
    username: str
    role: str
    sso_email: str | None = Field(default=None, max_length=200)
    sso_only: bool = False


@app.post("/cp/operators", status_code=201)
def add_operator(body: NewOperatorIn, request: Request, op: dict = Depends(need("admin"))):
    if body.sso_only and not (body.sso_email and _sso_cfg()):
        raise HTTPException(422, "SSO-only needs an SSO e-mail and SSO configured on this console")
    try:
        pw = auth.create(body.username, body.role, op["user"])
        if body.sso_email:
            auth.set_sso(body.username, email=body.sso_email, only=body.sso_only or None)
    except auth.AuthError as e:
        raise HTTPException(409 if "exists" in str(e) else 422, str(e))
    audit(op["user"], "operator_created", body.username, f"role={body.role}" + (" sso" if body.sso_email else ""), request)
    if body.sso_only:
        return {"username": body.username, "role": body.role, "note": "This person signs in with SSO only (no password was issued)."}
    return {"username": body.username, "role": body.role, "temporary_password": pw,
            "note": "Shown once. They must change it and enrol an authenticator at first sign-in."}


class PatchOperatorIn(BaseModel):
    role: str | None = None
    active: bool | None = None
    sso_email: str | None = Field(default=None, max_length=200)  # "" clears the e-mail and the binding
    sso_only: bool | None = None


def _target(username: str, op: dict):
    row = auth.get(username) if auth.USERNAME.match(username) else None
    if not row:
        raise HTTPException(404, "No such operator")
    return row


@app.patch("/cp/operators/{username}")
def patch_operator(username: str, body: PatchOperatorIn, request: Request, op: dict = Depends(need("admin"))):
    row = _target(username, op)
    if username == op["user"] and (body.role is not None or body.active is not None):
        raise HTTPException(409, "You cannot change your own role or active state")
    loses_admin = row["role"] == "admin" and row["active"] and (body.role not in (None, "admin") or body.active is False)
    if loses_admin and auth.active_admins() <= 1:
        raise HTTPException(409, "This is the last active admin")
    if body.sso_only is True and not _sso_cfg():
        raise HTTPException(422, "SSO is not configured on this console")
    if body.sso_only is True and username == op["user"]:
        raise HTTPException(409, "You cannot require SSO for your own account")
    try:
        auth.update(username, body.role, body.active)
        if body.sso_email is not None:
            auth.set_sso(username, email=body.sso_email or None, clear_email=body.sso_email == "")
        if body.sso_only is not None:
            auth.set_sso(username, only=body.sso_only)
    except auth.AuthError as e:
        raise HTTPException(422, str(e))
    changed = {k: v for k, v in body.model_dump(exclude_none=True).items() if k != "sso_email"}
    if body.sso_email is not None:
        changed["sso_email"] = "cleared" if body.sso_email == "" else "set"  # the address itself stays out of the log
    audit(op["user"], "operator_updated", username, json.dumps(changed), request)
    return {"ok": True}


@app.post("/cp/operators/{username}/reset-password")
def reset_pw(username: str, request: Request, op: dict = Depends(need("admin"))):
    _target(username, op)
    pw = auth.reset_password(username)
    audit(op["user"], "operator_password_reset", username, "ok", request)
    return {"temporary_password": pw, "note": "Shown once. Their sessions were signed out and they must choose a new password."}


@app.post("/cp/operators/{username}/reset-mfa")
def reset_mfa(username: str, request: Request, op: dict = Depends(need("admin"))):
    _target(username, op)
    if username == op["user"]:
        raise HTTPException(409, "Ask another admin to reset your authenticator")
    auth.reset_mfa(username)
    audit(op["user"], "operator_mfa_reset", username, "ok", request)
    return {"ok": True, "note": "Their sessions were signed out; they enrol a new authenticator at next sign-in."}


@app.get("/cp/instances")
def list_instances(op: dict = Depends(operator)):
    metas = [fleet.load(s)[0] for s in fleet.slugs(None)]
    with ThreadPoolExecutor(max_workers=8) as ex:
        healths = list(ex.map(_probe, metas))
    return [_public(m, h) for m, h in zip(metas, healths)]


@app.get("/cp/instances/{slug}")
def one(slug: str, op: dict = Depends(operator)):
    m = _meta(slug)
    return _public(m, _probe(m))


@app.post("/cp/instances/{slug}/verify")
def verify(slug: str, request: Request, op: dict = Depends(need("admin", "operator"))):
    _meta(slug)
    ok, msg = _run(slug, "verify", 60)
    audit(op["user"], "verify", slug, "ok" if ok else "failed", request)
    return {"ok": ok, "message": msg}


class ProvisionIn(BaseModel):
    slug: str
    name: str = Field(min_length=2, max_length=120)
    admin_email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    database_url: str | None = Field(default=None, max_length=1000)
    environment: str = Field(default="prod", pattern="^(prod|staging)$")


@app.post("/cp/instances", status_code=201)
def provision(body: ProvisionIn, request: Request, op: dict = Depends(need("admin", "operator"))):
    if not prov.SLUG.match(body.slug):
        raise HTTPException(422, "slug must be 3-32 chars: lowercase letters, digits and '-', starting with a letter")
    if body.database_url and not body.database_url.startswith(("mssql+pyodbc:", "sqlite:")):
        raise HTTPException(422, "database_url must be an mssql+pyodbc: or sqlite: URL")
    with _lock(body.slug):
        try:
            d = prov.provision(body.slug, body.name, body.admin_email, body.database_url, body.environment)
        except SystemExit as e:  # provisioning reports user-facing problems this way
            audit(op["user"], "provision", body.slug, "failed", request)
            raise HTTPException(409, str(e).replace(str(prov.instances_dir()), "<instances>"))
    pw = [l.split(": ", 1)[1] for l in (d / "credentials.txt").read_text(encoding="utf-8").splitlines() if l.startswith("password")][0]
    audit(op["user"], "provision", body.slug, "ok", request)
    return {**_public(fleet.load(body.slug)[0]), "first_admin_email": body.admin_email, "first_admin_password": pw,
            "note": "Shown once here; also stored in the instance's credentials.txt. Rotate it after first sign-in."}


class UpgradeIn(BaseModel):
    confirm_backup: bool = False


@app.post("/cp/instances/{slug}/upgrade")
def upgrade(slug: str, body: UpgradeIn, request: Request, op: dict = Depends(need("admin", "operator"))):
    _meta(slug)
    if not body.confirm_backup:
        raise HTTPException(422, "Confirm that a backup of this instance's database exists (confirm_backup: true)")
    if not _lock(slug).acquire(blocking=False):
        raise HTTPException(409, "Another operation is running on this instance")
    try:
        ok, msg = _run(slug, "upgrade", 300)
    finally:
        _lock(slug).release()
    audit(op["user"], "upgrade", slug, "ok" if ok else "failed", request)
    return {"ok": ok, "message": msg}


class DecommIn(BaseModel):
    confirm_slug: str


@app.post("/cp/instances/{slug}/decommission")
def decommission(slug: str, body: DecommIn, request: Request, op: dict = Depends(need("admin"))):
    meta = _meta(slug)
    if body.confirm_slug != slug:
        raise HTTPException(422, "Type the instance slug to confirm")
    if _probe(meta)["reachable"]:
        raise HTTPException(409, f"Instance still answers on port {meta['api_port']}: stop it first")
    with _lock(slug):
        dest = prov.instances_dir() / "_archived" / f"{slug}-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}"
        dest.parent.mkdir(exist_ok=True)
        shutil.move(str(prov.instances_dir() / slug), str(dest))
    audit(op["user"], "decommission", slug, "archived", request)
    return {"ok": True, "archived_to": f"_archived/{dest.name}",
            "note": "Moved aside, NOT deleted: the database, recordings and keys still exist. Delete them per your retention policy."}


@app.get("/cp/audit")
def audit_log(limit: int = 100, op: dict = Depends(operator)):
    f = cp_dir() / "audit.jsonl"
    lines = f.read_text(encoding="utf-8").splitlines()[-max(1, min(limit, 500)):] if f.exists() else []
    return [json.loads(l) for l in reversed(lines)]
