"""Scheduled drift check (cron / Windows Task Scheduler).

  python scripts/drift_check.py                       # measure + store a DriftReport, print the verdict
  python scripts/drift_check.py --retrain-if-drifted  # also retrain when the report recommends it
Exit code: 0 = stable/moderate, 1 = significant drift (so a scheduler can alert), 2 = could not run.
Retraining replaces the active model and its predictions; it is audited (user = scheduled job) and the previous
version stays in the registry as retired. Review the report before enabling --retrain-if-drifted unattended.
"""
import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--retrain-if-drifted", action="store_true")
    a = ap.parse_args(argv)
    from app import models as m
    from app.core import audit
    from app.db import SessionLocal
    from customer_activation.engine import run_activation_pipeline, run_drift_check
    with SessionLocal() as db:
        days = int(db.get(m.SystemConfig, "dormancy_days").value)
        horizon = int(db.get(m.SystemConfig, "reactivation_horizon_days").value)
        try:
            res = run_drift_check(db, m, date.today(), days, horizon, None)
        except ValueError as e:
            print(f"cannot check drift: {e}")
            return 2
        audit(db, None, "drift_check_run", "DriftReport", res["id"], {"status": res["status"], "retrain": res["retrain_recommended"], "scheduled": True})
        print(f"drift status: {res['status']}; retrain recommended: {res['retrain_recommended']}")
        for r in res["reasons"]:
            print(f"  - {r}")
        if res["retrain_recommended"] and a.retrain_if_drifted:
            out = run_activation_pipeline(db, m, date.today(), days, horizon)
            audit(db, None, "activation_pipeline_run", "AIModelVersion", out["model_version"], {"dormant": out["dormant"], "scheduled": True, "reason": "drift"})
            print(f"retrained: new model version {out['model_version']}, AUC {out['metrics'].get('roc_auc')}")
        return 1 if res["status"] == "significant" else 0


if __name__ == "__main__":
    sys.exit(main())
