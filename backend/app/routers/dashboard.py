"""Executive dashboard. Every metric carries kind = actual | predicted | simulated.

actual     computed from recorded rows in the database
predicted  model output (probabilities, expected values)
simulated  derived from synthetic demo data (campaign financials while data_mode == synthetic_demo)
"""
from fastapi import APIRouter, Depends
from sqlalchemy import extract, func
from sqlalchemy.orm import Session

from .. import models as m
from ..core import require
from ..db import get_db

from customer_activation.engine import campaign_results  # noqa: E402

router = APIRouter()


def metric(value, kind, label=None, unit=None):
    return {"value": value, "kind": kind, **({"label": label} if label else {}), **({"unit": unit} if unit else {})}


@router.get("/dashboard/executive")
def executive(user=Depends(require("dashboard.view")), db: Session = Depends(get_db)):
    synthetic = db.get(m.SystemConfig, "data_mode").value == "synthetic_demo"
    fin_kind = "simulated" if synthetic else "actual"

    # --- customer intelligence
    status = dict(db.query(m.Customer.status, func.count()).group_by(m.Customer.status).all())
    total = sum(status.values())
    pot = (db.query(func.sum(m.CustomerPrediction.reactivation_prob * m.CustomerPrediction.clv_estimate))
           .filter_by(is_current=True).scalar() or 0)
    reactivated = db.query(m.CampaignTarget).filter_by(status="reactivated").count()
    customers = {
        "total_customers": metric(total, "actual"), "dormant": metric(status.get("dormant", 0), "actual"),
        "at_risk": metric(status.get("at_risk", 0), "actual"),
        "reactivation_potential": metric(round(float(pot), 0), "predicted", "Expected brokerage value (prob x CLV proxy), INR"),
        "reactivated": metric(reactivated, fin_kind, "Targets who traded after campaign contact"),
    }

    # --- call intelligence
    n_calls = db.query(m.CallAnalysis).count()
    pend = db.query(m.ComplianceAlert).filter_by(review_status="pending").count()
    n_alerts = db.query(m.ComplianceAlert).count()
    reviewed = db.query(m.ComplianceAlert).filter(m.ComplianceAlert.review_status != "pending").count()
    fp = db.query(m.ComplianceAlert).filter_by(review_status="false_positive").count()
    calls_review = (db.query(m.ComplianceAlert.call_id).filter_by(review_status="pending").distinct().count())
    dist = dict(db.query(m.ComplianceAlert.risk_category, func.count()).group_by(m.ComplianceAlert.risk_category).all())
    calls = {
        "calls_analysed": metric(n_calls, "actual"), "calls_requiring_review": metric(calls_review, "actual"),
        "pending_alerts": metric(pend, "actual"),
        "risk_distribution": {"value": dist, "kind": "actual"},
        "review_completion_pct": metric(round(100 * reviewed / n_alerts, 1) if n_alerts else None, "actual"),
        "false_positive_rate_pct": metric(round(100 * fp / reviewed, 1) if reviewed else None, "actual",
                                          "Of human-reviewed alerts; null until reviews exist"),
        "avg_quality_score": metric(round(float(db.query(func.avg(m.CallAnalysis.quality_score)).scalar() or 0), 1), "actual"),
    }

    # --- advisor intelligence
    recs = db.query(m.AdvisorRecommendation).count()
    appr = db.query(m.AdvisorRecommendation).filter_by(approval_status="approved").count()
    advisors = {
        "total_advisors": metric(db.query(m.Advisor).filter_by(is_active=True).count(), "actual"),
        "customer_interactions": metric(db.query(m.CustomerInteraction).count(), "actual"),
        "ai_recommendations": metric(recs, "actual"),
        "recommendation_approval_rate_pct": metric(round(100 * appr / recs, 1) if recs else None, "actual"),
    }

    # --- business performance (aggregated over campaigns that have a holdout)
    camp = {"campaigns": 0, "treated": 0, "reactivated_t": 0, "control": 0, "reactivated_c": 0, "incr": 0.0, "cost": 0.0}
    for c in db.query(m.Campaign).filter(m.Campaign.status.in_(["active", "completed"])):
        r = campaign_results(db, m, c.id)
        if not r.get("treated"):
            continue
        camp["campaigns"] += 1
        camp["treated"] += r["treated"]
        camp["control"] += r["control"]
        camp["reactivated_t"] += round(r["treated_reactivation_rate"] * r["treated"])
        camp["reactivated_c"] += round(r["control_reactivation_rate"] * r["control"])
        camp["incr"] += r["incremental_brokerage"]
        camp["cost"] += r["cost"]
    business = {
        "campaigns_measured": metric(camp["campaigns"], "actual"),
        "campaign_conversion_pct": metric(round(100 * camp["reactivated_t"] / camp["treated"], 2) if camp["treated"] else None, fin_kind),
        "control_conversion_pct": metric(round(100 * camp["reactivated_c"] / camp["control"], 2) if camp["control"] else None, fin_kind),
        "incremental_revenue": metric(round(camp["incr"], 0), fin_kind, "Incremental brokerage vs holdout, INR"),
        "campaign_expenditure": metric(round(camp["cost"], 0), fin_kind, "INR"),
        "campaign_roi": metric(round((camp["incr"] - camp["cost"]) / camp["cost"], 2) if camp["cost"] else None, fin_kind,
                               "(incremental revenue - cost) / cost"),
    }
    return {"data_mode": "synthetic_demo" if synthetic else "production",
            "banner": "All data in this environment is synthetic. Campaign financials are SIMULATED." if synthetic else None,
            "customers": customers, "calls": calls, "advisors": advisors, "business": business}


@router.get("/dashboard/trends")
def trends(user=Depends(require("dashboard.view")), db: Session = Depends(get_db)):
    """Monthly brokerage (actual) and distinct active traders for the last 12 months."""
    # extract() renders per dialect (strftime / DATEPART) with no bind parameters, so SELECT and GROUP BY match on SQL Server.
    # (group_by(1) is rejected by SQLAlchemy 2.0, and FORMAT() would bind its pattern as two different parameters.)
    yr, mo = extract("year", m.Transaction.traded_on), extract("month", m.Transaction.traded_on)
    rows = (db.query(yr, mo, func.sum(m.Transaction.brokerage), func.count(func.distinct(m.Transaction.customer_id)))
            .group_by(yr, mo).order_by(yr, mo).all())
    return [{"month": f"{int(r[0]):04d}-{int(r[1]):02d}", "brokerage": round(float(r[2]), 0), "active_traders": r[3], "kind": "actual"}
            for r in rows][-13:]
