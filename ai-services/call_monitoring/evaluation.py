"""Measure the call-compliance detector against HUMAN-LABELLED calls (precision / recall per category).

Label file: JSON Lines, one call per line:
  {"id": "call-001", "segments": [{"speaker": "Advisor", "text": "..."}, ...], "expected": ["misleading_claim", ...],
   "labelled_by": "reviewer-initials"}
`expected` = the categories a qualified reviewer says are present in the call (empty list = a clean call).

Honesty rules built in:
* Labels written by the people who wrote the rules are NOT an independent test (they only prove the harness and the
  rules agree with their author). `labelled_by` is recorded, and reports below MIN_CALLS calls or MIN_SUPPORT positive
  examples per category are marked `reliable: false` and carry no accuracy claim.
* Evaluation is at call level by category (did the detector raise this category anywhere in the call?), which is
  what a compliance reviewer acts on. It is not span-level accuracy.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import pipeline as cm

MIN_CALLS = 100
MIN_SUPPORT = 30


def load_labels(path: str | Path) -> list[dict]:
    calls = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            assert isinstance(row["segments"], list) and isinstance(row["expected"], list)
            for s in row["segments"]:
                assert "speaker" in s and "text" in s
        except (ValueError, KeyError, AssertionError) as e:
            raise ValueError(f"{path}:{n}: invalid label row ({type(e).__name__})") from e
        calls.append(row)
    if not calls:
        raise ValueError("label file is empty")
    return calls


def rules_predictor(rules: list[dict]):
    def predict(segments: list[dict]) -> set[str]:
        segs = [cm.Segment(i, s["speaker"], float(i), s["text"]) for i, s in enumerate(segments)]
        return {h["category"] for h in cm.run_rules(segs, rules)}
    return predict


def _prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    rnd = lambda x: None if x is None else round(x, 3)
    return {"precision": rnd(p), "recall": rnd(r), "f1": rnd(f)}


def evaluate(calls: list[dict], predict) -> dict:
    cats = sorted({c for row in calls for c in row["expected"]} | {c for row in calls for c in predict(row["segments"])})
    counts = {c: {"tp": 0, "fp": 0, "fn": 0, "support": 0} for c in cats}
    missed, false_alarms = [], []
    for row in calls:
        pred, exp = predict(row["segments"]), set(row["expected"])
        for c in cats:
            k = counts[c]
            k["support"] += c in exp
            if c in pred and c in exp:
                k["tp"] += 1
            elif c in pred:
                k["fp"] += 1; false_alarms.append((row.get("id"), c))
            elif c in exp:
                k["fn"] += 1; missed.append((row.get("id"), c))
    per = {c: {**k, **_prf(k["tp"], k["fp"], k["fn"]), "reliable": k["support"] >= MIN_SUPPORT} for c, k in counts.items()}
    tp, fp, fn = (sum(k[x] for k in counts.values()) for x in ("tp", "fp", "fn"))
    labellers = sorted({row.get("labelled_by", "unknown") for row in calls})
    reliable = len(calls) >= MIN_CALLS and all(v["reliable"] for v in per.values()) and "unknown" not in labellers
    return {"n_calls": len(calls), "per_category": per, "micro": _prf(tp, fp, fn), "labelled_by": labellers,
            "reliable": reliable, "missed": missed, "false_alarms": false_alarms,
            "note": None if reliable else (f"NOT a reliable estimate: needs >= {MIN_CALLS} calls, >= {MIN_SUPPORT} positives "
                                           f"per category and named independent labellers. Do not quote these numbers as accuracy.")}
