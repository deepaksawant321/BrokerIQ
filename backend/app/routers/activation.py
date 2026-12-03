"""Customers, dormant management, predictions, campaigns (Module A)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from .. import models as m
from ..core import audit, ensure_customer_access, present_customer, publish, require, scope_customer_ids
from ..db import get_db
from .. import services

from customer_activation.engine import campaign_results, recommend_campaign, run_activation_pipeline  # noqa: E402

router = APIRouter()


@router.get("/customers")
def customers(status: str | None = None, q: str | None = None, limit: int = 100, offset: int = 0,
              user=Depends(require("customers.view")), db: Session = Depends(get_db)):
    query = db.query(m.Customer)
    ids = scope_customer_ids(db, user)
    if ids is not None:
        query = query.filter(m.Customer.id.in_(ids))
    if status:
        query = query.filter(m.Customer.status == status)
    if q:
        query = query.filter(m.Customer.client_code.like(f"%{q}%"))
    total = query.count()
    rows = query.order_by(m.Customer.id).offset(offset).limit(min(limit, 500)).all()
    return {"total": total, "items": [present_customer(c, user) for c in rows]}


@router.get("/customers/{cid}")
def customer(cid: int, request: Request, user=Depends(require("customers.view")), db: Session = Depends(get_db)):
    ensure_customer_access(db, user, cid)
    c = db.get(m.Customer, cid)
    if not c:
        raise HTTPException(404)
    audit(db, user, "customer_viewed", "Customer", cid, request=request)
    return present_customer(c, user)


@router.get("/dormant")
def dormant(status: str = "dormant", min_prob: float = 0.0, limit: int = 100, offset: int = 0,
            user=Depends(require("activation.view")), db: Session = Depends(get_db)):
    """Dormant list ranked by priority. `kind` makes predicted vs actual explicit."""
    q = (db.query(m.Customer, m.CustomerSegment, m.CustomerPrediction)
         .join(m.CustomerSegment, (m.CustomerSegment.customer_id == m.Customer.id) & m.CustomerSegment.is_current)
         .outerjoin(m.CustomerPrediction, (m.CustomerPrediction.customer_id == m.Customer.id) & m.CustomerPrediction.is_current)
         .filter(m.CustomerSegment.dormancy_status == status))
    ids = scope_customer_ids(db, user)
    if ids is not None:
        q = q.filter(m.Customer.id.in_(ids))
    if min_prob:
        q = q.filter(m.CustomerPrediction.reactivation_prob >= min_prob)
    total = q.count()
    # NULLS LAST is not valid T-SQL; this CASE sorts customers without a prediction last on every dialect.
    rows = q.order_by(case((m.CustomerPrediction.priority_score.is_(None), 1), else_=0),
                      m.CustomerPrediction.priority_score.desc()).offset(offset).limit(min(limit, 500)).all()
    items = []
    for c, s, p in rows:
        rec = recommend_campaign(s.rfm_segment, p.reactivation_prob if p else 0, c.pref_channel)
        items.append({**present_customer(c, user), "recency_days": s.recency_days, "rfm_segment": s.rfm_segment,
                      "frequency": s.frequency, "monetary": round(s.monetary, 2),
                      "reactivation_prob": round(p.reactivation_prob, 3) if p else None,
                      "priority_score": p.priority_score if p else None, "clv_estimate": round(p.clv_estimate) if p else None,
                      "top_factors": p.top_factors if p else {}, "value_kind": "predicted", "recommendation": rec})
    return {"total": total, "items": items}


@router.get("/segments/summary")
def segments_summary(user=Depends(require("activation.view")), db: Session = Depends(get_db)):
    rows = (db.query(m.CustomerSegment.rfm_segment, m.CustomerSegment.dormancy_status, func.count(), func.avg(m.CustomerSegment.monetary))
            .filter_by(is_current=True).group_by(m.CustomerSegment.rfm_segment, m.CustomerSegment.dormancy_status).all())
    return [{"rfm_segment": r[0], "dormancy_status": r[1], "customers": r[2], "avg_monetary": round(float(r[3] or 0), 2)} for r in rows]


@router.post("/activation/run")
def run_pipeline(request: Request, user=Depends(require("activation.run")), db: Session = Depends(get_db)):
    days = int(db.get(m.SystemConfig, "dormancy_days").value)
    horizon = int(db.get(m.SystemConfig, "reactivation_horizon_days").value)
    res = run_activation_pipeline(db, m, date.today(), days, horizon)
    audit(db, user, "activation_pipeline_run", "AIModelVersion", res["model_version"], {"dormant": res["dormant"]}, request)
    return res


@router.post("/activation/track")
def track(user=Depends(require("activation.run")), db: Session = Depends(get_db)):
    return {"newly_reactivated": services.detect_reactivations(db)}


# ------------------------------------------------------------------ campaigns
class CampaignIn(BaseModel):
    name: str
    objective: str = ""
    channel: str
    offer: str = ""
    cost_per_contact: float = 0
    fixed_cost: float = 0
    min_prob: float = 0.0
    max_targets: int = 200
    holdout_pct: float = 0.15


@router.get("/campaigns")
def campaigns(user=Depends(require("activation.view")), db: Session = Depends(get_db)):
    out = []
    for c in db.query(m.Campaign).order_by(m.Campaign.id.desc()):
        n = db.query(m.CampaignTarget).filter_by(campaign_id=c.id).count()
        out.append({"id": c.id, "name": c.name, "channel": c.channel, "status": c.status, "offer": c.offer,
                    "start_date": str(c.start_date), "targets": n})
    return out


@router.post("/campaigns")
def create_campaign(body: CampaignIn, request: Request, user=Depends(require("campaigns.manage")), db: Session = Depends(get_db)):
    """Creates a campaign from the top-priority dormant customers. Consent and do-not-contact are hard filters;
    a random holdout is reserved so incremental impact can be measured honestly."""
    import random
    c = m.Campaign(name=body.name, objective=body.objective, channel=body.channel, offer=body.offer, status="draft",
                   cost_per_contact=body.cost_per_contact, fixed_cost=body.fixed_cost, created_by=user.id)
    db.add(c)
    db.flush()
    q = (db.query(m.Customer.id)
         .join(m.CustomerSegment, (m.CustomerSegment.customer_id == m.Customer.id) & m.CustomerSegment.is_current)
         .join(m.CustomerPrediction, (m.CustomerPrediction.customer_id == m.Customer.id) & m.CustomerPrediction.is_current)
         # `== True/False`, not `.is_()`: SQLAlchemy renders `IS 0` on SQL Server, which is invalid T-SQL.
         .filter(m.CustomerSegment.dormancy_status == "dormant", m.Customer.consent_marketing == True,  # noqa: E712
                 m.Customer.do_not_contact == False,  # noqa: E712
                 m.CustomerPrediction.reactivation_prob >= body.min_prob)
         .order_by(m.CustomerPrediction.priority_score.desc()).limit(body.max_targets))
    cids = [r[0] for r in q]
    rnd = random.Random(c.id)
    for cid in cids:
        rm = db.query(m.RelationshipManager).filter_by(customer_id=cid, is_current=True).first()
        db.add(m.CampaignTarget(campaign_id=c.id, customer_id=cid, advisor_id=rm.advisor_id if rm else None,
                                is_control=rnd.random() < body.holdout_pct))
    db.commit()
    audit(db, user, "campaign_created", "Campaign", c.id, {"targets": len(cids)}, request)
    publish(db, "campaign.created", None, {"campaign_id": c.id, "targets": len(cids)})
    return {"id": c.id, "targets": len(cids)}


@router.post("/campaigns/{cid}/launch")
def launch(cid: int, request: Request, user=Depends(require("campaigns.manage")), db: Session = Depends(get_db)):
    c = db.get(m.Campaign, cid)
    if not c or c.status != "draft":
        raise HTTPException(400, "Campaign not in draft")
    today = date.today()
    for t in db.query(m.CampaignTarget).filter_by(campaign_id=cid, is_control=False):
        t.contacted_on, t.status = today, "contacted"
    c.status, c.start_date = "active", today
    db.commit()
    audit(db, user, "campaign_launched", "Campaign", cid, request=request)
    return {"status": "active"}


@router.get("/campaigns/{cid}/results")
def results(cid: int, user=Depends(require("activation.view")), db: Session = Depends(get_db)):
    res = campaign_results(db, m, cid)
    synthetic = db.get(m.SystemConfig, "data_mode").value == "synthetic_demo"
    res["value_kind"] = "simulated" if synthetic else "actual"
    return res
