"""Seed the database with SYNTHETIC data and run the pipelines once.

Usage:  python -m app.seed [--customers 1500] [--reset]
Demo passwords are randomly generated (or taken from DEMO_PASSWORD) and written to ../.demo_credentials.txt
(git-ignored). Nothing is hardcoded.
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
from datetime import date, datetime, timedelta

import pandas as pd

from . import models as m
from .config import ROOT, get_settings
from .core import ALL_ROLES, COMPLIANCE, RM, SUPER_ADMIN, publish
from .db import Base, SessionLocal, engine
from .security import hash_password

sys.path.insert(0, str(ROOT / "data-engineering"))
import synthetic  # noqa: E402
from customer_activation.engine import run_activation_pipeline  # noqa: E402
from call_monitoring.pipeline import DEFAULT_RULES  # noqa: E402
from call_monitoring.demo_scripts import SCRIPTS  # noqa: E402

from . import services  # noqa: E402

KB = [
    ("Dormant Customer Outreach Policy", "policy",
     "Outreach to dormant customers must respect consent and communication preferences. Never contact customers marked "
     "do-not-contact. Use the customer's preferred channel where possible.\n\nOpening a win-back conversation: start with a service "
     "check-in, ask whether anything changed in their circumstances, and offer platform support or education before discussing products."),
    ("Risk Disclosure Standard", "compliance",
     "Every conversation about investments must include a clear risk disclosure: investments are subject to market risk, past "
     "performance is not indicative of future returns, and returns are never guaranteed.\n\nAdvisors must not use phrases such as "
     "guaranteed returns, risk-free, assured profit or sure-shot."),
    ("Re-engagement Playbook", "playbook",
     "Engagement ideas for dormant customers: share the approved weekly research digest, invite to an educational webinar, offer a "
     "platform walkthrough, and review account features such as SIP and alerts.\n\nFor customers who still log in but do not trade, "
     "mention relevant research digests; for fully inactive customers use low-cost email or WhatsApp education content."),
    ("Account Reactivation Process", "process",
     "A dormant trading account can be reactivated after the customer re-confirms KYC details. The advisor must verify identity, "
     "confirm contact details, and record the interaction. Funds can be added through UPI or net banking."),
    ("Call Recording and Consent Policy", "policy",
     "Calls with customers are recorded for quality and compliance. Recording requires prior customer consent. Recordings and "
     "transcripts are confidential, accessible only to authorised compliance staff, and retained per the retention schedule."),
    ("Product FAQ: SIP and Mutual Funds", "product",
     "A Systematic Investment Plan (SIP) allows investing a fixed amount at regular intervals. Mutual fund investments are subject to "
     "market risks. Advisors should read the scheme-related documents and explain the risk-o-meter before onboarding a customer."),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--customers", type=int, default=1500)
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--live-ai", action="store_true", help="Allow real LLM/STT providers during seeding (default: mock)")
    args = ap.parse_args()
    if not args.live_ai:  # deterministic, offline, no keys used, no data leaves the machine
        s = get_settings()
        s.llm_provider, s.stt_provider = "mock", "mock"
    if args.reset:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    db = SessionLocal()
    if db.query(m.User).count():
        print("Database already seeded (use --reset).")
        return
    print("Generating synthetic data ...")
    d = synthetic.generate(args.customers)

    roles = {n: m.Role(name=n, description=f"{n} role") for n in ALL_ROLES}
    db.add_all(roles.values())
    db.flush()

    # advisors
    for r in d["advisors"].itertuples():
        db.add(m.Advisor(id=int(r.id), code=r.code, full_name=r.full_name, branch=r.branch,
                         manager_id=None if pd.isna(r.manager_id) else int(r.manager_id)))
    db.flush()

    # users (one per role; RMs mapped to advisors) - passwords never hardcoded
    pw = os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(12)
    demo = [("admin@brokeriq.demo", "Asha Admin", SUPER_ADMIN, None), ("head@brokeriq.demo", "Bhavna Head", "Business Head", None),
            ("manager@brokeriq.demo", "Manoj Manager", "Sales Manager", 1), ("rm@brokeriq.demo", "Rohan RM", RM, 4),
            ("compliance@brokeriq.demo", "Chitra Compliance", COMPLIANCE, None), ("analyst@brokeriq.demo", "Anil Analyst", "Data Analyst", None),
            ("viewer@brokeriq.demo", "Vijay Viewer", "Management Viewer", None)]
    for email, name, role, adv in demo:
        db.add(m.User(email=email, full_name=name, password_hash=hash_password(pw), role_id=roles[role].id, advisor_id=adv))
    db.commit()
    cred = __import__("pathlib").Path(os.environ.get("DEMO_CRED_FILE") or ROOT / ".demo_credentials.txt")
    cred.write_text("BrokerIQ demo logins (synthetic environment)\npassword for all: " + pw + "\n"
                    + "\n".join(f"{e}  ({r})" for e, _, r, _ in demo) + "\n")
    comp_user = db.query(m.User).filter_by(email="compliance@brokeriq.demo").one()

    # customers
    c = d["customers"]
    db.bulk_insert_mappings(m.Customer, [dict(
        id=int(r.customer_id), client_code=r.client_code, full_name=r.full_name, email=r.email, phone=r.phone, city=r.city,
        age_band=r.age_band, onboarded_on=r.onboarded_on.date(), risk_profile=r.risk_profile,
        consent_marketing=bool(r.consent_marketing), consent_call_recording=bool(r.consent_call_recording),
        pref_channel=r.pref_channel, do_not_contact=bool(r.do_not_contact), status="active") for r in c.itertuples()])
    # RM assignment: round-robin over advisors 4..12 (non-manager advisors)
    rms = [dict(advisor_id=4 + (int(i) % 9), customer_id=int(i), assigned_on=date.today() - timedelta(days=400), is_current=True)
           for i in c.customer_id]
    db.bulk_insert_mappings(m.RelationshipManager, rms)
    db.bulk_insert_mappings(m.CustomerAccount, d["accounts"].to_dict("records"))
    t = d["txns"].copy()
    t["traded_on"] = t.traded_on.dt.date
    db.bulk_insert_mappings(m.Transaction, t.to_dict("records"))
    a = d["acts"].copy()
    a["activity_on"] = a.activity_on.dt.date
    db.bulk_insert_mappings(m.CustomerActivity, a.to_dict("records"))
    db.commit()

    # knowledge base (approved by compliance) & rules (approved) & config
    for title, cat, body in KB:
        db.add(m.KnowledgeDocument(title=title, category=cat, body=body, is_approved=True, approved_by=comp_user.id))
    for r in DEFAULT_RULES:
        db.add(m.ComplianceRule(**r, is_approved=True, approved_by=comp_user.id, approved_at=datetime.utcnow()))
    for k, v, desc in [("dormancy_days", "90", "Days without a trade before a customer is dormant"),
                       ("reactivation_horizon_days", "60", "Prediction horizon"),
                       ("data_mode", "synthetic_demo", "synthetic_demo => campaign financials are labelled SIMULATED"),
                       ("recording_retention_days", "365", "Retention for call recordings (company policy placeholder)")]:
        db.add(m.SystemConfig(key=k, value=v, description=desc))
    db.commit()

    # historical campaign from the generator
    cd = d["campaign_date"]
    camp = m.Campaign(name="Win-back: Dormant 90d+ (historical, simulated)", objective="Reactivate dormant customers via RM call",
                      channel="call", offer="Service check-in + research digest", status="completed",
                      start_date=cd, end_date=cd + timedelta(days=10), cost_per_contact=45.0, fixed_cost=5000.0)
    db.add(camp)
    db.flush()
    db.bulk_insert_mappings(m.CampaignTarget, [dict(
        campaign_id=camp.id, customer_id=int(r.customer_id), advisor_id=4 + (int(r.customer_id) % 9), is_control=bool(r.is_control),
        contacted_on=r.contacted_on, status="holdout" if r.is_control else "contacted")
        for r in d["campaign_targets"].itertuples()])
    db.commit()

    print("Running activation pipeline (segmentation + model training + scoring) ...")
    res = run_activation_pipeline(db, m, d["end"])
    print({k: v for k, v in res.items() if k != "metrics"}, "AUC:", res["metrics"]["roc_auc"])
    print("Tracking reactivations ...", services.detect_reactivations(db))

    # demo calls through the real Module B pipeline (mock STT unless OPENAI_API_KEY is set)
    adv_cust = db.query(m.RelationshipManager).filter_by(advisor_id=4).limit(len(SCRIPTS)).all()
    for (name, rm) in zip(SCRIPTS, adv_cust):
        call = m.Call(customer_id=rm.customer_id, advisor_id=4, started_at=datetime.utcnow() - timedelta(hours=len(name)),
                      consent_verified=True)
        cust = db.get(m.Customer, rm.customer_id)
        cust.consent_call_recording = True
        db.add(call)
        db.commit()
        services.process_call(db, call, name.encode(), f"{name}.wav", comp_user, scenario=name)
    db.add(m.CustomerInteraction(customer_id=1, advisor_id=4, channel="email", summary="Shared monthly research digest (synthetic seed)."))
    db.commit()
    print(f"Done. Demo credentials written to {cred}")


if __name__ == "__main__":
    main()
