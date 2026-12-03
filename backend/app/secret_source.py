"""Where secrets come from. One resolver for the field-encryption key(s) and the JWT secret.

Sources, in order of preference for production (set at most ONE per secret; ambiguity is an error, not a guess):
  NAME_COMMAND  an operator-configured command that prints the secret on stdout - wraps any secrets manager CLI
                (`az keyvault secret show ... --query value -o tsv`, `aws secretsmanager get-secret-value ...`,
                `vault kv get -field=key ...`). Run WITHOUT a shell, 15 s timeout; stdout/stderr are never logged.
  NAME_FILE     a file path (Docker/Kubernetes secret mounts, Azure Key Vault / Secrets Store CSI drivers).
  NAME          the value itself in the environment / .env (dev and simple deployments).
The command comes only from server configuration, never from request data. This is a seam for a secrets manager,
not a KMS integration: the key is still loaded into process memory (envelope encryption with a KMS-held master key
would be the next step and needs a cloud account to test).
"""
from __future__ import annotations

import base64
import logging
import os
import shlex
import stat
import subprocess
from pathlib import Path

log = logging.getLogger("brokeriq")


class SecretError(RuntimeError):
    """Message never contains secret material."""


def resolve(name: str, value: str = "", file: str = "", command: str = "") -> tuple[str, str]:
    """Return (secret, source) where source is 'command' | 'file' | 'value' | 'none'."""
    given = [k for k, v in (("command", command), ("file", file), ("value", value)) if (v or "").strip()]
    if len(given) > 1:
        raise SecretError(f"{name}: configure only one of {name}, {name}_FILE, {name}_COMMAND (found: {', '.join(given)})")
    if command.strip():
        try:
            args = shlex.split(command, posix=os.name != "nt")
            if os.name == "nt":  # non-POSIX split keeps the quotes (and keeps C:\paths intact): strip matching outer pairs
                args = [t[1:-1] if len(t) > 1 and t[0] == t[-1] and t[0] in "\"'" else t for t in args]
            out = subprocess.run(args, capture_output=True, text=True, timeout=15, shell=False, check=True).stdout.strip()
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            raise SecretError(f"{name}_COMMAND failed ({type(e).__name__}); secret not loaded") from None
        if not out:
            raise SecretError(f"{name}_COMMAND printed nothing")
        return out, "command"
    if file.strip():
        p = Path(file.strip())
        try:
            text = p.read_text(encoding="utf-8").strip()
        except OSError as e:
            raise SecretError(f"{name}_FILE could not be read ({type(e).__name__})") from None
        if not text:
            raise SecretError(f"{name}_FILE is empty")
        if os.name != "nt" and p.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            log.warning("secret file %s is readable by group/others; tighten permissions (chmod 600)", p.name)
        return text, "file"
    if (value or "").strip():
        return value.strip(), "value"
    return "", "none"


def validate_fernet_keys(raw: str) -> list[bytes]:
    keys = [k.strip() for k in raw.split(",") if k.strip()]
    if not keys:
        raise SecretError("no encryption key found in the configured source")
    out = []
    for i, k in enumerate(keys, 1):
        try:
            ok = len(base64.urlsafe_b64decode(k.encode())) == 32
        except Exception:  # noqa: BLE001
            ok = False
        if not ok:
            raise SecretError(f"encryption key #{i} is not a valid Fernet key (expect 44 url-safe base64 characters)")
        out.append(k.encode())
    return out
