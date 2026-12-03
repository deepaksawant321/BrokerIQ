"""Encryption-at-rest maintenance.

  python scripts/encrypt_data.py verify    # report plaintext fields/recordings; exit 1 if any remain
  python scripts/encrypt_data.py migrate   # encrypt legacy plaintext rows and recordings in place
  python scripts/encrypt_data.py rotate    # re-encrypt everything under the PRIMARY (first) key

Rotation procedure: put the NEW key first in FIELD_ENCRYPTION_KEY ("new,old"), run `rotate`, run `verify`,
then remove the old key. Run against a backup-protected database; every UPDATE is committed per table.
The encrypted columns are discovered from the models, so this script cannot drift from the schema.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import text  # noqa: E402

from app import models  # noqa: E402,F401
from app import crypto  # noqa: E402
from app.db import Base, engine  # noqa: E402


def encrypted_columns():
    for t in Base.metadata.sorted_tables:
        for c in t.columns:
            if isinstance(c.type, (crypto.EncryptedText, crypto.EncryptedJSON)):
                yield t, c


def recordings(conn):
    return [(r[0], r[1]) for r in conn.execute(text("SELECT id, audio_path FROM Calls WHERE audio_path IS NOT NULL"))]


def run(mode: str) -> int:
    q = engine.dialect.identifier_preparer.quote
    plaintext = 0
    with engine.begin() as conn:
        for t, c in encrypted_columns():
            tbl, col, ctx = q(t.name), q(c.name), c.type.ctx
            rows = conn.execute(text(f"SELECT id, {col} FROM {tbl} WHERE {col} IS NOT NULL")).fetchall()
            legacy = [(i, v) for i, v in rows if not crypto.is_encrypted(v)]
            if mode == "verify":
                plaintext += len(legacy)
                print(f"{t.name}.{c.name:<16} rows={len(rows):<7} plaintext={len(legacy)}")
                continue
            todo = legacy if mode == "migrate" else rows
            for i, v in todo:
                if crypto.is_encrypted(v):
                    new = crypto.rotate_str(v, ctx)
                else:  # legacy plaintext (JSON columns hold JSON text; encrypt that text as-is)
                    if isinstance(c.type, crypto.EncryptedJSON):
                        json.loads(v)  # refuse to encrypt something that is not valid JSON
                    new = crypto.encrypt_str(v, ctx)
                conn.execute(text(f"UPDATE {tbl} SET {col} = :v WHERE id = :i"), {"v": new, "i": i})
            print(f"{t.name}.{c.name:<16} {mode}d {len(todo)} of {len(rows)} rows")

        files = recordings(conn)
        missing = bad = 0
        for cid, path in files:
            p = Path(path)
            if not p.exists():
                missing += 1
                continue
            blob = p.read_bytes()
            is_enc = blob.startswith(crypto.FILE_MAGIC)
            if mode == "verify":
                bad += 0 if is_enc else 1
            elif mode == "migrate" and not is_enc or mode == "rotate" and is_enc:
                plain = blob if not is_enc else crypto.decrypt_bytes(blob)
                tmp = p.with_suffix(p.suffix + ".tmp")
                tmp.write_bytes(crypto.encrypt_bytes(plain))
                os.replace(tmp, p)  # atomic: never leaves a half-written recording
        print(f"recordings: {len(files)} referenced, {missing} missing on disk"
              + (f", {bad} NOT encrypted" if mode == "verify" else ""))
        plaintext += bad
    if mode == "verify":
        print("RESULT:", "OK - nothing in plaintext" if plaintext == 0 else f"FAIL - {plaintext} plaintext item(s)")
        return 0 if plaintext == 0 else 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("verify", "migrate", "rotate"):
        sys.exit(__doc__)
    sys.exit(run(sys.argv[1]))
