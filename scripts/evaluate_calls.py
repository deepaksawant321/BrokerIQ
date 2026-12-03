"""Evaluate the call-compliance rule engine against a human-labelled JSONL file (see call_monitoring/evaluation.py).

  python scripts/evaluate_calls.py data/eval/call_labels_sample.jsonl
  python scripts/evaluate_calls.py my_labels.jsonl --json report.json
Uses the built-in default rules unless --db is given (then the approved rules of the configured database).
Exit code 0 always when it ran; read the 'reliable' line - small or self-labelled sets carry no accuracy claim.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "ai-services")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("labels")
    ap.add_argument("--json", help="write the full report here")
    ap.add_argument("--db", action="store_true", help="use approved rules from the configured database")
    a = ap.parse_args(argv)
    from call_monitoring import evaluation as ev, pipeline as cm
    rules = [dict(id=i, **r) for i, r in enumerate(cm.DEFAULT_RULES)]
    if a.db:
        sys.path[:0] = [str(ROOT / "backend")]
        from app import models as m
        from app.db import SessionLocal
        with SessionLocal() as db:
            rules = [dict(id=r.id, code=r.code, category=r.category, severity=r.severity, description=r.description, patterns=r.patterns)
                     for r in db.query(m.ComplianceRule).filter_by(is_approved=True, is_active=True)]
    rep = ev.evaluate(ev.load_labels(a.labels), ev.rules_predictor(rules))
    print(f"calls: {rep['n_calls']}   labelled by: {', '.join(rep['labelled_by'])}")
    print(f"{'category':24}{'support':>8}{'prec':>8}{'recall':>8}{'f1':>8}  reliable")
    for c, v in rep["per_category"].items():
        print(f"{c:24}{v['support']:>8}{str(v['precision']):>8}{str(v['recall']):>8}{str(v['f1']):>8}  {v['reliable']}")
    print(f"micro: {rep['micro']}")
    for cid, c in rep["missed"]:
        print(f"  MISSED      {cid}: {c}")
    for cid, c in rep["false_alarms"]:
        print(f"  FALSE ALARM {cid}: {c}")
    print(rep["note"] or "reliable estimate")
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
