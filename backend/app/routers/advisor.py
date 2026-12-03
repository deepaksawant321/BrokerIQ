"""Module C: advisor assistant, knowledge base, advisor performance."""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models as m
from ..core import audit, ensure_customer_access, require
from ..db import get_db
from .. import services

from advisor_assistant import copilot  # noqa: E402

router = APIRouter()


@router.get("/advisor/customer/{cid}/360")
def customer_360(cid: int, request: Request, user=Depends(require("customers.view")), db: Session = Depends(get_db)):
    ensure_customer_access(db, user, cid)
    if not db.get(m.Customer, cid):
        raise HTTPException(404)
    audit(db, user, "customer_360_viewed", "Customer", cid, request=request)
    return copilot.customer_360(db, m, cid)


@router.post("/advisor/customer/{cid}/suggestions")
def suggestions(cid: int, user=Depends(require("advisor.use")), db: Session = Depends(get_db)):
    ensure_customer_access(db, user, cid)
    out = copilot.engagement_suggestions(services.make_llm(db), db, m, cid, user.id)
    db.add(m.AdvisorRecommendation(customer_id=cid, advisor_id=user.advisor_id, kind="engagement", content=out["suggestions"],
                                   sources=[s["title"] for s in out["sources"]], is_mock=out["is_mock"]))
    db.commit()
    return out


class DraftIn(BaseModel):
    call_id: int | None = None


@router.post("/advisor/customer/{cid}/follow-up-draft")
def draft(cid: int, body: DraftIn, user=Depends(require("advisor.use")), db: Session = Depends(get_db)):
    ensure_customer_access(db, user, cid)
    out = copilot.follow_up_draft(services.make_llm(db), db, m, cid, body.call_id, user.id)
    if out.get("blocked"):
        raise HTTPException(409, out["reason"])
    rec = m.AdvisorRecommendation(customer_id=cid, advisor_id=user.advisor_id, kind="follow_up_draft", content=out["draft"],
                                  is_mock=out["is_mock"], approval_status="draft")
    db.add(rec)
    db.commit()
    return {**out, "recommendation_id": rec.id}


class QueryIn(BaseModel):
    question: str


@router.post("/advisor/query")
def query(body: QueryIn, request: Request, user=Depends(require("advisor.use")), db: Session = Depends(get_db)):
    out = copilot.answer_query(services.make_llm(db), db, m, body.question, user.id)
    audit(db, user, "advisor_query", "Knowledge", None, {"refused": out["refused"], "sources": len(out["sources"])}, request)
    return out


@router.get("/advisor/recommendations")
def recommendations(customer_id: int | None = None, status: str | None = None, user=Depends(require("advisor.use")),
                    db: Session = Depends(get_db)):
    q = db.query(m.AdvisorRecommendation)
    if user.role.name == "Relationship Manager":
        q = q.filter(m.AdvisorRecommendation.advisor_id == user.advisor_id)
    if customer_id:
        q = q.filter(m.AdvisorRecommendation.customer_id == customer_id)
    if status:
        q = q.filter(m.AdvisorRecommendation.approval_status == status)
    return [{"id": r.id, "customer_id": r.customer_id, "kind": r.kind, "content": r.content, "is_mock": r.is_mock,
             "approval_status": r.approval_status, "created_at": r.created_at.isoformat()}
            for r in q.order_by(m.AdvisorRecommendation.id.desc()).limit(100)]


class ApproveIn(BaseModel):
    approve: bool
    edited_content: str | None = None


@router.post("/advisor/recommendations/{rid}/decision")
def decide(rid: int, body: ApproveIn, request: Request, user=Depends(require("advisor.approve")), db: Session = Depends(get_db)):
    """Human-in-the-loop gate: nothing is 'sent' without an advisor approving it. (Delivery itself is out of scope
    for this build - the approved draft is marked and audited; integration with the messaging provider is a pending item.)"""
    r = db.get(m.AdvisorRecommendation, rid)
    if not r:
        raise HTTPException(404)
    ensure_customer_access(db, user, r.customer_id)
    if body.edited_content:
        r.content = body.edited_content
    r.approval_status = "approved" if body.approve else "rejected"
    r.approved_by = user.id
    db.commit()
    audit(db, user, "recommendation_decision", "AdvisorRecommendation", rid, {"approved": body.approve}, request)
    return {"approval_status": r.approval_status}


# ------------------------------------------------------------------ knowledge base
@router.get("/knowledge")
def knowledge(user=Depends(require("knowledge.view")), db: Session = Depends(get_db)):
    q = db.query(m.KnowledgeDocument)
    if user.role.name not in ("Super Admin", "Compliance Officer"):
        q = q.filter_by(is_approved=True)
    return [{"id": d.id, "title": d.title, "category": d.category, "is_approved": d.is_approved, "version": d.version,
             "body": d.body, "updated_at": d.updated_at.isoformat()} for d in q]


class DocIn(BaseModel):
    title: str
    category: str
    body: str


@router.post("/knowledge")
def add_doc(body: DocIn, request: Request, user=Depends(require("knowledge.manage")), db: Session = Depends(get_db)):
    d = m.KnowledgeDocument(**body.model_dump(), is_approved=False)
    db.add(d)
    db.commit()
    audit(db, user, "kb_doc_created", "KnowledgeDocument", d.id, request=request)
    return {"id": d.id, "is_approved": False}


@router.post("/knowledge/{did}/approve")
def approve_doc(did: int, request: Request, user=Depends(require("knowledge.manage")), db: Session = Depends(get_db)):
    d = db.get(m.KnowledgeDocument, did)
    if not d:
        raise HTTPException(404)
    d.is_approved, d.approved_by, d.updated_at = True, user.id, datetime.utcnow()
    db.commit()
    audit(db, user, "kb_doc_approved", "KnowledgeDocument", did, request=request)
    return {"ok": True}


# ------------------------------------------------------------------ advisor performance
@router.get("/advisors/performance")
def performance(user=Depends(require("customers.view")), db: Session = Depends(get_db)):
    out = []
    for a in db.query(m.Advisor).filter_by(is_active=True):
        book = db.query(m.RelationshipManager).filter_by(advisor_id=a.id, is_current=True).count()
        calls = db.query(m.Call).filter_by(advisor_id=a.id).count()
        interactions = db.query(m.CustomerInteraction).filter_by(advisor_id=a.id).count()
        recs = db.query(m.AdvisorRecommendation).filter_by(advisor_id=a.id).count()
        approved = db.query(m.AdvisorRecommendation).filter_by(advisor_id=a.id, approval_status="approved").count()
        contacted = db.query(m.CampaignTarget).filter_by(advisor_id=a.id, is_control=False).filter(m.CampaignTarget.contacted_on.isnot(None)).count()
        react = db.query(m.CampaignTarget).filter_by(advisor_id=a.id, status="reactivated").count()
        q = db.query(func.avg(m.CallAnalysis.quality_score)).join(m.Call, m.Call.id == m.CallAnalysis.call_id).filter(m.Call.advisor_id == a.id).scalar()
        out.append({"advisor_id": a.id, "code": a.code, "name": a.full_name, "branch": a.branch, "book_size": book, "calls": calls,
                    "interactions": interactions, "ai_recommendations": recs, "recs_approved": approved,
                    "campaign_contacts": contacted, "reactivated": react,
                    "reactivation_rate": round(react / contacted, 3) if contacted else None,
                    "avg_call_quality": round(float(q), 1) if q is not None else None})
    return out
