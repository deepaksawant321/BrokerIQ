"""Encryption at rest: field-level (PII, transcripts, notes) and file-level (call recordings).

* Algorithm: Fernet (AES-128-CBC + HMAC-SHA256, authenticated) from `cryptography`.
* Keys come from FIELD_ENCRYPTION_KEY, or _FILE / _COMMAND for a secrets manager (see secret_source.py):
  one or more comma-separated Fernet keys. The FIRST key encrypts; ALL keys
  decrypt, which gives zero-downtime rotation (add a new key at the front, run scripts/encrypt_data.py rotate,
  then drop the old key). Generate one with:  python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
* dev only: if no key is configured a key file (.dev_field_key, git-ignored) is created so local data survives
  restarts. Any other ENVIRONMENT refuses to start without a key.
* Fields are stored as "enc:v1:<token>". The plaintext is wrapped with a per-column context label before encryption, so a
  ciphertext copied between columns (email -> phone) fails the context check on read.
* Limits (see docs): protects data at rest and in backups, NOT from the running application or anyone holding the
  key; encrypted columns cannot be searched or sorted in SQL; it complements, not replaces, TDE / disk encryption.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import Text
from sqlalchemy.dialects import mssql
from sqlalchemy.types import TypeDecorator

from . import secret_source
from .config import ROOT, get_settings

PREFIX = "enc:v1:"
_SEP = "\x1f"
_fernet: MultiFernet | None = None


class DecryptionError(Exception):
    pass


def _load_keys() -> list[bytes]:
    s = get_settings()
    raw, source = secret_source.resolve("FIELD_ENCRYPTION_KEY", s.field_encryption_key, s.field_encryption_key_file,
                                        s.field_encryption_key_command)
    if raw:
        return secret_source.validate_fernet_keys(raw)  # fail closed on a malformed key (never echoes it)
    if s.environment != "dev":
        raise RuntimeError("FIELD_ENCRYPTION_KEY must be set when ENVIRONMENT != dev")
    path = Path(os.environ.get("DEV_FIELD_KEY_FILE") or ROOT / ".dev_field_key")
    if not path.exists():
        path.write_bytes(Fernet.generate_key())
    return [path.read_bytes().strip()]


_blind_key: bytes | None = None


def _load_blind_key() -> bytes:
    s = get_settings()
    raw, _ = secret_source.resolve("BLIND_INDEX_KEY", s.blind_index_key, s.blind_index_key_file, s.blind_index_key_command)
    if raw:
        if len(raw) < 32:
            raise secret_source.SecretError("BLIND_INDEX_KEY is too short (use 32+ random characters)")
        return raw.encode()
    if s.environment != "dev":
        raise RuntimeError("BLIND_INDEX_KEY must be set when ENVIRONMENT != dev")
    path = Path(os.environ.get("DEV_BLIND_KEY_FILE") or ROOT / ".dev_blind_key")
    if not path.exists():
        path.write_text(_random_key(), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip().encode()


def _random_key() -> str:
    import secrets
    return secrets.token_urlsafe(48)


def blind_index(value: str) -> str:
    """Deterministic keyed hash (HMAC-SHA256) of a normalised value, for equality lookup of an encrypted column
    (e.g. login by email). Reveals only 'these two rows share a value' to someone holding the DB but not the key.
    Separate key from the Fernet key so rotating one never breaks the other; rotating THIS key means re-running
    `scripts/encrypt_data.py reindex`. Not usable for prefix/partial search."""
    global _blind_key
    if _blind_key is None:
        _blind_key = _load_blind_key()
    return hmac.new(_blind_key, value.strip().lower().encode(), hashlib.sha256).hexdigest()


def _f() -> MultiFernet:
    global _fernet
    if _fernet is None:
        _fernet = MultiFernet([Fernet(k) for k in _load_keys()])
    return _fernet


def reset_keys() -> None:
    """Re-read keys (used by rotation tooling and tests)."""
    global _fernet, _blind_key
    _fernet = None
    _blind_key = None


# ---------------------------------------------------------------------------- fields
def is_encrypted(value: str | None) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def encrypt_str(value: str, ctx: str) -> str:
    return PREFIX + _f().encrypt(f"{ctx}{_SEP}{value}".encode()).decode()


def decrypt_str(token: str, ctx: str) -> str:
    try:
        plain = _f().decrypt(token[len(PREFIX):].encode()).decode()
    except InvalidToken as exc:
        raise DecryptionError(f"cannot decrypt {ctx}: wrong key or tampered data") from exc
    got, _, value = plain.partition(_SEP)
    if got != ctx:
        raise DecryptionError(f"ciphertext context mismatch (expected {ctx}, found {got})")
    return value


def rotate_str(token: str, ctx: str) -> str:
    """Re-encrypt under the primary key."""
    return encrypt_str(decrypt_str(token, ctx), ctx)


def _dialect_impl(dialect):
    # SQL Server: TEXT is deprecated; ciphertext is ASCII so VARCHAR(max) is exact and half the size of NVARCHAR(max).
    return dialect.type_descriptor(mssql.VARCHAR("max")) if dialect.name == "mssql" else dialect.type_descriptor(Text())


class EncryptedText(TypeDecorator):
    """Transparent column encryption. Plaintext rows written before encryption was enabled are returned as-is
    and are found/converted by `scripts/encrypt_data.py` (never silently left behind)."""
    impl = Text
    cache_ok = True

    def __init__(self, ctx: str, *a, **kw):
        super().__init__(*a, **kw)
        self.ctx = ctx

    def load_dialect_impl(self, dialect):
        return _dialect_impl(dialect)

    def process_bind_param(self, value, dialect):
        if value is None or is_encrypted(value):
            return value
        return encrypt_str(str(value), self.ctx)

    def process_result_value(self, value, dialect):
        if value is None or not is_encrypted(value):
            return value  # legacy plaintext (reported by `encrypt_data.py verify`)
        return decrypt_str(value, self.ctx)


class EncryptedJSON(TypeDecorator):
    impl = Text
    cache_ok = True

    def __init__(self, ctx: str, *a, **kw):
        super().__init__(*a, **kw)
        self.ctx = ctx

    def load_dialect_impl(self, dialect):
        return _dialect_impl(dialect)

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return encrypt_str(json.dumps(value), self.ctx)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if not is_encrypted(value):
            return json.loads(value)  # legacy plaintext JSON
        return json.loads(decrypt_str(value, self.ctx))


# ---------------------------------------------------------------------------- files
FILE_MAGIC = b"BIQ1"


def encrypt_bytes(data: bytes) -> bytes:
    return FILE_MAGIC + _f().encrypt(data)


def decrypt_bytes(blob: bytes) -> bytes:
    if not blob.startswith(FILE_MAGIC):
        raise DecryptionError("not an encrypted BrokerIQ recording (legacy plaintext file?)")
    try:
        return _f().decrypt(blob[len(FILE_MAGIC):])
    except InvalidToken as exc:
        raise DecryptionError("cannot decrypt recording: wrong key or tampered file") from exc


def write_recording(path: str, data: bytes) -> None:
    Path(path).write_bytes(encrypt_bytes(data))


def read_recording(path: str) -> bytes:
    return decrypt_bytes(Path(path).read_bytes())
