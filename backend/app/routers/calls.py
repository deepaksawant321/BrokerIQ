"""Module B: call upload, transcripts, compliance alerts, human review, rules."""
import os
import uuid
from datetime import datetime

from fastapi.responses import JSONResponse
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import models as m
from ..config import get_settings
from ..core import audit, ensure_customer_access, publish, require
from ..db import get_db
from ..crypto import write_recording
from ..security import mask_text
from .. import jobs, services

router = APIRouter()
S = get_settings()
MAX_AUDIO = 25 * 1024 * 1024
ALLOWED = {".wav", ".mp3", ".m4a", ".ogg", ".flac"}


@router.post("/calls/upload")
async def upload_call(request: Request, customer_id: int = Form(...), advisor_id: int = Form(...),
                      consent_verified: bool = Form(False), scenario: str | None = Form(None),
                      file: UploadFile = File(...), user=Depends(require("calls.upload")), db: Session = Depends(get_db)):
    ensure_customer_access(db, user, customer_id)
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED:
        raise HTTPException(422, f"Unsupported audio type; allowed: {sorted(ALLOWED)}")
    data = await file.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO:
        raise HTTPException(413, "Audio exceeds 25 MB")
    if not db.get(m.Customer, customer_id) or not db.get(m.Advisor, advisor_id):
        raise HTTPException(404, "Customer or advisor not found")
    os.makedirs(S.recordings_dir, exist_ok=True)
    path = os.path.join(S.recordings_dir, f"{uuid.uuid4().hex}{ext}.enc")  # server-generated name: no path traversal
    write_recording(path, data)  # encrypted at rest; plaintext audio is never written to disk
    call = m.Call(customer_id=customer_id, advisor_id=advisor_id, audio_path=path, consent_verified=consent_verified)
    db.add(call)
    db.commit()
    audit(db, user, "call_uploaded", "Call", call.id, {"bytes": len(data)}, request)
    if S.call_processing == "async":
        # Consent is checked up front so a refused call fails fast instead of sitting in the queue.
        cust = db.get(m.Customer, customer_id)
        if not (consent_verified and cust.consent_call_recording):
            call.status = "failed"
            db.commit()
            raise HTTPException(409, "Recording consent not verified for this customer; call will not be processed.")
        call.status = "queued"
        job = jobs.enqueue(db, "call.process", {"call_id": call.id, "ext": ext, "scenario": scenario}, user.id)
        return JSONResponse({"call_id": call.id, "queued": True, "job_id": job.id, "status": "queued"}, status_code=202)
    try:
        return services.process_call(db, call, data, file.filename, user, scenario)
    except PermissionError as e:
        raise HTTPException(409, str(e))


@router.get("/jobs/{job_id}")
def job_status(job_id: int, user=Depends(require("calls.view")), db: Session = Depends(get_db)):
    j = db.get(m.Job, job_id)
    if not j:
        raise HTTPException(404)
    if j.kind == "call.process":  # same visibility as the call itself
        c = db.get(m.Call, j.payload.get("call_id"))
        if user.role.name == "Relationship Manager" and (not c or c.advisor_id != user.advisor_id):
            raise HTTPException(404)
    return {"id": j.id, "kind": j.kind, "status": j.status, "attempts": j.attempts, "max_attempts": j.max_attempts,
            "result": j.result, "error": j.error, "created_at": j.created_at.isoformat(),
            "finished_at": j.finished_at.isoformat() if j.finished_at else None}


@router.get("/calls")
def calls(limit: int = 100, user=Depends(require("calls.view")), db: Session = Depends(get_db)):
    q = db.query(m.Call, m.CallAnalysis).outerjoin(m.CallAnalysis, m.CallAnalysis.call_id == m.Call.id).filter(m.Call.deleted_at.is_(None))
    if user.role.name == "Relationship Manager":
        q = q.filter(m.Call.advisor_id == user.advisor_id)
    out = []
    for c, a in q.order_by(m.Call.id.desc()).limit(min(limit, 500)):
        alerts = db.query(m.ComplianceAlert).filter_by(call_id=c.id).count()
        out.append({"id": c.id, "customer_id": c.customer_id, "advisor_id": c.advisor_id, "started_at": c.started_at.isoformat(),
                    "duration_sec": c.duration_sec, "status": c.status, "alerts": alerts,
                    "overall_risk": a.overall_risk if a else None, "quality_score": a.quality_score if a else None,
                    "sentiment": a.sentiment if a else None, "is_mock": a.is_mock if a else None})
    return out


@router.get("/calls/{call_id}")
def call_detail(call_id: int, request: Request, user=Depends(require("calls.view")), db: Session = Depends(get_db)):
    c = db.get(m.Call, call_id)
    if not c or c.deleted_at:
        raise HTTPException(404)
    a = db.query(m.CallAnalysis).filter_by(call_id=call_id).first()
    out = {"id": c.id, "customer_id": c.customer_id, "advisor_id": c.advisor_id, "status": c.status,
           "retention_until": str(c.retention_until), "started_at": c.started_at.isoformat(),
           "analysis": None if not a else {"summary": a.summary, "sentiment": a.sentiment, "quality_score": a.quality_score,
                                           "overall_risk": a.overall_risk, "is_mock": a.is_mock, "detail": a.detail,
                                           "disclaimer": "AI/rule output - potential risks only, not confirmed violations."}}
    return out


@router.get("/calls/{call_id}/transcript")
def transcript(call_id: int, request: Request, user=Depends(require("transcripts.view")), db: Session = Depends(get_db)):
    t = db.query(m.CallTranscript).filter_by(call_id=call_id).first()
    if not t:
        raise HTTPException(404)
    audit(db, user, "transcript_viewed", "Call", call_id, request=request)  # sensitive-access trail
    return {"call_id": call_id, "provider": t.provider, "is_mock": t.is_mock, "language": t.language, "segments": t.segments}


@router.delete("/calls/{call_id}")
def delete_call(call_id: int, request: Request, user=Depends(require("compliance.review")), db: Session = Depends(get_db)):
    """Right-to-erasure / retention deletion: removes audio + transcript, keeps alert metadata for the audit trail."""
    c = db.get(m.Call, call_id)
    if not c or c.deleted_at:
        raise HTTPException(404)
    if c.audio_path and os.path.exists(c.audio_path):
        os.remove(c.audio_path)
    db.query(m.CallTranscript).filter_by(call_id=call_id).delete()
    c.audio_path, c.deleted_at = None, datetime.utcnow()
    db.commit()
    audit(db, user, "call_data_deleted", "Call", call_id, request=request)
    return {"deleted": True}


# ------------------------------------------------------------------ alerts + human review
@router.get("/alerts")
def alerts(review_status: str | None = None, severity: str | None = None, limit: int = 200,
           user=Depends(require("calls.view")), db: Session = Depends(get_db)):
    q = db.query(m.ComplianceAlert).join(m.Call, m.Call.id == m.ComplianceAlert.call_id)
    if user.role.name == "Relationship Manager":
        q = q.filter(m.Call.advisor_id == user.advisor_id)
    if review_status:
        q = q.filter(m.ComplianceAlert.review_status == review_status)
    if severity:
        q = q.filter(m.ComplianceAlert.severity == severity)
    return [{"id": a.id, "call_id": a.call_id, "detected_at": a.detected_at.isoformat(), "call_timestamp_sec": a.call_timestamp_sec,
             "excerpt": mask_text(a.excerpt) if user.role.name not in ("Super Admin", "Compliance Officer") else a.excerpt,
             "risk_category": a.risk_category, "severity": a.severity, "explanation": a.explanation,
             "detection_source": a.detection_source, "confidence": a.confidence, "validation_status": a.validation_status,
             "review_status": a.review_status, "reviewer_notes": a.reviewer_notes}
            for a in q.order_by(m.ComplianceAlert.id.desc()).limit(min(limit, 1000))]


class ReviewIn(BaseModel):
    decision: str  # confirmed | false_positive | escalated
    notes: str = ""


@router.post("/alerts/{aid}/review")
def review(aid: int, body: ReviewIn, request: Request, user=Depends(require("compliance.review")), db: Session = Depends(get_db)):
    if body.decision not in ("confirmed", "false_positive", "escalated"):
        raise HTTPException(422, "decision must be confirmed | false_positive | escalated")
    a = db.get(m.ComplianceAlert, aid)
    if not a:
        raise HTTPException(404)
    a.review_status, a.reviewed_by, a.reviewed_at, a.reviewer_notes = body.decision, user.id, datetime.utcnow(), body.notes
    if body.decision == "confirmed":
        a.validation_status = "human_confirmed"
    elif body.decision == "false_positive":
        a.validation_status = "human_rejected_false_positive"
    db.commit()
    audit(db, user, "alert_reviewed", "ComplianceAlert", aid, {"decision": body.decision}, request)
    publish(db, "compliance.alert_reviewed", None, {"alert_id": aid, "decision": body.decision})
    return {"ok": True}


# ------------------------------------------------------------------ rules (approved by compliance)
@router.get("/compliance/rules")
def rules(user=Depends(require("calls.view")), db: Session = Depends(get_db)):
    return [{"id": r.id, "code": r.code, "category": r.category, "severity": r.severity, "description": r.description,
             "patterns": r.patterns, "is_approved": r.is_approved, "is_active": r.is_active} for r in db.query(m.ComplianceRule)]


class RuleIn(BaseModel):
    code: str
    category: str
    description: str
    patterns: list[str]
    severity: str


@router.post("/compliance/rules")
def add_rule(body: RuleIn, request: Request, user=Depends(require("compliance.rules")), db: Session = Depends(get_db)):
    import re
    for p in body.patterns:
        try:
            re.compile(p)
        except re.error:
            raise HTTPException(422, f"Invalid regex: {p}")
    r = m.ComplianceRule(**body.model_dump(), is_approved=False)  # must be approved before it fires
    db.add(r)
    db.commit()
    audit(db, user, "rule_created", "ComplianceRule", r.id, request=request)
    return {"id": r.id, "is_approved": False}


@router.post("/compliance/rules/{rid}/approve")
def approve_rule(rid: int, request: Request, user=Depends(require("compliance.rules")), db: Session = Depends(get_db)):
    r = db.get(m.ComplianceRule, rid)
    if not r:
        raise HTTPException(404)
    r.is_approved, r.approved_by, r.approved_at = True, user.id, datetime.utcnow()
    db.commit()
    audit(db, user, "rule_approved", "ComplianceRule", rid, request=request)
    return {"ok": True}


@router.get("/compliance/stats")
def compliance_stats(user=Depends(require("calls.view")), db: Session = Depends(get_db)):
    from sqlalchemy import func
    cat = db.query(m.ComplianceAlert.risk_category, func.count()).group_by(m.ComplianceAlert.risk_category).all()
    rv = db.query(m.ComplianceAlert.review_status, func.count()).group_by(m.ComplianceAlert.review_status).all()
    return {"by_category": dict(cat), "by_review_status": dict(rv)}
