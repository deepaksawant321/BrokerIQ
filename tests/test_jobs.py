from datetime import datetime, timedelta
import pytest


@pytest.fixture(autouse=True)
def _empty_queue(client):
    from app.db import SessionLocal
    from app import models as m
    with SessionLocal() as db:
        db.query(m.Job).delete()
        db.commit()


@pytest.fixture()
def db_session(client):
    from app.db import SessionLocal
    with SessionLocal() as db:
        yield db


def _upload(client, H, who="admin", cid=2):
    from app.db import SessionLocal
    from app import models as m
    with SessionLocal() as db:
        c = db.get(m.Customer, cid)
        c.consent_call_recording = True
        db.commit()
    return client.post("/api/calls/upload", data={"customer_id": cid, "advisor_id": 4, "consent_verified": "true", "scenario": "mis_selling"},
                       files={"file": ("a.wav", b"RIFFxxxxxxxx", "audio/wav")}, headers=H[who])


def test_async_upload_returns_at_once_then_worker_analyses_it(client, H, db_session, monkeypatch):
    from app.routers import calls
    from app import jobs, models as m
    monkeypatch.setattr(calls.S, "call_processing", "async")
    r = _upload(client, H)
    assert r.status_code == 202 and r.json()["queued"] is True
    cid, jid = r.json()["call_id"], r.json()["job_id"]
    assert db_session.get(m.Call, cid).status == "queued"
    assert db_session.query(m.CallAnalysis).filter_by(call_id=cid).count() == 0          # nothing analysed yet
    assert client.get(f"/api/jobs/{jid}", headers=H["admin"]).json()["status"] == "queued"
    jobs.run_pending(db_session, "test-worker")
    j = client.get(f"/api/jobs/{jid}", headers=H["admin"]).json()
    assert j["status"] == "succeeded" and j["result"]["alerts"] >= 1 and j["attempts"] == 1
    db_session.expire_all()
    assert db_session.get(m.Call, cid).status == "analysed"
    assert db_session.query(m.CallAnalysis).filter_by(call_id=cid).count() == 1
    assert db_session.query(m.DomainEvent).filter_by(name="call.analysed", customer_id=2).count() >= 1   # events still fire


def test_async_consent_is_refused_up_front(client, H, monkeypatch):
    from app.routers import calls
    monkeypatch.setattr(calls.S, "call_processing", "async")
    r = client.post("/api/calls/upload", data={"customer_id": 2, "advisor_id": 4, "consent_verified": "false"},
                    files={"file": ("a.wav", b"RIFFxxxx", "audio/wav")}, headers=H["admin"])
    assert r.status_code == 409


def test_job_visibility_follows_call_visibility(client, H, db_session, monkeypatch):
    from app.routers import calls
    from app import models as m
    monkeypatch.setattr(calls.S, "call_processing", "async")
    jid = _upload(client, H, "admin").json()["job_id"]       # advisor 4's call
    rm = db_session.query(m.User).filter_by(email="rm@brokeriq.demo").one()
    assert client.get(f"/api/jobs/{jid}", headers=H["rm"]).status_code == (200 if rm.advisor_id == 4 else 404)
    assert client.get(f"/api/jobs/{jid}", headers=H["viewer"]).status_code == 403          # viewers cannot see call data
    assert client.get("/api/jobs/99999999", headers=H["admin"]).status_code == 404


def test_retry_with_backoff_then_permanent_failure(db_session):
    from app import jobs, models as m
    calls = []

    @jobs.handler("t.flaky")
    def flaky(db, payload):
        calls.append(1)
        raise RuntimeError("provider down")

    j = jobs.enqueue(db_session, "t.flaky", {}, max_attempts=2)
    c = jobs.claim_next(db_session, "w1")
    assert c.id == j.id and jobs.run_job(db_session, c) == "queued"            # first failure -> retry later
    db_session.refresh(j)
    assert j.run_after > datetime.utcnow() and j.attempts == 1
    assert jobs.claim_next(db_session, "w1") is None                          # not due yet: back-off respected
    c = jobs.claim_next(db_session, "w1", now=datetime.utcnow() + timedelta(minutes=5))
    assert jobs.run_job(db_session, c) == "failed"                            # attempts exhausted
    db_session.refresh(j)
    assert j.status == "failed" and "provider down" in j.error and len(calls) == 2


def test_permanent_error_does_not_retry_and_unknown_kind_fails(db_session):
    from app import jobs

    @jobs.handler("t.refuse")
    def refuse(db, payload):
        raise jobs.PermanentError("policy")

    a = jobs.enqueue(db_session, "t.refuse", {})
    b = jobs.enqueue(db_session, "t.nobody", {})
    for j in (a, b):
        assert jobs.run_job(db_session, jobs.claim_next(db_session, "w", now=datetime.utcnow() + timedelta(seconds=1))) == "failed"
        db_session.refresh(j)
        assert j.attempts == 1


def test_a_job_is_claimed_once_and_stale_locks_recover(db_session):
    from app import jobs, models as m
    j = jobs.enqueue(db_session, "t.refuse", {})
    first = jobs.claim_next(db_session, "w1")
    assert first.id == j.id and jobs.claim_next(db_session, "w2") is None       # second worker gets nothing
    assert jobs.recover_stale(db_session) == 0                                   # fresh lock is left alone
    db_session.query(m.Job).filter_by(id=j.id).update({"locked_at": datetime.utcnow() - timedelta(minutes=30)})
    db_session.commit()
    assert jobs.recover_stale(db_session) == 1
    assert jobs.claim_next(db_session, "w2").id == j.id                          # crashed worker's job is picked up


def test_retried_call_job_is_idempotent(client, H, db_session, monkeypatch):
    from app.routers import calls
    from app import jobs, models as m
    monkeypatch.setattr(calls.S, "call_processing", "async")
    r = _upload(client, H)
    jobs.run_pending(db_session, "w")
    db_session.expire_all()
    n_before = db_session.query(m.CallAnalysis).filter_by(call_id=r.json()["call_id"]).count()
    again = jobs.enqueue(db_session, "call.process", {"call_id": r.json()["call_id"], "ext": ".wav", "scenario": None})
    jobs.run_pending(db_session, "w")
    db_session.refresh(again)
    assert again.status == "succeeded" and again.result.get("skipped") and \
        db_session.query(m.CallAnalysis).filter_by(call_id=r.json()["call_id"]).count() == n_before == 1


def test_worker_script_drains_queue(client, H, db_session, monkeypatch, capsys):
    import sys
    from pathlib import Path
    from app.routers import calls
    monkeypatch.setattr(calls.S, "call_processing", "async")
    jid = _upload(client, H).json()["job_id"]
    sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "scripts")]
    import worker
    assert worker.main(["--once"]) == 0
    assert client.get(f"/api/jobs/{jid}", headers=H["admin"]).json()["status"] == "succeeded"
