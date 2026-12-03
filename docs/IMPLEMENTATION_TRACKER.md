# Implementation Tracker

_Last updated: 2026-12-03. Status key: ✅ done & tested · 🟡 built, partially verified · ⬜ pending._
Test evidence: `pytest tests` → **31 passed** (backend, ML, rules, RBAC, governance, cross-module events). Frontend: `npm run build` passes (TypeScript clean, 21 routes). Manually exercised in browser: login, executive dashboard, Customer 360 (masked PII), compliance alerts.

## Phase status
| Phase | Scope | Status | Evidence / notes |
|---|---|---|---|
| 1 | BRD, SRS, PRD, architecture | 🟡 | Written (concise baselines); need stakeholder validation against a real broker's policies |
| 2 | DB design, auth, synthetic data | ✅ | 27 tables, FKs/indexes/constraints; SQL Server DDL generated from models (`database/migrations/001`); JWT auth, lockout, RBAC (7 roles); synthetic generator |
| 3 | Dormant Customer Activation AI | ✅ | Configurable dormancy, RFM, time-aware XGBoost + logistic baseline, SHAP-style contributions, CLV proxy, campaigns with holdout, incremental ROI. Tests prove no look-ahead |
| 4 | AI Advisor Assistant | 🟡 | Customer 360, dormancy explanation, RAG over approved KB (TF-IDF), guardrails, draft + approval. **Meeting summaries and send integration pending** |
| 5 | AI Call Monitoring | 🟡 | Upload, STT (mock / Whisper), rules + LLM analysis, alerts, human review, retention delete. **Real audio only via Whisper key; diarisation not implemented for Whisper; not tested with real recordings/live LLM** |
| 6 | Cross-module workflows | ✅ | Persisted event bus; call→interaction→draft; alert→notification; reactivation tracking. Tested |
| 7 | Power BI | 🟡 | Star-schema views + DAX + model doc authored. **Not run on SQL Server / Power BI Desktop; no .pbix** (PBI-1..3) |
| 8 | Security, audit, governance | 🟡 | RBAC, row scoping for RMs, PII masking, audit trail, prompt/output validation, usage+cost log. **Encryption at rest, drift monitoring, secrets manager pending** |
| 9 | E2E testing & deployment | 🟡 | Backend suite green; Dockerfiles + compose written, **Docker not available here → untested**; no browser E2E suite |
| 10 | Interview material | ✅ | `INTERVIEW_PRESENTATION.md` talk track + demo script |

## Pending work (ranked)
| ID | Item | Why it matters |
|---|---|---|
| SEC-1 | Field-level encryption for PII and recordings at rest (`FIELD_ENCRYPTION_KEY` is reserved, unused) | Spec requires encryption; currently relies on disk/DB-level controls |
| SEC-2 | Move JWT to httpOnly cookie via BFF; add refresh tokens; rate-limit login per IP | Token currently in `sessionStorage` (demo-grade) |
| AIG-1 | Labelled evaluation set for the call-compliance rules/LLM (precision/recall) | No accuracy claim can be made for Module B today — none is made |
| AIG-2 | Drift monitoring (PSI on features, score distribution) + scheduled retrain | Spec item; only model registry + metrics exist |
| INF-1 | Run schema + views on real SQL Server; add Alembic | DDL generated but never executed against MSSQL |
| INF-2 | Celery/Redis for async call processing | Upload processes synchronously (fine for demo, not for volume) |
| PBI-1..3 | Validate views, build .pbix, window-aware incremental-revenue measure | See `powerbi/README.md` |
| ADV-1 | Meeting summary endpoint; outbound messaging integration (post-approval) | Approval is recorded but nothing is delivered |
| ML-1 | Hyper-parameter search, calibration, uplift (causal) modelling | Current AUC is modest on synthetic data; see AI model doc |
| QA-1 | Playwright E2E suite; accessibility audit | Only manual browser checks done |

## Known limitations (stated plainly)
* All data is synthetic; any ROI/uplift shown is **simulated** and labelled as such.
* Mock STT reads scripted transcripts keyed by file hash/scenario — it does **not** understand audio.
* Model metrics are from synthetic data and will differ run to run.
* Rule engine is keyword/regex-based; it will miss paraphrases and produce false positives — hence mandatory human review.
