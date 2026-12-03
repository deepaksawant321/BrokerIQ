"""Module C: advisor assistant, knowledge base, advisor performance."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models as m
from ..core import audit, ensure_customer_access, require
from ..db import get_db
from .. import messaging, services

from advisor_assistant import copilot, meeting  # noqa: E402
from common.llm import PromptRejected  # noqa: E402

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


class MeetingIn(BaseModel):
    notes: str = Field(min_length=meeting.MIN_NOTES, max_length=meeting.MAX_NOTES)
    channel: Literal["meeting", "call", "email", "chat"] = "meeting"
    call_id: int | None = None


@router.post("/advisor/customer/{cid}/meeting-summary")
def meeting_summary(cid: int, body: MeetingIn, request: Request, user=Depends(require("advisor.use")), db: Session = Depends(get_db)):
    """Structured summary of the advisor's own meeting notes. Saved as a DRAFT; it reaches the customer's interaction
    history only when an advisor approves it (see `decide`). Nothing is sent to the customer."""
    ensure_customer_access(db, user, cid)
    c = db.get(m.Customer, cid)
    if not c:
        raise HTTPException(404)
    if body.call_id is not None:
        call = db.get(m.Call, body.call_id)
        if not call or call.customer_id != cid:
            raise HTTPException(422, "call_id does not belong to this customer")
    try:
        out = meeting.summarise_meeting(services.make_llm(db), body.notes, c.client_code, services.active_rules(db), user.id)
    except PromptRejected as e:
        raise HTTPException(422, str(e))
    # `sources` carries the filing metadata for this kind (channel / linked call) so approval can create the interaction.
    rec = m.AdvisorRecommendation(customer_id=cid, advisor_id=user.advisor_id, kind="meeting_summary", content=out["content"],
                                  sources=[{"channel": body.channel, "call_id": body.call_id}], is_mock=out["is_mock"],
                                  approval_status="draft")
    db.add(rec)
    db.commit()
    audit(db, user, "meeting_summary_generated", "AdvisorRecommendation", rec.id,
          {"notes_chars": len(body.notes), "flags": len(out["flags"])}, request)  # never log the notes themselves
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
    """Human-in-the-loop gate: nothing is sent without an advisor approving it. Approval only marks the draft;
    delivery is a separate explicit step (POST .../send) that re-checks consent."""
    r = db.get(m.AdvisorRecommendation, rid)
    if not r:
        raise HTTPException(404)
    ensure_customer_access(db, user, r.customer_id)
    if r.approval_status == "sent":
        raise HTTPException(409, "This message was already sent and can no longer be changed")
    if r.kind == "meeting_summary" and r.approval_status != "draft":
        raise HTTPException(409, "This summary has already been decided")  # approving twice would file it twice
    if body.edited_content:
        r.content = body.edited_content
    r.approval_status = "approved" if body.approve else "rejected"
    r.approved_by = user.id
    detail = {"approved": body.approve}
    if r.kind == "meeting_summary" and body.approve:
        # Approval files the (possibly edited) summary to the shared customer record, where Customer 360 shows it.
        meta = (r.sources or [{}])[0]
        it = m.CustomerInteraction(customer_id=r.customer_id, advisor_id=r.advisor_id, call_id=meta.get("call_id"),
                                   channel=meta.get("channel", "meeting"), summary=r.content)
        db.add(it)
        db.flush()
        detail["interaction_id"] = it.id
    db.commit()
    audit(db, user, "recommendation_decision", "AdvisorRecommendation", rid, detail, request)
    return {"approval_status": r.approval_status, **({"interaction_id": detail["interaction_id"]} if "interaction_id" in detail else {})}


class SendIn(BaseModel):
    channel: Literal["email", "sms", "whatsapp"] | None = None  # must equal the customer's preference if given


@router.get("/advisor/messaging")
def messaging_info(user=Depends(require("advisor.approve"))):
    return messaging.provider_info()


@router.post("/advisor/recommendations/{rid}/send")
def send(rid: int, body: SendIn, request: Request, user=Depends(require("advisor.approve")), db: Session = Depends(get_db)):
    """Deliver an advisor-APPROVED follow-up draft. Gates are re-checked now because consent can change after approval.
    Default provider is a mock (nothing leaves the machine); the attempt is logged either way."""
    r = db.get(m.AdvisorRecommendation, rid)
    if not r:
        raise HTTPException(404)
    ensure_customer_access(db, user, r.customer_id)
    cust = db.get(m.Customer, r.customer_id)
    try:
        channel = messaging.check_gates(cust, r, body.channel)
        provider, status, msg_id = messaging.deliver(cust, channel, "Following up from your advisor", r.content)
        error = None
    except messaging.SendBlocked as e:
        audit(db, user, "message_send_blocked", "AdvisorRecommendation", rid, {"reason": str(e)}, request)
        raise HTTPException(409, str(e))
    except messaging.DeliveryFailed as e:
        provider, status, msg_id, error, channel = messaging._provider_name(), "failed", None, str(e), cust.pref_channel
    log = m.OutboundMessage(recommendation_id=rid, customer_id=r.customer_id, channel=channel, provider=provider, status=status,
                            provider_message_id=msg_id, error=error, sent_by=user.id)
    db.add(log)
    if status != "failed":
        r.approval_status = "sent"
        db.add(m.CustomerInteraction(customer_id=r.customer_id, advisor_id=r.advisor_id, channel=channel,
                                     summary=f"[{status.upper()} via {provider}] {r.content}"))
    db.commit()
    audit(db, user, "message_send_attempt", "AdvisorRecommendation", rid,
          {"channel": channel, "provider": provider, "status": status}, request)
    if status == "failed":
        raise HTTPException(502, error)
    return {"status": status, "provider": provider, "channel": channel, "outbound_id": log.id}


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
