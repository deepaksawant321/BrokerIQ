"""Module A orchestration: DB <-> pandas <-> ML. Reads/writes the shared schema only."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

import drift as D
import propensity as P
from customer_activation.rfm import rfm_table

CHANNEL_PLAYBOOK = {
    "Can't Lose Them": ("call", "Personal RM call + review of portfolio and market view"),
    "At Risk Valuable": ("call", "RM call with relevant research digest"),
    "Hibernating": ("email", "Low-cost re-engagement email series (platform features, learning content)"),
    "Needs Attention": ("whatsapp", "Short check-in with a relevant market-education nudge"),
    "Loyal": ("email", "Product discovery mailer"),
    "Champions": ("email", "Loyalty / referral touchpoint"),
    "Recent / New": ("whatsapp", "Onboarding-style nudge for the next trade"),
}


def load_frames(db, m):
    """Load shared tables into DataFrames."""
    q = db.get_bind()
    # Data minimisation: select only the non-PII columns the models need (name/email/phone stay encrypted & unread).
    C = m.Customer
    cust = pd.read_sql(db.query(C.id, C.onboarded_on, C.risk_profile, C.age_band, C.consent_marketing, C.do_not_contact).statement,
                       q).rename(columns={"id": "customer_id"})
    cust["onboarded_on"] = pd.to_datetime(cust.onboarded_on)
    txns = pd.read_sql(db.query(m.Transaction).statement, q)
    txns["traded_on"] = pd.to_datetime(txns.traded_on)
    for c in ("turnover", "brokerage"):
        txns[c] = txns[c].astype(float)
    acts = pd.read_sql(db.query(m.CustomerActivity).statement, q)
    acts["activity_on"] = pd.to_datetime(acts.activity_on)
    acc = pd.read_sql(db.query(m.CustomerAccount).statement, q)
    acc["balance"] = acc.balance.astype(float)
    return cust, txns, acts, acc


def run_activation_pipeline(db, m, as_of: date, dormant_days: int = 90, horizon_days: int = 60) -> dict:
    """Segment + train + score. Returns a summary. Safe to re-run (previous rows flagged is_current=False)."""
    cust, txns, acts, acc = load_frames(db, m)
    ts = pd.Timestamp(as_of)

    seg = rfm_table(txns, cust, ts, dormant_days=dormant_days)
    db.query(m.CustomerSegment).update({"is_current": False})
    db.bulk_insert_mappings(m.CustomerSegment, [dict(
        customer_id=int(r.customer_id), as_of=as_of, recency_days=int(r.recency_days), frequency=int(r.frequency),
        monetary=float(r.monetary), r_score=int(r.r_score), f_score=int(r.f_score), m_score=int(r.m_score),
        rfm_segment=r.rfm_segment, dormancy_status=r.dormancy_status, is_current=True) for r in seg.itertuples()])
    status = dict(zip(seg.customer_id.astype(int), seg.dormancy_status))
    # Customer.status mirrors dormancy (bulk update by status groups)
    for st in ("dormant", "at_risk", "active"):
        ids = [int(c) for c, s in status.items() if s == st]
        for i in range(0, len(ids), 500):
            db.query(m.Customer).filter(m.Customer.id.in_(ids[i:i + 500]), m.Customer.status != "closed").update(
                {"status": st}, synchronize_session=False)
    db.commit()

    result = P.train(cust, txns, acts, acc, ts, dormant_days, horizon_days)
    ver = f"{datetime.utcnow():%Y%m%d%H%M%S}"
    db.query(m.AIModelVersion).filter_by(module="customer_activation", is_active=True).update({"is_active": False})
    mv = m.AIModelVersion(name="reactivation-propensity", version=ver, module="customer_activation",
                          algorithm="XGBoost", train_cutoff=as_of, metrics=result.metrics, is_active=True,
                          notes="Temporal split with embargo; labels from trades in horizon window.")
    db.add(mv)
    db.commit()

    snap = P.build_snapshot(cust, txns, acts, acc, ts, dormant_days, horizon_days, with_label=False)
    sc = P.score(result.model, snap)
    snap = snap.merge(sc, on="customer_id")
    # CLV proxy: peak trailing-12m brokerage x 2-year horizon (historical, undiscounted - documented in docs/)
    snap["clv_estimate"] = snap.peak_monetary_12m * 2.0
    exp_value = snap.reactivation_prob * snap.clv_estimate
    snap["priority_score"] = (exp_value.rank(pct=True) * 100).round(1)

    db.query(m.CustomerPrediction).update({"is_current": False})
    db.bulk_insert_mappings(m.CustomerPrediction, [dict(
        customer_id=int(r.customer_id), model_version_id=mv.id, as_of=as_of, reactivation_prob=float(r.reactivation_prob),
        priority_score=float(r.priority_score), clv_estimate=float(r.clv_estimate), top_factors=r.top_factors,
        value_kind="predicted", is_current=True) for r in snap.itertuples()])
    db.commit()
    return {"model_version": ver, "metrics": result.metrics, "scored": int(len(snap)),
            "dormant": int((seg.dormancy_status == "dormant").sum()),
            "at_risk": int((seg.dormancy_status == "at_risk").sum())}


def recommend_campaign(segment: str, prob: float, pref_channel: str) -> dict:
    channel, play = CHANNEL_PLAYBOOK.get(segment, ("email", "General re-engagement"))
    if prob >= 0.3 and channel != "call":
        channel, play = "call", f"High propensity - upgrade to RM call. {play}"
    return {"channel": channel, "play": play, "customer_pref_channel": pref_channel,
            "note": "Subject to consent and do-not-contact checks at send time"}


def campaign_results(db, m, campaign_id: int, window_days: int = 60) -> dict:
    """Incremental analysis from actual transactions in the post-contact window: treated vs holdout control.

    incremental_brokerage = treated_total - control_mean_per_head * n_treated   (difference-in-means)
    """
    camp = db.get(m.Campaign, campaign_id)
    rows = db.query(m.CampaignTarget).filter_by(campaign_id=campaign_id).all()
    if not rows:
        return {"campaign_id": campaign_id, "targets": 0}
    q = db.get_bind()
    txns = pd.read_sql(db.query(m.Transaction.customer_id, m.Transaction.traded_on, m.Transaction.brokerage).statement, q)
    txns["traded_on"] = pd.to_datetime(txns.traded_on)
    txns["brokerage"] = txns.brokerage.astype(float)
    by_cust = {k: g for k, g in txns.groupby("customer_id")}
    today = pd.Timestamp(date.today())
    treated, control = [], []
    for r in rows:
        start = pd.Timestamp(r.contacted_on or camp.start_date)
        end = min(start + pd.Timedelta(days=window_days), today)
        g = by_cust.get(r.customer_id)
        post = g[(g.traded_on > start) & (g.traded_on <= end)] if g is not None else None
        rec = (0 if post is None or post.empty else 1, 0.0 if post is None else float(post.brokerage.sum()))
        (control if r.is_control else treated).append(rec)
    nt, nc = len(treated), len(control)
    rt = sum(x[0] for x in treated) / nt if nt else 0.0
    rc = sum(x[0] for x in control) / nc if nc else 0.0
    bt = sum(x[1] for x in treated)
    bc_head = (sum(x[1] for x in control) / nc) if nc else 0.0
    incremental = bt - bc_head * nt
    cost = camp.fixed_cost + camp.cost_per_contact * nt
    return {
        "campaign_id": campaign_id, "name": camp.name, "targets": nt + nc, "treated": nt, "control": nc,
        "treated_reactivation_rate": round(rt, 4), "control_reactivation_rate": round(rc, 4),
        "uplift_pp": round((rt - rc) * 100, 2),
        "treated_brokerage": round(bt, 2), "incremental_brokerage": round(incremental, 2),
        "cost": round(cost, 2), "roi": round((incremental - cost) / cost, 3) if cost else None,
        "window_days": window_days,
        "caveat": "Small control group => wide uncertainty; treat as directional, not statistically conclusive."
                  if nc < 100 else "",
    }


def run_drift_check(db, m, as_of: date, dormant_days: int = 90, horizon_days: int = 60, user_id: int | None = None) -> dict:
    """Compare the population being scored now with what the active model was trained on, and (where outcomes have
    matured) how its earlier predictions actually performed. Persists a DriftReport."""
    mv = db.query(m.AIModelVersion).filter_by(module="customer_activation", is_active=True).first()
    ref = (mv.metrics or {}).get("drift_reference") if mv else None
    if not mv or not ref:
        raise ValueError("No active model with a stored training reference - run the activation pipeline first")
    cust, txns, acts, acc = load_frames(db, m)
    ts = pd.Timestamp(as_of)
    cur = P.build_snapshot(cust, txns, acts, acc, ts, dormant_days, horizon_days, with_label=False)
    preds = [float(p) for (p,) in db.query(m.CustomerPrediction.reactivation_prob).filter_by(is_current=True,
             model_version_id=mv.id)]
    cmp = D.compare(ref, cur, preds)

    # realised performance: predictions from earlier runs whose horizon has fully elapsed
    cutoff = (ts - pd.Timedelta(days=horizon_days)).date()
    rows = (db.query(m.CustomerPrediction.customer_id, m.CustomerPrediction.as_of, m.CustomerPrediction.reactivation_prob)
            .filter(m.CustomerPrediction.as_of <= cutoff).all())
    y, s_ = [], []
    if rows:
        last_trade = txns.groupby("customer_id").traded_on.apply(lambda x: x.values)
        for cid, a, p in rows:
            t0 = pd.Timestamp(a)
            tr = last_trade.get(cid)
            hit = bool(tr is not None and ((tr > np.datetime64(t0)) & (tr <= np.datetime64(t0 + pd.Timedelta(days=horizon_days)))).any())
            y.append(int(hit)); s_.append(p)
    realised = D.realised_auc(y, s_) if y else None
    train_auc = (mv.metrics or {}).get("roc_auc")
    status, retrain, reasons = D.verdict(cmp, realised, train_auc)
    rep = m.DriftReport(model_version_id=mv.id, as_of=as_of, status=status, max_feature_psi=cmp["max_feature_psi"],
                        score_psi=cmp["score_psi"], realised_auc=realised, n_current=cmp["n_current"],
                        retrain_recommended=retrain, triggered_by=user_id,
                        details={"features": cmp["features"], "max_feature": cmp["max_feature"], "reasons": reasons,
                                 "matured_predictions": len(y),
                                 "realised_note": None if realised is not None else
                                 f"not measurable yet: need >= {D.MIN_REALISED} matured predictions with both outcomes (have {len(y)})",
                                 "thresholds": {"moderate": D.MODERATE, "significant": D.SIGNIFICANT}})
    db.add(rep)
    db.commit()
    return {"id": rep.id, "status": status, "retrain_recommended": retrain, "reasons": reasons}
