# Product Requirements Document (baseline)

**Personas.** Relationship Manager (daily outreach), Sales Manager (campaigns, team), Compliance Officer (alert review, rules, KB approval), Business Head / Management (outcomes), Data Analyst (models, BI), Super Admin (users, config).

**Journeys.**
1. *Win-back:* Analyst re-runs model → Manager creates campaign from top-priority consented dormant customers (holdout reserved) → RM opens Customer 360, reads the dormancy explanation, asks for engagement ideas → calls the customer.
2. *Call review:* Call uploaded with consent flag → analysed → alerts queue → Compliance confirms / marks false positive / escalates → dashboard rates update.
3. *Follow-up:* After a call (no high-severity flag pending) a draft appears for the RM → edit/approve (delivery integration pending).
4. *Measurement:* Customers who trade after contact are marked reactivated; campaign page shows treated-vs-control uplift, incremental brokerage and ROI (labelled simulated on demo data).

**Screens (18):** Login, Executive Dashboard, Customer Intelligence, Dormant Customers, Customer 360, AI Predictions, Campaigns, Call Monitoring, Call Transcript, Compliance Alerts, Advisor Assistant, Knowledge Base, Advisor Performance, Business Analytics, AI Model Monitoring, User Management, Audit Logs, System Settings.

**Principles.** Show uncertainty; never present AI flags as findings; never auto-send; mask by default; label every number's origin.
