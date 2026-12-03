"""Cross-module services and event handlers. The three AI modules only talk to each other here,
through persisted domain events - never by importing each other.

Workflow (matches the spec):
  dormant identified -> prediction -> advisor 360 -> advisor call -> call.analysed -> compliance alerts
  -> follow-up draft (advisor approval needed) -> reactivation tracked -> dashboard
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta

import pandas as pd
from sqlalchemy.orm import Session

from . import models as m
from .config import get_settings
from .core import COMPLIANCE, notify, publish, subscribe
from .security import mask_text

from call_monitoring import pipeline as cm  # noqa: E402  (ai-services on sys.path via config)
from common.llm import LLMClient  # noqa: E402
from advisor_assistant import copilot  # noqa: E402

S = get_settings()


def make_llm(db: Session, user_id: int | None = None) -> LLMClient:
    def sink(row: dict):
        db.add(m.AIUsageLog(**row))
        db.commit()
    return LLMClient(S.llm_provider, S.gemini_api_key, S.openai_api_key, usage_sink=sink, mask=mask_text)


def ensure_model_version(db: Session, name: str, module: str, algorithm: str, notes: str, is_mock: bool) -> m.AIModelVersion:
    ver = "mock-1" if is_mock else "live-1"
    mv = db.query(m.AIModelVersion).filter_by(name=name, version=ver).first()
    if not mv:
        mv = m.AIModelVersion(name=name, version=ver, module=module, algorithm=algorithm, notes=notes,
                              metrics={"evaluation": "No labelled evaluation set yet - see docs/AI_MODEL_DOCUMENTATION.md"})
        db.add(mv)
        db.commit()
    return mv


# --------------------------------------------------------------------------------- Module B
def active_rules(db: Session) -> list[dict]:
    rows = db.query(m.ComplianceRule).filter_by(is_approved=True, is_active=True).all()
    return [dict(id=r.id, code=r.code, category=r.category, severity=r.severity, description=r.description,
                 patterns=r.patterns) for r in rows]


def process_call(db: Session, call: m.Call, audio: bytes, filename: str, user: m.User | None,
                 scenario: str | None = None) -> dict:
    cust = db.get(m.Customer, call.customer_id)
    if not (call.consent_verified and cust.consent_call_recording):
        call.status = "failed"
        db.commit()
        raise PermissionError("Recording consent not verified for this customer; call will not be processed.")

    segs, provider, is_mock, lang = cm.transcribe(audio, filename, S.stt_provider, S.openai_api_key, scenario)
    db.add(m.CallTranscript(call_id=call.id, provider=provider, is_mock=is_mock, language=lang,
                            segments=[dict(idx=s.idx, speaker=s.speaker, start=s.start, text=s.text) for s in segs]))
    call.duration_sec = int(segs[-1].start + 6) if segs else 0
    call.status = "transcribed"
    call.retention_until = date.today() + timedelta(days=S.recording_retention_days)
    db.commit()

    llm = make_llm(db)
    try:
        data, res, llm_flags = cm.analyse_with_llm(llm, segs, user.id if user else None)
    except Exception as exc:  # provider outage/misconfig must not lose the rule-engine results
        data, llm_flags = {"summary": f"[LLM UNAVAILABLE - rule engine results only] {type(exc).__name__}", "sentiment": "neutral"}, []
        res = type("R", (), {"provider": "none", "model": "unavailable", "is_mock": True})()
    hits = cm.run_rules(segs, active_rules(db))
    alerts = cm.merge_alerts(hits, llm_flags)
    quality, quality_detail = cm.quality_score(segs)
    risk = cm.overall_risk(alerts)

    mv = ensure_model_version(db, "call-analysis-llm", "call_monitoring",
                              f"{res.provider}:{res.model}", "Structured LLM analysis + approved rule engine", res.is_mock)
    db.add(m.CallAnalysis(call_id=call.id, model_version_id=mv.id, summary=str(data.get("summary", "")),
                          sentiment=str(data.get("sentiment", "neutral")), quality_score=quality, overall_risk=risk,
                          is_mock=res.is_mock, detail={"quality_checks": quality_detail, "stt_provider": provider}))
    for a in alerts:
        db.add(m.ComplianceAlert(
            call_id=call.id, rule_id=a["rule_id"], call_timestamp_sec=a["ts"], excerpt=a["excerpt"],
            risk_category=a["category"], severity=a["severity"], explanation=a["explanation"],
            detection_source=a["source"], confidence=a["confidence"], validation_status=a["validation"]))
    call.status = "analysed"
    db.commit()
    publish(db, "call.analysed", call.customer_id, {"call_id": call.id, "alerts": len(alerts), "risk": risk})
    for a in db.query(m.ComplianceAlert).filter_by(call_id=call.id).all():
        publish(db, "compliance.alert_raised", call.customer_id,
                {"alert_id": a.id, "call_id": call.id, "severity": a.severity, "category": a.risk_category})
    return {"call_id": call.id, "alerts": len(alerts), "risk": risk, "quality": quality, "is_mock": is_mock or res.is_mock}


# --------------------------------------------------------------------------------- Module A
def detect_reactivations(db: Session) -> int:
    """Step 8: track post-contact activity. A treated target who traded after contact is 'reactivated'."""
    n = 0
    targets = db.query(m.CampaignTarget).filter(m.CampaignTarget.is_control == False,  # noqa: E712 (`IS 0` is invalid T-SQL)
                                                m.CampaignTarget.contacted_on.isnot(None),
                                                m.CampaignTarget.status != "reactivated").all()
    for t in targets:
        tx = db.query(m.Transaction).filter(m.Transaction.customer_id == t.customer_id,
                                            m.Transaction.traded_on > t.contacted_on).all()
        if tx:
            t.status = "reactivated"
            db.add(m.CampaignResponse(target_id=t.id, responded_on=min(x.traded_on for x in tx),
                                      response_type="reactivated",
                                      post_brokerage=sum(float(x.brokerage) for x in tx)))
            db.commit()
            publish(db, "customer.reactivated", t.customer_id, {"campaign_id": t.campaign_id})
            n += 1
    return n


# --------------------------------------------------------------------------------- event handlers
@subscribe("call.analysed")
def _on_call_analysed(db: Session, ev: m.DomainEvent):
    """Module B -> Module C: log the interaction and prepare a follow-up DRAFT for the advisor."""
    call = db.get(m.Call, ev.payload["call_id"])
    a = db.query(m.CallAnalysis).filter_by(call_id=call.id).first()
    db.add(m.CustomerInteraction(customer_id=call.customer_id, advisor_id=call.advisor_id, call_id=call.id,
                                 occurred_at=call.started_at, channel="call", summary=a.summary if a else "Call analysed"))
    db.commit()
    if ev.payload.get("risk") in ("high", "critical"):
        return  # do not auto-generate outreach drafts while a high-severity compliance flag is pending review
    out = copilot.follow_up_draft(make_llm(db), db, m, call.customer_id, call.id)
    if not out.get("blocked"):
        db.add(m.AdvisorRecommendation(customer_id=call.customer_id, advisor_id=call.advisor_id, kind="follow_up_draft",
                                       content=out["draft"], is_mock=out["is_mock"], approval_status="draft",
                                       sources=[f"call:{call.id}"]))
        db.commit()


@subscribe("compliance.alert_raised")
def _on_alert(db: Session, ev: m.DomainEvent):
    if ev.payload.get("severity") in ("high", "critical"):
        notify(db, f"{ev.payload['severity'].title()} potential risk: {ev.payload['category']}",
               f"Call #{ev.payload['call_id']} needs human review (model/rule flag - not a confirmed violation).",
               role=COMPLIANCE, link=f"/compliance-alerts?alert={ev.payload['alert_id']}")


@subscribe("customer.reactivated")
def _on_reactivated(db: Session, ev: m.DomainEvent):
    rm = db.query(m.RelationshipManager).filter_by(customer_id=ev.customer_id, is_current=True).first()
    if rm:
        u = db.query(m.User).filter_by(advisor_id=rm.advisor_id).first()
        if u:
            notify(db, "A customer you contacted has traded again",
                   f"Customer #{ev.customer_id} reactivated after campaign {ev.payload.get('campaign_id')}.",
                   user_id=u.id, link=f"/customers/{ev.customer_id}")
