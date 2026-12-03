"""Standalone background worker (run as its own process, one or more copies):

  python scripts/worker.py            # run until Ctrl+C
  python scripts/worker.py --once     # drain the queue and exit (handy for cron / tests)
Uses the same DATABASE_URL and FIELD_ENCRYPTION_KEY as the API. Safe to run several workers: each job is claimed once.
"""
import argparse
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=float, default=2.0)
    a = ap.parse_args(argv)
    from app import jobs, services  # noqa: F401  (services registers event handlers)
    from app import instance
    from app.config import get_settings
    from app.db import Base, SessionLocal, engine
    if get_settings().environment == "dev":
        Base.metadata.create_all(engine)  # dev convenience only; other environments use Alembic
    instance.verify(engine, SessionLocal)  # never process another instance's jobs
    wid = f"worker-{uuid.uuid4().hex[:6]}"
    print(f"{wid} started", flush=True)
    while True:
        with SessionLocal() as db:
            n = jobs.run_pending(db, wid)
        if n:
            print(f"{wid}: processed {n} job(s)", flush=True)
        if a.once:
            return 0
        if not n:
            time.sleep(a.interval)


if __name__ == "__main__":
    sys.exit(main())
