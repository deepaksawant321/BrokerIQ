import importlib.util
from pathlib import Path
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text
from conftest import ROOT


def raw(sql, **p):
    from app.db import engine
    with engine.begin() as c:
        res = c.execute(text(sql), p)
        return res.fetchall() if res.returns_rows else []


def test_customer_pii_is_ciphertext_in_the_database_but_readable_through_the_api(client, H):
    rows = raw("SELECT full_name, email, phone FROM Customers")
    assert rows and all(v.startswith("enc:v1:") for r in rows for v in r)
    assert not any("example.invalid" in v or "+9190000" in v for r in rows for v in r)
    api = client.get("/api/customers?limit=3", headers=H["admin"]).json()["items"]
    assert all("@example.invalid" in c["email"] and c["phone"].startswith("+91") for c in api)


def test_transcripts_summaries_alerts_and_drafts_are_encrypted(client, H):
    from app import models as m
    assert raw("SELECT segments FROM CallTranscripts")[0][0].startswith("enc:v1:")
    assert raw("SELECT summary FROM CallAnalysis")[0][0].startswith("enc:v1:")
    assert all(r[0].startswith("enc:v1:") for r in raw("SELECT excerpt FROM ComplianceAlerts"))
    assert all(r[0].startswith("enc:v1:") for r in raw("SELECT summary FROM CustomerInteractions"))
    blob = " ".join(r[0] for r in raw("SELECT segments FROM CallTranscripts"))
    assert "guarantee" not in blob and "Advisor" not in blob
    # authorised API access still returns the plaintext
    t = client.get("/api/calls/2/transcript", headers=H["compliance"]).json()
    assert any("guarantee" in s["text"].lower() for s in t["segments"])


def test_reviewer_notes_encrypted(client, H):
    a = client.get("/api/alerts?review_status=pending", headers=H["compliance"]).json()[0]
    client.post(f"/api/alerts/{a['id']}/review", json={"decision": "escalated", "notes": "contains customer detail XYZ-77"}, headers=H["compliance"])
    stored = raw("SELECT reviewer_notes FROM ComplianceAlerts WHERE id=:i", i=a["id"])[0][0]
    assert stored.startswith("enc:v1:") and "XYZ-77" not in stored
    back = [x for x in client.get("/api/alerts", headers=H["compliance"]).json() if x["id"] == a["id"]][0]
    assert back["reviewer_notes"] == "contains customer detail XYZ-77"


def test_recording_is_encrypted_on_disk_and_round_trips(client, H):
    from app.db import SessionLocal
    from app import crypto, models as m
    with SessionLocal() as db:
        cid = db.query(m.Customer.id).filter(m.Customer.consent_call_recording == True).first()[0]  # noqa: E712
    audio = b"RIFF$$SECRET-AUDIO-PAYLOAD-0123456789$$" * 20
    r = client.post("/api/calls/upload", data={"customer_id": cid, "advisor_id": 4, "consent_verified": "true", "scenario": "clean_winback"},
                    files={"file": ("a.wav", audio, "audio/wav")}, headers=H["admin"])
    assert r.status_code == 200, r.text
    path = raw("SELECT audio_path FROM Calls WHERE id=:i", i=r.json()["call_id"])[0][0]
    assert path.endswith(".enc")
    on_disk = open(path, "rb").read()
    assert on_disk.startswith(crypto.FILE_MAGIC) and b"SECRET-AUDIO-PAYLOAD" not in on_disk
    assert crypto.read_recording(path) == audio
    # deletion removes the file
    assert client.delete(f"/api/calls/{r.json()['call_id']}", headers=H["compliance"]).status_code == 200
    import os
    assert not os.path.exists(path)


def test_failed_login_audit_does_not_store_the_attempted_email_in_clear(client):
    client.post("/api/auth/login", json={"email": "admin@brokeriq.demo", "password": "nope-nope-nope"})
    rows = raw("SELECT detail FROM AuditLogs WHERE action='login_failed'")
    assert rows and not any("admin@brokeriq.demo" in str(r[0]) for r in rows)


def test_ciphertext_moved_between_columns_is_rejected(client):
    from app import crypto
    email_tok = raw("SELECT email FROM Customers WHERE id=1")[0][0]
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_str(email_tok, "customer.phone")


def test_tampered_ciphertext_and_files_are_detected():
    from app import crypto
    tok = crypto.encrypt_str("hello", "t")
    bad = tok[:-4] + ("AAAA" if not tok.endswith("AAAA") else "BBBB")
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_str(bad, "t")
    blob = bytearray(crypto.encrypt_bytes(b"audio"))
    blob[-3] ^= 0xFF
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_bytes(bytes(blob))
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_bytes(b"plain audio bytes")


def test_key_rotation_new_key_encrypts_old_key_still_reads_then_can_be_retired():
    from app import crypto
    from app.config import get_settings
    s = get_settings(); old = s.field_encryption_key
    k_old, k_new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    try:
        s.field_encryption_key = k_old; crypto.reset_keys()
        tok_old = crypto.encrypt_str("secret", "c")
        s.field_encryption_key = f"{k_new},{k_old}"; crypto.reset_keys()
        assert crypto.decrypt_str(tok_old, "c") == "secret"          # old data readable during rotation
        tok_new = crypto.rotate_str(tok_old, "c")
        s.field_encryption_key = k_new; crypto.reset_keys()           # old key retired
        assert crypto.decrypt_str(tok_new, "c") == "secret"
        with pytest.raises(crypto.DecryptionError):
            crypto.decrypt_str(tok_old, "c")
    finally:
        s.field_encryption_key = old; crypto.reset_keys()


def test_non_dev_environment_refuses_to_start_without_a_key():
    from app import crypto
    from app.config import get_settings
    s = get_settings(); env, key = s.environment, s.field_encryption_key
    try:
        s.environment, s.field_encryption_key = "prod", ""
        crypto.reset_keys()
        with pytest.raises(RuntimeError):
            crypto.encrypt_str("x", "c")
    finally:
        s.environment, s.field_encryption_key = env, key; crypto.reset_keys()


def test_migration_script_finds_and_encrypts_legacy_plaintext():
    spec = importlib.util.spec_from_file_location("encrypt_data", ROOT / "scripts" / "encrypt_data.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    assert mod.run("verify") == 0
    raw("UPDATE Customers SET email='legacy.plain@example.invalid' WHERE id=2")           # simulate pre-encryption data
    raw("UPDATE CallAnalysis SET summary='legacy plaintext summary' WHERE call_id=1")
    assert mod.run("verify") == 1
    assert mod.run("migrate") == 0
    assert mod.run("verify") == 0
    assert raw("SELECT email FROM Customers WHERE id=2")[0][0].startswith("enc:v1:")
    from app.db import SessionLocal
    from app import models as m
    with SessionLocal() as db:
        assert db.get(m.Customer, 2).email == "legacy.plain@example.invalid"           # still readable after migration
    assert mod.run("rotate") == 0 and mod.run("verify") == 0


# ---------------------------------------------------------------- staff identity: encrypted, searchable via blind index
def test_staff_email_and_name_are_encrypted_at_rest_but_login_still_works(client, H):
    from app.db import SessionLocal
    from sqlalchemy import text
    with SessionLocal() as db:
        rows = db.execute(text("SELECT email, full_name, email_bidx FROM Users")).fetchall()
    assert rows and all(r[0].startswith("enc:v1:") and r[1].startswith("enc:v1:") for r in rows)
    assert all(len(r[2]) == 64 and "@" not in r[2] for r in rows)                      # index is a hash, not the address
    r = client.post("/api/auth/login", json={"email": "  RM@BrokerIQ.Demo ", "password": "Test-Password-123!"})   # normalised
    assert r.status_code == 200 and r.json()["user"]["email"] == "rm@brokeriq.demo"
    client.cookies.clear()


def test_blind_index_is_keyed_deterministic_and_normalised():
    from app import crypto
    a = crypto.blind_index("Person@Example.com")
    assert a == crypto.blind_index(" person@example.com ") and a != crypto.blind_index("other@example.com")
    assert a != __import__("hashlib").sha256(b"person@example.com").hexdigest()      # not an unkeyed hash (not dictionary-attackable offline)


def test_duplicate_staff_email_is_refused_even_with_different_case(client, H):
    body = {"email": "Dup.Check@brokeriq.demo", "full_name": "Dup Check", "password": "a-long-enough-password", "role": "Management Viewer"}
    assert client.post("/api/users", json=body, headers=H["admin"]).status_code == 200
    assert client.post("/api/users", json={**body, "email": "dup.check@BROKERIQ.demo"}, headers=H["admin"]).status_code == 409


def test_blind_key_is_required_outside_dev_and_must_be_long(tmp_path):
    from app import crypto
    from app.config import get_settings
    s = get_settings()
    env, key = s.environment, s.blind_index_key
    try:
        s.environment, s.blind_index_key = "prod", ""
        crypto.reset_keys()
        with pytest.raises(RuntimeError, match="BLIND_INDEX_KEY"):
            crypto.blind_index("x")
        s.blind_index_key = "short"
        crypto.reset_keys()
        with pytest.raises(Exception, match="too short"):
            crypto.blind_index("x")
    finally:
        s.environment, s.blind_index_key = env, key
        crypto.reset_keys()


def test_reindex_repairs_a_wrong_blind_index_and_verify_reports_it(client, capsys):
    import sys
    from pathlib import Path
    from sqlalchemy import text
    from app.db import SessionLocal
    sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "scripts")]
    import encrypt_data
    with SessionLocal() as db:
        uid = db.execute(text("SELECT id FROM Users ORDER BY id")).scalar()
        db.execute(text("UPDATE Users SET email_bidx = :b WHERE id = :i"), {"b": "0" * 64, "i": uid})
        db.commit()
    assert encrypt_data.run("verify") == 1                                         # reports the broken index
    assert "wrong or missing: 1" in capsys.readouterr().out
    assert encrypt_data.run("reindex") == 0 and encrypt_data.run("verify") == 0


def test_migration_0002_converts_existing_plaintext_staff_and_enforces_uniqueness(tmp_path):
    import uuid
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import IntegrityError
    from app import crypto
    root = Path(__file__).resolve().parents[1]
    from sqlalchemy import event
    eng = create_engine(f"sqlite:///{(tmp_path / 'u.db').as_posix()}")
    event.listen(eng, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))   # like the app: FKs enforced
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "backend" / "migrations"))
    cfg.attributes["engine"] = eng
    command.upgrade(cfg, "0001")                                                   # the old schema: plaintext, UNIQUE(email)
    with eng.begin() as c:
        c.execute(text("INSERT INTO Roles (id, name, description) VALUES (1, 'Viewer', '')"))
        c.execute(text("INSERT INTO Users (id, email, full_name, password_hash, role_id, is_active, failed_logins, created_at) "
                       "VALUES (1, 'legacy@x.invalid', 'Legacy Person', 'h', 1, 1, 0, '2026-01-01')"))
        c.execute(text("INSERT INTO AuditLogs (user_id, action, entity, detail, at) VALUES (1, 'login', 'User', '{}', '2026-01-01')"))  # a row that REFERENCES the user
    command.upgrade(cfg, "head")
    with eng.connect() as c:
        email, bidx = c.execute(text("SELECT email, email_bidx FROM Users WHERE id=1")).one()
    assert email == "legacy@x.invalid" and bidx == crypto.blind_index("legacy@x.invalid")   # app still reads it; index backfilled
    with pytest.raises(IntegrityError), eng.begin() as c:                          # uniqueness now lives on the index
        c.execute(text("INSERT INTO Users (id, email, full_name, password_hash, role_id, is_active, failed_logins, created_at, email_bidx) "
                       "VALUES (2, 'LEGACY@x.invalid', 'Dup', 'h', 1, 1, 0, '2026-01-01', :b)"), {"b": bidx})
    with pytest.raises(RuntimeError, match="Downgrade is not supported"):   # 0003 (newest) refuses first; 0002 refuses too
        command.downgrade(cfg, "0001")
