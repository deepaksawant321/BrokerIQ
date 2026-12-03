"""Reactivation-propensity modelling.

Leakage controls (the part interviewers ask about):
  * Features for snapshot date T use ONLY rows dated <= T.
  * Label = trade in (T, T + horizon]. Rows are never mixed across the label boundary.
  * Training snapshots are strictly earlier than the validation snapshot, and the validation
    snapshot's label window must have FULLY elapsed before `as_of` (data cut-off).
  * Population = customers already dormant at T (the only ones we would ever campaign to).
  * Split is by TIME, never random. Metrics reported are the temporal-holdout metrics.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline

import drift

FEATURES = [
    "recency_days", "frequency_12m", "frequency_3m", "monetary_12m", "peak_monetary_12m", "tenure_days",
    "avg_turnover", "activity_90d", "activity_30d", "balance", "n_segments", "risk_code", "age_code",
    "dormant_depth",
]
_RISK = {"conservative": 0, "moderate": 1, "aggressive": 2}
_AGE = {"18-25": 0, "26-35": 1, "36-45": 2, "46-55": 3, "56+": 4}


def build_features(cust: pd.DataFrame, txns: pd.DataFrame, acts: pd.DataFrame, accounts: pd.DataFrame,
                   as_of: pd.Timestamp, dormant_days: int) -> pd.DataFrame:
    """One row per customer, using only data <= as_of."""
    t = txns[txns.traded_on <= as_of]
    a = acts[acts.activity_on <= as_of]
    d12 = t[t.traded_on > as_of - pd.Timedelta(days=365)]
    d3 = t[t.traded_on > as_of - pd.Timedelta(days=90)]

    g_all = t.groupby("customer_id").agg(last=("traded_on", "max"), avg_turnover=("turnover", "mean"))
    f12 = d12.groupby("customer_id").agg(frequency_12m=("traded_on", "count"), monetary_12m=("brokerage", "sum"))
    f3 = d3.groupby("customer_id").agg(frequency_3m=("traded_on", "count"))
    # peak trailing-12m brokerage across month-ends in the lookback = value when the customer was healthy
    t2 = t.copy()
    t2["ym"] = t2.traded_on.dt.to_period("M")
    m = t2.groupby(["customer_id", "ym"]).brokerage.sum().reset_index()
    peaks = (m.groupby("customer_id").apply(lambda x: x.set_index("ym").brokerage.rolling(12, min_periods=1).sum().max(),
                                            include_groups=False).rename("peak_monetary_12m"))
    a90 = a[a.activity_on > as_of - pd.Timedelta(days=90)].groupby("customer_id").size().rename("activity_90d")
    a30 = a[a.activity_on > as_of - pd.Timedelta(days=30)].groupby("customer_id").size().rename("activity_30d")
    acc = accounts.groupby("customer_id").agg(balance=("balance", "sum"), n_segments=("segment", "nunique"))

    df = cust[cust.onboarded_on <= as_of][["customer_id", "onboarded_on", "risk_profile", "age_band"]].copy()
    for part in (g_all, f12, f3, peaks, a90, a30, acc):
        df = df.merge(part, left_on="customer_id", right_index=True, how="left")
    for c in ["frequency_12m", "frequency_3m", "monetary_12m", "peak_monetary_12m", "avg_turnover",
              "activity_90d", "activity_30d", "balance", "n_segments"]:
        df[c] = df[c].fillna(0.0)
    ref = df["last"].fillna(df["onboarded_on"])
    df["recency_days"] = (as_of - ref).dt.days.clip(lower=0)
    df["tenure_days"] = (as_of - df.onboarded_on).dt.days
    df["risk_code"] = df.risk_profile.map(_RISK).fillna(1)
    df["age_code"] = df.age_band.map(_AGE).fillna(2)
    df["dormant_depth"] = df.recency_days / dormant_days
    return df.drop(columns=["onboarded_on", "risk_profile", "age_band", "last"])


def build_snapshot(cust, txns, acts, accounts, as_of, dormant_days, horizon_days, with_label=True) -> pd.DataFrame:
    df = build_features(cust, txns, acts, accounts, as_of, dormant_days)
    df = df[df.recency_days >= dormant_days].copy()  # only customers dormant AT as_of
    df["snapshot"] = as_of
    if with_label:
        fut = txns[(txns.traded_on > as_of) & (txns.traded_on <= as_of + pd.Timedelta(days=horizon_days))]
        df["label"] = df.customer_id.isin(set(fut.customer_id)).astype(int)
    return df


@dataclass
class TrainResult:
    model: xgb.XGBClassifier
    metrics: dict
    feature_names: list = field(default_factory=lambda: list(FEATURES))


def train(cust, txns, acts, accounts, as_of: pd.Timestamp, dormant_days: int = 90, horizon_days: int = 60,
          n_snapshots: int = 6, step_days: int = 30) -> TrainResult:
    """Temporal split. Latest usable snapshot = validation; earlier snapshots = training."""
    last_label_ok = as_of - pd.Timedelta(days=horizon_days)  # label window fully observed by as_of
    snaps = [last_label_ok - pd.Timedelta(days=step_days * i) for i in range(n_snapshots)][::-1]
    frames = [build_snapshot(cust, txns, acts, accounts, s, dormant_days, horizon_days) for s in snaps]
    val = frames[-1]
    # purge: training snapshots whose label window overlaps the validation snapshot are dropped (embargo)
    purge_before = snaps[-1] - pd.Timedelta(days=horizon_days)
    train_df = pd.concat([f for f, s in zip(frames[:-1], snaps[:-1]) if s <= purge_before], ignore_index=True)
    if len(train_df) < 50 or train_df.label.nunique() < 2 or val.label.nunique() < 2:
        raise ValueError("Not enough labelled history to train a reliable model")

    pos = max(train_df.label.sum(), 1)
    clf = xgb.XGBClassifier(
        n_estimators=120, max_depth=2, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8,
        min_child_weight=10, reg_lambda=10.0,
        scale_pos_weight=min((len(train_df) - pos) / pos, 8.0), eval_metric="logloss", random_state=42, n_jobs=1)
    clf.fit(train_df[FEATURES], train_df.label)

    base = make_pipeline(StandardScaler(), LogisticRegression(max_iter=500, class_weight="balanced"))
    base.fit(train_df[FEATURES], train_df.label)

    p = clf.predict_proba(val[FEATURES])[:, 1]
    pb = base.predict_proba(val[FEATURES])[:, 1]
    metrics = {
        "algorithm": "XGBoost (+ LogisticRegression baseline)",
        "data_origin": "synthetic demo data - metrics are NOT evidence of real-world performance",
        "validation": "temporal holdout (later snapshot, embargoed)",
        "train_rows": int(len(train_df)), "val_rows": int(len(val)),
        "train_positive_rate": round(float(train_df.label.mean()), 4),
        "val_positive_rate": round(float(val.label.mean()), 4),
        "val_snapshot": str(snaps[-1].date()), "horizon_days": horizon_days, "dormant_days": dormant_days,
        "roc_auc": round(float(roc_auc_score(val.label, p)), 4),
        "pr_auc": round(float(average_precision_score(val.label, p)), 4),
        "brier": round(float(brier_score_loss(val.label, p / max(p.max(), 1e-9))), 4),
        "baseline_roc_auc": round(float(roc_auc_score(val.label, pb)), 4),
        "baseline_pr_auc": round(float(average_precision_score(val.label, pb)), 4),
        "lift_top_decile": _lift(val.label.values, p, 0.1),
        # training-time distributions kept with the model version so drift can be measured later (see drift.py)
        "drift_reference": drift.build_reference(train_df, FEATURES, p),
    }
    return TrainResult(clf, metrics)


def _lift(y, p, frac) -> float:
    k = max(int(len(y) * frac), 1)
    top = y[np.argsort(-p)[:k]].mean()
    return round(float(top / max(y.mean(), 1e-9)), 3)


def score(model: xgb.XGBClassifier, snapshot: pd.DataFrame, top_k: int = 3) -> pd.DataFrame:
    """Probability + per-customer SHAP-style top factors (XGBoost native contributions)."""
    X = snapshot[FEATURES]
    prob = model.predict_proba(X)[:, 1]
    contribs = model.get_booster().predict(xgb.DMatrix(X), pred_contribs=True)[:, :-1]
    out = snapshot[["customer_id"]].copy()
    out["reactivation_prob"] = prob
    factors = []
    for row in contribs:
        idx = np.argsort(-np.abs(row))[:top_k]
        factors.append({FEATURES[i]: round(float(row[i]), 3) for i in idx})
    out["top_factors"] = factors
    return out
