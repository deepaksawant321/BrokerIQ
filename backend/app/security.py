import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta

import jwt

from .config import get_settings

_s = get_settings()
# Dev fallback only: random per-process secret (tokens die on restart). Production must set JWT_SECRET.
_SECRET = _s.jwt_secret or secrets.token_urlsafe(48)
if _s.environment != "dev" and not _s.jwt_secret:
    raise RuntimeError("JWT_SECRET must be set when ENVIRONMENT != dev")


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


def create_token(user_id: int, role: str) -> str:
    exp = datetime.utcnow() + timedelta(minutes=_s.jwt_minutes)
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
