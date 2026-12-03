"""BrokerIQ control plane: an operator console for the fleet of dedicated instances (provision, health, verify, upgrade,
decommission). It is a SEPARATE service with its own operator login and audit log - it is not part of any customer's
instance and customers never reach it. Run it on the operator's own network (default bind 127.0.0.1).

Security design
* Own credentials: PBKDF2-SHA256 hash in instances/_control/admin.json; session = HMAC-signed httpOnly SameSite=Strict
  cookie (30 min). Writes also need the custom header `X-CP-Request: 1` (no CORS is granted, so other sites cannot send it).
* Login throttle: 5 failures per IP per 10 minutes -> 429.
* Instance secrets (.env, database URLs, keys) are never returned by any endpoint or written to the audit log.
  The first admin password of a NEW instance is returned once by the provision call (it is also in credentials.txt).
* Every state-changing action is appended to instances/_control/audit.jsonl (who, what, which instance, result).
* Destructive actions need explicit confirmation in the request body: upgrade -> confirm_backup, decommission -> typed slug.
* This console starts no customer processes; "health" is a read-only probe of each instance's /api/health.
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
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import instances as fleet  # noqa: E402
import provision_instance as prov  # noqa: E402

PBKDF2_ITERS = 600_000
SESSION_SECONDS = 30 * 60
LOGIN_LIMIT, LOGIN_WINDOW = 5, 600
_fail: dict[str, list[float]] = {}
_audit_lock = threading.Lock()
_slug_locks: dict[str, threading.Lock] = {}


def cp_dir() -> Path:
    d = prov.instances_dir() / "_control"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- credentials
def _hash(pw: str, salt: bytes, iters: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, iters).hex()


def init_admin(reset: bool = False) -> str | None:
    """Create the operator login. Returns the generated password (shown once) or None if one already exists."""
    f = cp_dir() / "admin.json"
    if f.exists() and not reset:
        return None
    pw, salt = secrets.token_urlsafe(18), secrets.token_bytes(16)
    f.write_text(json.dumps({"user": "operator", "salt": salt.hex(), "iters": PBKDF2_ITERS, "hash": _hash(pw, salt, PBKDF2_ITERS),
                             "session_secret": secrets.token_hex(32)}), encoding="utf-8")
    prov._private(f)
    return pw


def _admin() -> dict:
    f = cp_dir() / "admin.json"
    if not f.exists():
        raise HTTPException(503, "Control plane is not initialised: run `python scripts/control_plane.py init`")
    return json.loads(f.read_text(encoding="utf-8"))


def _sign(payload: dict, secret: str) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return body + "." + hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def _unsign(token: str, secret: str) -> dict | None:
    body, _, sig = token.partition(".")
    if not hmac.compare_digest(sig, hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()):
        return None
    try:
        p = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except ValueError:
        return None
    return p if p.get("exp", 0) > time.time() else None


def operator(request: Request) -> str:
    tok = request.cookies.get("cp_session")
    p = _unsign(tok, _admin()["session_secret"]) if tok else None
    if not p:
        raise HTTPException(401, "Sign in required")
    if request.method not in ("GET", "HEAD") and request.headers.get("X-CP-Request") != "1":
        raise HTTPException(403, "Missing X-CP-Request header")
    return p["u"]


def audit(actor: str, action: str, slug: str | None, result: str, request: Request | None = None) -> None:
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "actor": actor, "action": action, "instance": slug,
           "result": result, "ip": request.client.host if request and request.client else None}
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


class LoginIn(BaseModel):
    user: str
    password: str


@app.post("/cp/login")
def login(body: LoginIn, request: Request, response: Response):
    ip = request.client.host if request.client else "?"
    now = time.time()
    recent = [t for t in _fail.get(ip, []) if now - t < LOGIN_WINDOW]
    if len(recent) >= LOGIN_LIMIT:
        raise HTTPException(429, "Too many failed sign-ins; try again later")
    a = _admin()
    ok = hmac.compare_digest(body.user, a["user"]) & hmac.compare_digest(
        _hash(body.password, bytes.fromhex(a["salt"]), a["iters"]), a["hash"])  # always hash: no user-enumeration timing
    if not ok:
        _fail[ip] = recent + [now]
        audit(body.user[:40], "login_failed", None, "denied", request)
        raise HTTPException(401, "Invalid credentials")
    _fail.pop(ip, None)
    tok = _sign({"u": a["user"], "exp": now + SESSION_SECONDS, "n": secrets.token_hex(4)}, a["session_secret"])
    response.set_cookie("cp_session", tok, max_age=SESSION_SECONDS, httponly=True, samesite="strict",
                        secure=os.environ.get("CP_SECURE_COOKIES") == "1", path="/")
    audit(a["user"], "login", None, "ok", request)
    return {"user": a["user"]}


@app.post("/cp/logout")
def logout(response: Response, who: str = Depends(operator)):
    response.delete_cookie("cp_session", path="/")
    return {"ok": True}


@app.get("/cp/me")
def me(who: str = Depends(operator)):
    return {"user": who}


@app.get("/cp/instances")
def list_instances(who: str = Depends(operator)):
    metas = [fleet.load(s)[0] for s in fleet.slugs(None)]
    with ThreadPoolExecutor(max_workers=8) as ex:
        healths = list(ex.map(_probe, metas))
    return [_public(m, h) for m, h in zip(metas, healths)]


@app.get("/cp/instances/{slug}")
def one(slug: str, who: str = Depends(operator)):
    m = _meta(slug)
    return _public(m, _probe(m))


@app.post("/cp/instances/{slug}/verify")
def verify(slug: str, request: Request, who: str = Depends(operator)):
    _meta(slug)
    ok, msg = _run(slug, "verify", 60)
    audit(who, "verify", slug, "ok" if ok else "failed", request)
    return {"ok": ok, "message": msg}


class ProvisionIn(BaseModel):
    slug: str
    name: str = Field(min_length=2, max_length=120)
    admin_email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    database_url: str | None = Field(default=None, max_length=1000)
    environment: str = Field(default="prod", pattern="^(prod|staging)$")


@app.post("/cp/instances", status_code=201)
def provision(body: ProvisionIn, request: Request, who: str = Depends(operator)):
    if not prov.SLUG.match(body.slug):
        raise HTTPException(422, "slug must be 3-32 chars: lowercase letters, digits and '-', starting with a letter")
    if body.database_url and not body.database_url.startswith(("mssql+pyodbc:", "sqlite:")):
        raise HTTPException(422, "database_url must be an mssql+pyodbc: or sqlite: URL")
    with _lock(body.slug):
        try:
            d = prov.provision(body.slug, body.name, body.admin_email, body.database_url, body.environment)
        except SystemExit as e:  # provisioning reports user-facing problems this way
            audit(who, "provision", body.slug, "failed", request)
            raise HTTPException(409, str(e).replace(str(prov.instances_dir()), "<instances>"))
    pw = [l.split(": ", 1)[1] for l in (d / "credentials.txt").read_text(encoding="utf-8").splitlines() if l.startswith("password")][0]
    audit(who, "provision", body.slug, "ok", request)
    return {**_public(fleet.load(body.slug)[0]), "first_admin_email": body.admin_email, "first_admin_password": pw,
            "note": "Shown once here; also stored in the instance's credentials.txt. Rotate it after first sign-in."}


class UpgradeIn(BaseModel):
    confirm_backup: bool = False


@app.post("/cp/instances/{slug}/upgrade")
def upgrade(slug: str, body: UpgradeIn, request: Request, who: str = Depends(operator)):
    _meta(slug)
    if not body.confirm_backup:
        raise HTTPException(422, "Confirm that a backup of this instance's database exists (confirm_backup: true)")
    if not _lock(slug).acquire(blocking=False):
        raise HTTPException(409, "Another operation is running on this instance")
    try:
        ok, msg = _run(slug, "upgrade", 300)
    finally:
        _lock(slug).release()
    audit(who, "upgrade", slug, "ok" if ok else "failed", request)
    return {"ok": ok, "message": msg}


class DecommIn(BaseModel):
    confirm_slug: str


@app.post("/cp/instances/{slug}/decommission")
def decommission(slug: str, body: DecommIn, request: Request, who: str = Depends(operator)):
    meta = _meta(slug)
    if body.confirm_slug != slug:
        raise HTTPException(422, "Type the instance slug to confirm")
    if _probe(meta)["reachable"]:
        raise HTTPException(409, f"Instance still answers on port {meta['api_port']}: stop it first")
    with _lock(slug):
        dest = prov.instances_dir() / "_archived" / f"{slug}-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}"
        dest.parent.mkdir(exist_ok=True)
        shutil.move(str(prov.instances_dir() / slug), str(dest))
    audit(who, "decommission", slug, "archived", request)
    return {"ok": True, "archived_to": f"_archived/{dest.name}",
            "note": "Moved aside, NOT deleted: the database, recordings and keys still exist. Delete them per your retention policy."}


@app.get("/cp/audit")
def audit_log(limit: int = 100, who: str = Depends(operator)):
    f = cp_dir() / "audit.jsonl"
    lines = f.read_text(encoding="utf-8").splitlines()[-max(1, min(limit, 500)):] if f.exists() else []
    return [json.loads(l) for l in reversed(lines)]
