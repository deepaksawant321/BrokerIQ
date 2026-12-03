import os, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_tmp = tempfile.mkdtemp(prefix="brokeriq_test_")
# TEST_DATABASE_URL (e.g. SQL Server, see scripts/validate_mssql.ps1) must point at a FRESH database whose
# schema was created from database/migrations; otherwise an isolated temp SQLite DB is used.
_ext = os.environ.get("TEST_DATABASE_URL")
os.environ.update(DATABASE_URL=_ext or f"sqlite:///{Path(_tmp, 'test.db').as_posix()}", DEMO_PASSWORD="Test-Password-123!",
                  DEMO_CRED_FILE=str(Path(_tmp, "cred.txt")), DEV_FIELD_KEY_FILE=str(Path(_tmp, "field.key")), DEV_BLIND_KEY_FILE=str(Path(_tmp, "blind.key")), FIELD_ENCRYPTION_KEY="", LLM_PROVIDER="mock", STT_PROVIDER="mock",
                  GEMINI_API_KEY="", OPENAI_API_KEY="", RECORDINGS_DIR=str(Path(_tmp, "rec")))
sys.path[:0] = [str(ROOT / "backend")]

import pytest
from fastapi.testclient import TestClient

PW = "Test-Password-123!"


@pytest.fixture(scope="session")
def client():
    sys.argv = ["seed", "--customers", "500"] + ([] if _ext else ["--reset"])
    from app import seed
    seed.main()
    from app.main import app
    with TestClient(app) as c:
        yield c


def login(client, email):
    r = client.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    client.cookies.clear()  # login also sets session cookies; tests authenticate per request with the Bearer header only
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def H(client):
    return {k: login(client, f"{k}@brokeriq.demo") for k in
            ["admin", "head", "manager", "rm", "compliance", "analyst", "viewer"]}
