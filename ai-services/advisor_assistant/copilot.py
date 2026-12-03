"""Module C: Advisor copilot. Uses authorised customer data + approved knowledge only.

Hard guardrails (enforced in code, not just in the prompt):
  * no specific-security advice / return guarantees / execution of trades - such questions are refused;
  * all external-communication output is a DRAFT; sending requires advisor approval;
  * outreach drafts are blocked when consent is missing or the customer is do-not-contact;
  * the LLM only receives pseudonymised aggregates (client code, no name/phone/email).
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from advisor_assistant.rag import search

ADVICE_REQUEST = re.compile(
    r"(which (stock|share|fund)s? (should|to) (i|we|he|she|they)? ?(buy|sell)|should (i|they|he|she) (buy|sell)|"
    r"best stock|guarantee|will .* (go up|double)|tip\b|place (the )?(order|trade)|execute)", re.I)

REFUSAL = ("I can't provide security-specific investment advice, return guarantees or place trades. "
           "Please follow the firm's suitability and advisory process. I can help with approved product, "
           "process and policy information instead.")

FACTOR_WORDS = {
    "recency_days": "time since last trade", "frequency_12m": "trading frequency in the last year",
    "frequency_3m": "recent trading frequency", "monetary_12m": "brokerage over the last year",
    "peak_monetary_12m": "historical peak value", "tenure_days": "length of relationship",
    "avg_turnover": "typical ticket size", "activity_90d": "recent app/research engagement (90d)",
    "activity_30d": "very recent engagement (30d)", "balance": "account balance", "n_segments": "number of product segments",
    "risk_code": "risk profile", "age_code": "age band", "dormant_depth": "depth of dormancy",
}


def customer_360(db, m, customer_id: int) -> dict:
    c = db.get(m.Customer, customer_id)
    today = date.today()
    t12 = db.query(m.Transaction).filter(m.Transaction.customer_id == customer_id,
                                         m.Transaction.traded_on > today - timedelta(days=365)).all()
    last_trade = db.query(m.Transaction.traded_on).filter_by(customer_id=customer_id).order_by(
        m.Transaction.traded_on.desc()).first()
    a90 = db.query(m.CustomerActivity).filter(m.CustomerActivity.customer_id == customer_id,
                                              m.CustomerActivity.activity_on > today - timedelta(days=90)).count()
    seg = db.query(m.CustomerSegment).filter_by(customer_id=customer_id, is_current=True).first()
    pred = db.query(m.CustomerPrediction).filter_by(customer_id=customer_id, is_current=True).first()
    interactions = db.query(m.CustomerInteraction).filter_by(customer_id=customer_id).order_by(
        m.CustomerInteraction.occurred_at.desc()).limit(8).all()
    calls = db.query(m.Call).filter_by(customer_id=customer_id).order_by(m.Call.started_at.desc()).limit(5).all()
    rm = db.query(m.RelationshipManager).filter_by(customer_id=customer_id, is_current=True).first()
    return {
        "customer_id": c.id, "client_code": c.client_code, "status": c.status,
        "trading_12m": {"trades": len(t12), "brokerage": round(sum(float(t.brokerage) for t in t12), 2),
                        "turnover": round(sum(float(t.turnover) for t in t12), 2)},
        "last_trade": last_trade[0].isoformat() if last_trade else None,
        "days_since_last_trade": (today - last_trade[0]).days if last_trade else None,
        "engagement_90d": a90,
        "segment": {"rfm": seg.rfm_segment, "dormancy": seg.dormancy_status, "r": seg.r_score, "f": seg.f_score,
                    "m": seg.m_score} if seg else None,
        "prediction": {"reactivation_prob": round(pred.reactivation_prob, 3), "priority": pred.priority_score,
                       "clv_estimate": round(pred.clv_estimate, 0), "kind": "predicted",
                       "factors": pred.top_factors} if pred else None,
        "dormancy_explanation": explain_dormancy(c, seg, pred, last_trade[0] if last_trade else None, a90),
        "advisor_id": rm.advisor_id if rm else None,
        "consent": {"marketing": c.consent_marketing, "recording": c.consent_call_recording,
                    "do_not_contact": c.do_not_contact, "preferred_channel": c.pref_channel},
        "interactions": [{"at": i.occurred_at.isoformat(), "channel": i.channel, "summary": i.summary} for i in interactions],
        "calls": [{"id": x.id, "at": x.started_at.isoformat(), "status": x.status} for x in calls],
    }


def explain_dormancy(c, seg, pred, last_trade, a90) -> str:
    """Deterministic, data-grounded explanation (no LLM needed; nothing invented)."""
    if not seg:
        return "Segmentation has not been run yet."
    parts = []
    if last_trade:
        parts.append(f"Last traded {(date.today() - last_trade).days} days ago (status: {seg.dormancy_status}).")
    else:
        parts.append("No trades on record.")
    parts.append(f"RFM segment '{seg.rfm_segment}' (R{seg.r_score}/F{seg.f_score}/M{seg.m_score}).")
    parts.append(f"{a90} app/research interactions in the last 90 days"
                 + (" - still engaging without trading, a warmer signal." if a90 >= 6 and seg.dormancy_status != "active" else "."))
    if pred and pred.top_factors:
        drivers = ", ".join(f"{FACTOR_WORDS.get(k, k)} ({'raises' if v > 0 else 'lowers'} likelihood)"
                            for k, v in pred.top_factors.items())
        parts.append(f"Model drivers: {drivers}.")
    return " ".join(parts)


def approved_docs(db, m) -> list[dict]:
    return [{"id": d.id, "title": d.title, "body": d.body}
            for d in db.query(m.KnowledgeDocument).filter_by(is_approved=True).all()]


def answer_query(llm, db, m, question: str, user_id: int | None = None) -> dict:
    if ADVICE_REQUEST.search(question):
        return {"answer": REFUSAL, "sources": [], "refused": True, "is_mock": llm.is_mock}
    hits = search(approved_docs(db, m), question)
    if not hits:
        return {"answer": "No approved knowledge-base content answers this. Please check with Compliance or the product team.",
                "sources": [], "refused": False, "is_mock": llm.is_mock}
    ctx = "\n\n".join(f"[{h['title']}]\n{h['text']}" for h in hits)
    system = ("You assist relationship managers at a broking firm. Answer ONLY from the provided approved context; "
              "if it does not contain the answer, say so. No investment advice, no return promises. Cite document titles.")
    res = llm.complete(module="advisor_assistant", system=system, prompt=f"Context:\n{ctx}\n\nQuestion: {question}",
                       mock=lambda: f"[MOCK ANSWER - from approved KB] {hits[0]['text'][:400]}", user_id=user_id)
    return {"answer": res.text, "sources": [{"doc_id": h["doc_id"], "title": h["title"], "score": h["score"]} for h in hits],
            "refused": False, "is_mock": res.is_mock, "output_blocked": res.blocked}


def engagement_suggestions(llm, db, m, customer_id: int, user_id: int | None = None) -> dict:
    prof = customer_360(db, m, customer_id)
    q = f"re-engage dormant {prof['segment']['rfm'] if prof['segment'] else ''} customer engagement ideas"
    hits = search(approved_docs(db, m), q, k=2)
    ctx = "\n".join(h["text"] for h in hits)
    facts = (f"Client {prof['client_code']}: status {prof['status']}, {prof['days_since_last_trade']} days since last trade, "
             f"12m brokerage {prof['trading_12m']['brokerage']}, engagement90d {prof['engagement_90d']}, "
             f"segment {prof['segment']}, reactivation prob {prof['prediction']['reactivation_prob'] if prof['prediction'] else 'n/a'}.")

    def mock() -> str:
        warm = prof["engagement_90d"] >= 6
        ideas = ["Open with a service check-in (no sales pitch); ask what changed for them.",
                 "Share the approved research digest relevant to their past instruments." if warm else
                 "Offer a short platform walkthrough or learning content."]
        if prof["consent"]["preferred_channel"]:
            ideas.append(f"Use their preferred channel: {prof['consent']['preferred_channel']}.")
        return "[MOCK] " + " | ".join(ideas)

    res = llm.complete(module="advisor_assistant",
                       system="Suggest 3 compliant engagement ideas for an advisor. No product recommendations by name, no return claims.",
                       prompt=f"{facts}\nApproved guidance:\n{ctx}", mock=mock, user_id=user_id)
    return {"suggestions": res.text, "sources": [{"doc_id": h["doc_id"], "title": h["title"]} for h in hits],
            "is_mock": res.is_mock, "context_used": facts}


def follow_up_draft(llm, db, m, customer_id: int, call_id: int | None, user_id: int | None = None) -> dict:
    c = db.get(m.Customer, customer_id)
    if c.do_not_contact or not c.consent_marketing:
        return {"blocked": True, "reason": "Customer has no marketing consent or is marked do-not-contact. No draft generated."}
    summary = ""
    if call_id:
        a = db.query(m.CallAnalysis).filter_by(call_id=call_id).first()
        summary = a.summary if a else ""
    prompt = (f"Draft a short, courteous follow-up message to client {c.client_code} via {c.pref_channel}. "
              f"Call summary: {summary or 'no call summary available'}. Do not mention returns or specific securities.")
    res = llm.complete(module="advisor_assistant", system="You draft compliant client follow-ups for advisors to review.",
                       prompt=prompt, mock=lambda: ("[MOCK DRAFT] Hello, thank you for speaking with us today. As discussed, I will "
                                                    "share the research digest and check in next week. Investments are subject to market "
                                                    "risks. Please let me know if you have questions."), user_id=user_id)
    return {"blocked": False, "draft": res.text, "channel": c.pref_channel, "is_mock": res.is_mock,
            "status": "draft - advisor approval required before sending", "output_blocked": res.blocked}
