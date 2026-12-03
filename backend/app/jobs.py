"""Database-backed background jobs (no Redis/Celery needed).

Why a DB queue: the platform already has a transactional database; a job row survives restarts, is auditable and
works on SQLite and SQL Server. The worker contract (enqueue -> claim -> handler -> succeed/retry/fail) is deliberately
small so it can be swapped for Celery/RQ later without touching handlers.

Guarantees: a job is claimed by exactly one worker (conditional UPDATE); failures retry with back-off up to
`max_attempts`; permanent errors (e.g. missing consent) do not retry; jobs left `running` by a crashed worker are
re-queued after STALE_AFTER. Handlers must be idempotent in effect (a retried call analysis never double-inserts:
see handle_call_process). Payloads hold ids only - never audio, text or PII.
"""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from . import models as m
from .db import SessionLocal

log = logging.getLogger("brokeriq")
STALE_AFTER = timedelta(minutes=10)
BACKOFF = timedelta(seconds=30)
_handlers: dict = {}


class PermanentError(Exception):
    """Do not retry (policy refusal, bad input)."""


def handler(kind: str):
    def deco(fn):
        _handlers[kind] = fn
        return fn
    return deco


def enqueue(db: Session, kind: str, payload: dict, user_id: int | None = None, max_attempts: int = 3) -> m.Job:
    job = m.Job(kind=kind, payload=payload, created_by=user_id, max_attempts=max_attempts, run_after=datetime.utcnow())
    db.add(job)
    db.commit()
    return job


def recover_stale(db: Session, now: datetime | None = None) -> int:
    now = now or datetime.utcnow()
    n = db.query(m.Job).filter(m.Job.status == "running", m.Job.locked_at < now - STALE_AFTER).update(
        {"status": "queued", "locked_by": None}, synchronize_session=False)
    db.commit()
    return n


def claim_next(db: Session, worker_id: str, now: datetime | None = None) -> m.Job | None:
    now = now or datetime.utcnow()
    for _ in range(5):  # another worker may win the race for a row; try the next one
        j = (db.query(m.Job).filter(m.Job.status == "queued", m.Job.run_after <= now).order_by(m.Job.id).first())
        if not j:
            return None
        won = db.query(m.Job).filter(m.Job.id == j.id, m.Job.status == "queued").update(
            {"status": "running", "locked_by": worker_id, "locked_at": now, "attempts": m.Job.attempts + 1},
            synchronize_session=False)
        db.commit()
        if won == 1:
            db.refresh(j)
            return j
    return None


def run_job(db: Session, job: m.Job) -> str:
    fn = _handlers.get(job.kind)
    try:
        if not fn:
            raise PermanentError(f"no handler for '{job.kind}'")
        job.result = fn(db, job.payload) or {}
        job.status, job.error, job.finished_at = "succeeded", None, datetime.utcnow()
    except Exception as exc:  # noqa: BLE001 - a bad job must never kill the worker
        db.rollback()
        job = db.get(m.Job, job.id)
        job.error = f"{type(exc).__name__}: {exc}"[:500]
        if isinstance(exc, PermanentError) or job.attempts >= job.max_attempts:
            job.status, job.finished_at = "failed", datetime.utcnow()
            on_final_failure(db, job)
        else:
            job.status, job.locked_by = "queued", None
            job.run_after = datetime.utcnow() + BACKOFF * job.attempts
    db.commit()
    return job.status


def on_final_failure(db: Session, job: m.Job) -> None:
    if job.kind == "call.process":
        call = db.get(m.Call, job.payload.get("call_id"))
        if call and call.status != "analysed":
            call.status = "failed"


def run_pending(db: Session, worker_id: str = "inline", limit: int = 100) -> int:
    recover_stale(db)
    done = 0
    while done < limit and (j := claim_next(db, worker_id)):
        run_job(db, j)
        done += 1
    return done


# ------------------------------------------------------------------ handlers
@handler("call.process")
def handle_call_process(db: Session, payload: dict) -> dict:
    from . import services
    from .crypto import read_recording
    call = db.get(m.Call, payload["call_id"])
    if not call or call.deleted_at:
        raise PermanentError("call no longer exists")
    if call.status == "analysed":
        return {"call_id": call.id, "skipped": "already analysed"}  # idempotent on retry/duplicate delivery
    if not call.audio_path:
        raise PermanentError("recording was deleted before processing")
    try:
        out = services.process_call(db, call, read_recording(call.audio_path), f"call{payload.get('ext', '.wav')}", None,
                                    payload.get("scenario"))
    except PermissionError as e:
        raise PermanentError(str(e))
    return {k: out[k] for k in ("call_id", "alerts", "risk", "quality")}


# ------------------------------------------------------------------ embedded worker thread (optional)
class Worker(threading.Thread):
    def __init__(self, interval: float = 1.0):
        super().__init__(daemon=True, name="brokeriq-worker")
        self.id, self.interval, self._stop_evt = f"embedded-{uuid.uuid4().hex[:6]}", interval, threading.Event()

    def run(self):
        while not self._stop_evt.is_set():
            try:
                with SessionLocal() as db:
                    if run_pending(db, self.id, limit=20) == 0:
                        self._stop_evt.wait(self.interval)
            except Exception:  # noqa: BLE001
                log.exception("worker loop error")
                self._stop_evt.wait(5)

    def stop(self):
        self._stop_evt.set()
