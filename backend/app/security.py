import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta

import jwt

from . import secret_source
from .config import get_settings

_s = get_settings()
# Dev fallback only: random per-process secret (tokens die on restart). Production must set JWT_SECRET.
MIN_PROD_SECRET_CHARS = 32


def load_jwt_secret(s) -> str:
    """JWT_SECRET, or JWT_SECRET_FILE / JWT_SECRET_COMMAND (secret_source.py). Non-dev: required and >= 32 chars."""
    value, _ = secret_source.resolve("JWT_SECRET", s.jwt_secret, s.jwt_secret_file, s.jwt_secret_command)
    if s.environment != "dev":
        if not value:
            raise RuntimeError("JWT_SECRET must be set when ENVIRONMENT != dev")
        if len(value) < MIN_PROD_SECRET_CHARS:
            raise RuntimeError(f"JWT secret is too short (need at least {MIN_PROD_SECRET_CHARS} characters)")
    return value or secrets.token_urlsafe(48)


_SECRET = load_jwt_secret(_s)


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return f"pbkdf2${salt.hex()}${dk.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt_hex, dk_hex = stored.split("$")
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt_hex), 200_000)
    return hmac.compare_digest(dk.hex(), dk_hex)


def create_token(user_id: int, role: str, minutes: int | None = None) -> str:
    exp = datetime.utcnow() + timedelta(minutes=minutes or _s.jwt_minutes)
    return jwt.encode({"sub": str(user_id), "role": role, "exp": exp}, _SECRET, algorithm="HS256")


def decode_token(token: str) -> dict:
    return jwt.decode(token, _SECRET, algorithms=["HS256"])


# ---------------------------------------------------------------- PII masking
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?\d[\d -]{8,13}\d)(?!\d)")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")  # Indian PAN style
_ACCT = re.compile(r"\b\d{9,18}\b")


def mask_text(text: str) -> str:
    """Redact PII before text leaves the platform (e.g. to an external LLM) or is logged."""
    text = _EMAIL.sub("[EMAIL]", text)
    text = _PAN.sub("[PAN]", text)
    text = _PHONE.sub("[PHONE]", text)
    return _ACCT.sub("[ACCOUNT]", text)


def mask_email(e: str) -> str:
    u, _, d = e.partition("@")
    return (u[:1] + "***@" + d) if d else "***"


def mask_phone(p: str) -> str:
    return ("*" * max(len(p) - 4, 0)) + p[-4:]


def mask_name(n: str) -> str:
    return " ".join(w[:1] + "***" for w in n.split())


def new_opaque_token() -> tuple[str, str]:
    """(raw value for the cookie, sha256 hex stored server-side)."""
    raw = secrets.token_urlsafe(48)
    return raw, hashlib.sha256(raw.encode()).hexdigest()


def hash_opaque(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()
