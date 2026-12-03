# Business ROI — measurement framework (no fabricated results)

This build contains **no real business results**. All data is synthetic, so any uplift/ROI in the UI is **simulated**. This document defines how real value will be measured.

## Value levers and how each is measured
| Lever | Metric | Method | Data needed |
|---|---|---|---|
| Reactivation | Incremental brokerage | Randomised holdout: `treated_total − control_mean × n_treated` over a fixed post-contact window | Campaign targets (with control flag), transactions |
| Campaign efficiency | Cost per incremental reactivation, ROI | `(incremental − cost) / cost`; cost = fixed + per-contact | Channel costs from Finance |
| Targeting quality | Top-decile lift | Precision in top decile ÷ base rate on temporal holdout | Model scores + outcomes |
| Compliance coverage | % calls screened vs sampled today; reviewer hours per confirmed finding | Before/after pilot | Current QA sampling rate, review time logs |
| Advisor productivity | Prep time per call; follow-up latency | Time-and-motion pilot, usage logs | Pilot cohort vs control advisors |

## Cost side
Platform run cost (infra), AI usage (`AIUsageLogs`, estimated), STT cost, reviewer time, implementation.

## How to read the demo
The seeded historical campaign shows the *mechanics* (treated vs control, uplift, ROI) on invented data — treat it as a worked example, never as a forecast. Small control groups produce wide uncertainty; the API adds a caveat when control < 100.

## Pilot design recommended
8–12 weeks, one branch, ≥20% randomised holdout, pre-registered window and success threshold, finance-validated costs, weekly compliance label sampling.
