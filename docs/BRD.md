# Business Requirements Document (baseline)

**Problem.** Broking firms carry large dormant client bases, review a tiny fraction of recorded calls, and give advisors fragmented customer context.
**Objectives.** (1) Reactivate dormant customers efficiently and measure true incremental revenue; (2) screen 100% of recorded calls for *potential* conduct risks and route them to humans; (3) raise advisor productivity with grounded, compliant assistance; (4) give leadership one trustworthy view.

| ID | Business requirement | Success measure (to be baselined with the firm's own data) |
|---|---|---|
| BR-1 | Identify dormant / at-risk customers with configurable rules | Dormant count by rule; rule change reflected on re-run |
| BR-2 | Prioritise outreach by reactivation likelihood and value | Top-decile lift vs random on a temporal holdout |
| BR-3 | Run campaigns with a holdout and report incremental revenue and ROI | Uplift (pp), incremental brokerage, ROI vs cost |
| BR-4 | Screen calls and raise reviewable alerts; support false-positive handling | Review completion %, false-positive rate (human-labelled) |
| BR-5 | Advisor 360° context, dormancy explanation, drafts requiring approval | Advisor time-to-prepare (to be measured in pilot) |
| BR-6 | Consent, privacy, audit and retention controls | Zero outreach to non-consented / DNC customers (tested) |
| BR-7 | Executive reporting that separates actual / predicted / simulated | Dashboard badges; Power BI model |

**Assumptions / decisions needing the business:** dormancy threshold (default 90 days), retention period for recordings (placeholder 365 days — set per policy/law), who approves compliance rules, CLV definition (current: historical-peak proxy), channel costs.
**Out of scope (this build):** order execution, real messaging delivery, live broker integrations, regulatory filing.
**No benefit figures are claimed.** See `BUSINESS_ROI_REPORT.md` for how value will be measured.
