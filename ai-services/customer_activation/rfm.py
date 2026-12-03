"""Dormancy detection, RFM scoring, segmentation. Pure pandas - no DB coupling."""
from __future__ import annotations

import pandas as pd


def dormancy_status(recency_days: float | None, dormant_days: int = 90, at_risk_days: int | None = None) -> str:
    """Configurable rule: no trade/activity for `dormant_days` => dormant; the window just before => at_risk."""
    at_risk_days = at_risk_days or int(dormant_days * 0.6)
    if recency_days is None:
        return "dormant"
    if recency_days >= dormant_days:
        return "dormant"
    if recency_days >= at_risk_days:
        return "at_risk"
    return "active"


def _quintile(s: pd.Series, ascending: bool) -> pd.Series:
    """1-5 score via rank-based quantiles (robust to ties). Higher is always better."""
    ranked = s.rank(method="first", ascending=ascending)
    return pd.qcut(ranked, 5, labels=[1, 2, 3, 4, 5]).astype(int)


def rfm_table(txns: pd.DataFrame, customers: pd.DataFrame, as_of: pd.Timestamp, window_days: int = 365,
              dormant_days: int = 90) -> pd.DataFrame:
    """txns: customer_id, traded_on, brokerage.  Uses only rows with traded_on <= as_of (no look-ahead)."""
    t = txns[(txns.traded_on <= as_of) & (txns.traded_on > as_of - pd.Timedelta(days=window_days))]
    g = t.groupby("customer_id").agg(last=("traded_on", "max"), frequency=("traded_on", "count"),
                                     monetary=("brokerage", "sum"))
    df = customers[["customer_id"]].merge(g, on="customer_id", how="left")
    df["frequency"] = df.frequency.fillna(0).astype(int)
    df["monetary"] = df.monetary.fillna(0.0)
    df["recency_days"] = (as_of - df["last"]).dt.days
    df["recency_days"] = df.recency_days.fillna(window_days).astype(int)
    df["r_score"] = _quintile(df.recency_days, ascending=False)
    df["f_score"] = _quintile(df.frequency, ascending=True)
    df["m_score"] = _quintile(df.monetary, ascending=True)
    df["rfm_segment"] = df.apply(_segment, axis=1)
    df["dormancy_status"] = df.recency_days.apply(lambda r: dormancy_status(r, dormant_days))
    return df.drop(columns=["last"])


def _segment(r) -> str:
    R, F, M = r.r_score, r.f_score, r.m_score
    if R >= 4 and F >= 4:
        return "Champions"
    if R >= 3 and F >= 3:
        return "Loyal"
    if R >= 4:
        return "Recent / New"
    if R <= 2 and F >= 4 and M >= 4:
        return "Can't Lose Them"
    if R <= 2 and F >= 3:
        return "At Risk Valuable"
    if R <= 2 and F <= 2 and M <= 2:
        return "Hibernating"
    return "Needs Attention"
