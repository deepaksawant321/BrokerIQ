"""Drift monitoring for the propensity model: Population Stability Index (PSI) plus realised-performance checks.

PSI compares the distribution a model was TRAINED on with the population it is scoring NOW, bin by bin (bins are
the training deciles, stored with the model version so the comparison is reproducible).
Common rule of thumb (a convention, not a law): < 0.10 stable, 0.10-0.25 moderate shift, > 0.25 significant shift.
PSI says the inputs/scores moved; it does NOT by itself say the model got worse - that needs realised outcomes
(see realised_auc), which only exist once the prediction horizon has elapsed.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

N_BINS = 10
MODERATE, SIGNIFICANT = 0.10, 0.25
MIN_REALISED = 50      # fewer matured predictions than this -> no performance claim
AUC_DROP_ALERT = 0.05  # realised AUC this far below the training AUC recommends retraining
_EPS = 1e-4


def status_for(psi_value: float) -> str:
    return "significant" if psi_value > SIGNIFICANT else "moderate" if psi_value >= MODERATE else "stable"


def make_reference(values) -> dict:
    """Bin edges (training quantiles) and the training proportion per bin for one variable."""
    v = np.asarray(values, dtype=float)
    v = v[~np.isnan(v)]
    edges = np.unique(np.quantile(v, np.linspace(0, 1, N_BINS + 1)[1:-1]))
    props = _proportions(v, edges)
    return {"edges": [float(e) for e in edges], "props": [float(p) for p in props], "n": int(len(v))}


def _proportions(v: np.ndarray, edges) -> np.ndarray:
    idx = np.searchsorted(np.asarray(edges, dtype=float), v, side="right")  # bins: (-inf,e0], (e0,e1], ... (e_last,inf)
    counts = np.bincount(idx, minlength=len(edges) + 1).astype(float)
    return counts / max(counts.sum(), 1.0)


def psi(reference: dict, current_values) -> float:
    cur = np.asarray(current_values, dtype=float)
    cur = cur[~np.isnan(cur)]
    if len(cur) == 0:
        return float("nan")
    a = np.clip(np.asarray(reference["props"], dtype=float), _EPS, None)
    b = np.clip(_proportions(cur, reference["edges"]), _EPS, None)
    return float(np.sum((b - a) * np.log(b / a)))


def build_reference(train_df: pd.DataFrame, features: list[str], val_scores) -> dict:
    return {"features": {f: make_reference(train_df[f]) for f in features}, "score": make_reference(val_scores),
            "n_bins": N_BINS}


def compare(reference: dict, current_df: pd.DataFrame, current_scores) -> dict:
    feats = {}
    for f, ref in reference["features"].items():
        if f in current_df:
            p = psi(ref, current_df[f])
            feats[f] = {"psi": round(p, 4), "status": status_for(p)}
    score_p = psi(reference["score"], current_scores) if len(current_scores) else float("nan")
    worst = max(feats.items(), key=lambda kv: kv[1]["psi"], default=(None, {"psi": 0.0}))
    return {"features": feats, "score_psi": None if np.isnan(score_p) else round(score_p, 4),
            "max_feature": worst[0], "max_feature_psi": worst[1]["psi"], "n_current": int(len(current_df))}


def realised_auc(y_true, y_score) -> float | None:
    """AUC of past predictions against what actually happened. None when it cannot be measured honestly."""
    from sklearn.metrics import roc_auc_score
    y = np.asarray(y_true)
    if len(y) < MIN_REALISED or len(set(y.tolist())) < 2:
        return None
    return round(float(roc_auc_score(y, y_score)), 4)


def verdict(cmp: dict, realised: float | None, train_auc: float | None) -> tuple[str, bool, list[str]]:
    """Overall status, retrain recommendation, and the human-readable reasons."""
    reasons: list[str] = []
    sig = [f for f, v in cmp["features"].items() if v["status"] == "significant"]
    if sig:
        reasons.append(f"significant input shift (PSI > {SIGNIFICANT}): {', '.join(sorted(sig))}")
    if cmp["score_psi"] is not None and cmp["score_psi"] > SIGNIFICANT:
        reasons.append(f"score distribution shifted (PSI {cmp['score_psi']})")
    if realised is not None and train_auc is not None and realised < train_auc - AUC_DROP_ALERT:
        reasons.append(f"realised AUC {realised} is more than {AUC_DROP_ALERT} below training AUC {train_auc}")
    worst = max([cmp["max_feature_psi"] or 0.0, cmp["score_psi"] or 0.0])
    status = status_for(worst)
    return status, bool(reasons), reasons
