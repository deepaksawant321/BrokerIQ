"""Operator accounts for the control plane: salted PBKDF2 passwords, mandatory TOTP (RFC 6238) MFA, one-time recovery
codes, per-account lockout and instant session revocation (`epoch`). Stdlib + `cryptography` only.

Storage: instances/_control/operators.db (SQLite, owner-only). TOTP secrets are Fernet-encrypted with instances/_control/totp.key,
so a copy of the database alone does not reveal them; the key file is on the same host (this is not an HSM).
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import struct
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sys

from cryptography.fernet import Fernet

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import provision_instance as prov  # noqa: E402

ITERS = 600_000
ROLES = ("admin", "operator", "viewer")
USERNAME = re.compile(r"^[a-z][a-z0-9._-]{2,31}$")
PW_MIN = 12
LOCK_AFTER, LOCK_SECONDS = 5, 15 * 60
RECOVERY_CODES = 8
_db_lock = threading.RLock()
_DUMMY = (b"\x00" * 16, hashlib.pbkdf2_hmac("sha256", b"x", b"\x00" * 16, ITERS).hex())


class AuthError(Exception):
    """Safe-to-show message."""


def cp_dir() -> Path:
    d = prov.instances_dir() / "_control"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- storage
_SCHEMA = """CREATE TABLE IF NOT EXISTS operators(
 username TEXT PRIMARY KEY, role TEXT NOT NULL, pw_salt TEXT NOT NULL, pw_hash TEXT NOT NULL, pw_iters INTEGER NOT NULL,
 must_change INTEGER NOT NULL DEFAULT 1, totp_secret TEXT, totp_pending TEXT, totp_enabled INTEGER NOT NULL DEFAULT 0,
 last_step INTEGER NOT NULL DEFAULT 0, recovery TEXT NOT NULL DEFAULT '[]', active INTEGER NOT NULL DEFAULT 1,
 epoch INTEGER NOT NULL DEFAULT 0, failed INTEGER NOT NULL DEFAULT 0, locked_until REAL NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, created_by TEXT NOT NULL, last_login TEXT,
 sso_email TEXT, sso_issuer TEXT, sso_sub TEXT, sso_only INTEGER NOT NULL DEFAULT 0)"""
_SSO_COLUMNS = {"sso_email": "TEXT", "sso_issuer": "TEXT", "sso_sub": "TEXT", "sso_only": "INTEGER NOT NULL DEFAULT 0"}


def _migrate(c) -> None:
    have = {r[1] for r in c.execute("PRAGMA table_info(operators)")}
    for col, typ in _SSO_COLUMNS.items():  # databases created before SSO support gain the columns in place
        if col not in have:
            c.execute(f"ALTER TABLE operators ADD COLUMN {col} {typ}")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_operators_sso ON operators(sso_issuer, sso_sub) WHERE sso_sub IS NOT NULL")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_operators_sso_email ON operators(lower(sso_email)) WHERE sso_email IS NOT NULL")


@contextmanager
def conn():
    path = cp_dir() / "operators.db"
    fresh = not path.exists()
    legacy = cp_dir() / "admin.json"
    if fresh and not legacy.exists():
        raise AuthError("Control plane is not initialised: run `python scripts/control_plane.py init`")
    with _db_lock:
        c = sqlite3.connect(path)
        c.row_factory = sqlite3.Row
        try:
            c.execute(_SCHEMA)
            _migrate(c)
            if fresh:
                prov._private(path)
                if legacy.exists():  # single shared login from the first control-plane release -> first admin account
                    j = json.loads(legacy.read_text(encoding="utf-8"))
                    c.execute("INSERT INTO operators(username,role,pw_salt,pw_hash,pw_iters,must_change,created_at,created_by) "
                              "VALUES(?,?,?,?,?,0,?,?)", (j["user"], "admin", j["salt"], j["hash"], j["iters"], _now(), "migration"))
                    legacy.rename(legacy.with_suffix(".json.migrated"))
            yield c
            c.commit()
        finally:
            c.close()


def init_store() -> None:
    """Create the (empty) operator store. Only the CLI `init` calls this; the web service never creates it."""
    path = cp_dir() / "operators.db"
    if not path.exists():
        c = sqlite3.connect(path)
        c.execute(_SCHEMA)
        c.commit()
        c.close()
        prov._private(path)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get(username: str) -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("SELECT * FROM operators WHERE username=?", (username,)).fetchone()


def list_all() -> list[dict]:
    with conn() as c:
        rows = c.execute("SELECT * FROM operators ORDER BY username").fetchall()
    return [public(r) for r in rows]


def public(r) -> dict:
    return {"username": r["username"], "role": r["role"], "active": bool(r["active"]), "mfa_enabled": bool(r["totp_enabled"]),
            "must_change_password": bool(r["must_change"]), "locked": r["locked_until"] > time.time(),
            "created_at": r["created_at"], "created_by": r["created_by"], "last_login": r["last_login"],
            "sso_email": r["sso_email"], "sso_bound": r["sso_sub"] is not None, "sso_only": bool(r["sso_only"])}


# ---------------------------------------------------------------- passwords
def _hash(pw: str, salt: bytes, iters: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, iters).hex()


def check_password_policy(pw: str, username: str = "") -> None:
    if len(pw) < PW_MIN:
        raise AuthError(f"Password must be at least {PW_MIN} characters")
    if username and username.lower() in pw.lower():
        raise AuthError("Password must not contain the username")
    if len(set(pw)) < 5:
        raise AuthError("Password is too repetitive")


def verify_password(row, pw: str) -> bool:
    """Always performs one PBKDF2 so unknown users cost the same as known ones."""
    salt, hh, iters = (bytes.fromhex(row["pw_salt"]), row["pw_hash"], row["pw_iters"]) if row else (_DUMMY[0], _DUMMY[1], ITERS)
    ok = hmac.compare_digest(_hash(pw, salt, iters), hh)
    return ok and row is not None


def temp_password() -> str:
    return secrets.token_urlsafe(15)


def create(username: str, role: str, created_by: str, password: str | None = None) -> str:
    """New account with a TEMPORARY password (must be changed at first sign-in) and no MFA yet. Returns the temp password."""
    if not USERNAME.match(username):
        raise AuthError("Username: 3-32 chars, lowercase letters, digits, . _ -, starting with a letter")
    if role not in ROLES:
        raise AuthError("Unknown role")
    pw, salt = password or temp_password(), secrets.token_bytes(16)
    with conn() as c:
        if c.execute("SELECT 1 FROM operators WHERE username=?", (username,)).fetchone():
            raise AuthError("That username already exists")
        c.execute("INSERT INTO operators(username,role,pw_salt,pw_hash,pw_iters,must_change,created_at,created_by) VALUES(?,?,?,?,?,1,?,?)",
                  (username, role, salt.hex(), _hash(pw, salt, ITERS), ITERS, _now(), created_by))
    return pw


def set_password(username: str, new_pw: str, must_change: bool) -> None:
    check_password_policy(new_pw, username)
    salt = secrets.token_bytes(16)
    with conn() as c:
        c.execute("UPDATE operators SET pw_salt=?,pw_hash=?,pw_iters=?,must_change=?,epoch=epoch+1,failed=0,locked_until=0 WHERE username=?",
                  (salt.hex(), _hash(new_pw, salt, ITERS), ITERS, int(must_change), username))


def reset_password(username: str) -> str:
    pw = temp_password()
    set_password(username, pw, must_change=True)
    return pw


# ---------------------------------------------------------------- lockout / revocation
def locked(row) -> bool:
    return row is not None and row["locked_until"] > time.time()


def register_failure(username: str) -> None:
    with conn() as c:
        r = c.execute("SELECT failed FROM operators WHERE username=?", (username,)).fetchone()
        if not r:
            return
        n = r["failed"] + 1
        if n >= LOCK_AFTER:
            c.execute("UPDATE operators SET failed=0, locked_until=? WHERE username=?", (time.time() + LOCK_SECONDS, username))
        else:
            c.execute("UPDATE operators SET failed=? WHERE username=?", (n, username))


def register_success(username: str) -> None:
    with conn() as c:
        c.execute("UPDATE operators SET failed=0, last_login=? WHERE username=?", (_now(), username))


def revoke_sessions(username: str) -> None:
    with conn() as c:
        c.execute("UPDATE operators SET epoch=epoch+1 WHERE username=?", (username,))


def update(username: str, role: str | None = None, active: bool | None = None) -> None:
    with conn() as c:
        if role is not None:
            if role not in ROLES:
                raise AuthError("Unknown role")
            c.execute("UPDATE operators SET role=?, epoch=epoch+1 WHERE username=?", (role, username))
        if active is not None:
            c.execute("UPDATE operators SET active=?, epoch=epoch+1 WHERE username=?", (int(active), username))


# ---------------------------------------------------------------- SSO identity binding
def find_for_sso(issuer: str, sub: str, email: str | None, email_verified: bool) -> tuple[sqlite3.Row | None, str]:
    """Map a validated IdP identity to an operator. Returns (row, why) where why is 'sub' | 'bound' | a refusal reason.
    Binding happens once, via the e-mail an admin pre-registered, and only when the IdP says that e-mail is verified."""
    with conn() as c:
        r = c.execute("SELECT * FROM operators WHERE sso_issuer=? AND sso_sub=?", (issuer, sub)).fetchone()
        if r:
            return r, "sub"
        if not email or not email_verified:
            return None, "no_verified_email"
        r = c.execute("SELECT * FROM operators WHERE lower(sso_email)=lower(?)", (email,)).fetchone()
        if not r:
            return None, "not_linked"
        if r["sso_sub"] is not None:
            return None, "identity_conflict"  # that account is already bound to a different person at the IdP
        c.execute("UPDATE operators SET sso_issuer=?, sso_sub=? WHERE username=?", (issuer, sub, r["username"]))
        return c.execute("SELECT * FROM operators WHERE username=?", (r["username"],)).fetchone(), "bound"


def set_sso(username: str, email: str | None = None, only: bool | None = None, clear_email: bool = False) -> None:
    """Register/replace/clear the e-mail an operator will sign in with (always drops any existing binding) and/or toggle SSO-only."""
    with conn() as c:
        if clear_email or email is not None:
            new = None if clear_email else email.strip()
            if new is not None and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", new):
                raise AuthError("That does not look like an e-mail address")
            try:
                c.execute("UPDATE operators SET sso_email=?, sso_issuer=NULL, sso_sub=NULL"
                          + (", sso_only=0, epoch=epoch+1" if new is None else "") + " WHERE username=?", (new, username))
            except sqlite3.IntegrityError:
                raise AuthError("Another operator already uses that SSO e-mail")
        if only is not None:
            r = c.execute("SELECT sso_email FROM operators WHERE username=?", (username,)).fetchone()
            if only and not (r and r["sso_email"]):
                raise AuthError("Register an SSO e-mail before requiring SSO")
            c.execute("UPDATE operators SET sso_only=?" + (", epoch=epoch+1" if only else "") + " WHERE username=?", (int(only), username))


def reset_sso(username: str) -> None:
    """Break-glass: forget the binding and the SSO-only requirement (password + MFA sign-in works again)."""
    with conn() as c:
        c.execute("UPDATE operators SET sso_issuer=NULL, sso_sub=NULL, sso_only=0, epoch=epoch+1 WHERE username=?", (username,))


def active_admins() -> int:
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM operators WHERE role='admin' AND active=1").fetchone()[0]


def stage(row) -> str:
    """What this person still has to do before getting a session."""
    if row["must_change"]:
        return "change_password"
    return "mfa" if row["totp_enabled"] else "enrol"


# ---------------------------------------------------------------- TOTP (RFC 6238, SHA-1, 6 digits, 30 s)
def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp_code(secret_b32: str, step: int, digits: int = 6) -> str:
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8))
    h = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return str((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** digits).zfill(digits)


def totp_now(secret_b32: str) -> str:
    return totp_code(secret_b32, int(time.time()) // 30)


def check_totp(secret_b32: str, code: str, last_step: int, now: float | None = None) -> int | None:
    """Accept the current step +-1 (clock drift). A step is usable once: returns the matched step or None."""
    if not re.fullmatch(r"\d{6}", code or ""):
        return None
    cur = int(now if now is not None else time.time()) // 30
    for step in (cur - 1, cur, cur + 1):
        if step > last_step and hmac.compare_digest(totp_code(secret_b32, step), code):
            return step
    return None


def _fernet() -> Fernet:
    f = cp_dir() / "totp.key"
    if not f.exists():
        f.write_bytes(Fernet.generate_key())
        prov._private(f)
    return Fernet(f.read_bytes().strip())


def otpauth_uri(username: str, secret_b32: str) -> str:
    return f"otpauth://totp/BrokerIQ%20control%20plane:{username}?secret={secret_b32}&issuer=BrokerIQ%20control%20plane&digits=6&period=30"


def start_enrolment(username: str) -> str:
    s = new_totp_secret()
    with conn() as c:
        c.execute("UPDATE operators SET totp_pending=? WHERE username=?", (_fernet().encrypt(s.encode()).decode(), username))
    return s


def _recovery_hash(code: str) -> str:
    return hashlib.sha256(code.strip().lower().replace(" ", "").encode()).hexdigest()


def finish_enrolment(username: str, code: str) -> list[str] | None:
    """Verify the first code against the pending secret; on success enable MFA and return fresh recovery codes (shown once)."""
    with conn() as c:
        r = c.execute("SELECT totp_pending FROM operators WHERE username=?", (username,)).fetchone()
        if not r or not r["totp_pending"]:
            return None
        secret = _fernet().decrypt(r["totp_pending"].encode()).decode()
        step = check_totp(secret, code, 0)
        if step is None:
            return None
        codes = [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(RECOVERY_CODES)]
        c.execute("UPDATE operators SET totp_secret=?, totp_pending=NULL, totp_enabled=1, last_step=?, recovery=?, epoch=epoch+1 WHERE username=?",
                  (r["totp_pending"], step, json.dumps([_recovery_hash(x) for x in codes]), username))
    return codes


def check_second_factor(username: str, code: str) -> str | None:
    """TOTP code or a recovery code. Returns 'totp' | 'recovery' | None. Recovery codes are consumed; TOTP steps cannot be replayed."""
    code = (code or "").strip()
    with conn() as c:
        r = c.execute("SELECT totp_secret,last_step,recovery FROM operators WHERE username=? AND totp_enabled=1", (username,)).fetchone()
        if not r:
            return None
        if re.fullmatch(r"\d{6}", code):
            step = check_totp(_fernet().decrypt(r["totp_secret"].encode()).decode(), code, r["last_step"])
            if step is None:
                return None
            c.execute("UPDATE operators SET last_step=? WHERE username=?", (step, username))
            return "totp"
        h, codes = _recovery_hash(code), json.loads(r["recovery"])
        if h in codes:
            codes.remove(h)
            c.execute("UPDATE operators SET recovery=? WHERE username=?", (json.dumps(codes), username))
            return "recovery"
    return None


def reset_mfa(username: str) -> None:
    with conn() as c:
        c.execute("UPDATE operators SET totp_secret=NULL,totp_pending=NULL,totp_enabled=0,last_step=0,recovery='[]',epoch=epoch+1 WHERE username=?", (username,))


def recovery_left(username: str) -> int:
    r = get(username)
    return len(json.loads(r["recovery"])) if r else 0
