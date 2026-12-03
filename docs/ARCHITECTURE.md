# Architecture

```
 Next.js (React/TS/Tailwind/Recharts)  ──HTTPS/JSON──►  FastAPI (backend/app)
                                                         ├─ core: auth/RBAC, audit, notifications, event bus
                                                         ├─ routers: auth_platform · activation · calls · advisor · dashboard
                                                         └─ services: cross-module handlers
                                                               │ imports (no module imports another)
        ai-services/ ── customer_activation · call_monitoring · advisor_assistant · common(LLM client)
        ml-engine/   ── propensity.py (features, temporal training, scoring)
        data-engineering/ ── synthetic.py          database/ ── DDL + reporting views      powerbi/ ── DAX + model
                                                               │
                                              SQL Server (prod) / SQLite (dev) via SQLAlchemy
```

## Key design decisions
1. **One platform, one data model.** `Customers`, `Advisors`, `Calls`, `Campaigns` exist once; modules reference them by FK. No per-module customer copies.
2. **Event-driven integration.** Modules never call each other. They publish persisted `DomainEvents` (`call.analysed`, `compliance.alert_raised`, `customer.reactivated`, `campaign.created`); `services.py` subscribes. Handler failure is recorded (`handled=false`) and never breaks the publisher. In-process today; the table is an outbox ready for a queue.
3. **Governed AI.** One `LLMClient` for every model call: injection screening → PII masking → provider (Gemini/OpenAI/**mock**) → prohibited-claim output filter → usage/cost log. Every output carries `is_mock`. Live providers are opt-in (`LLM_PROVIDER`).
4. **Humans decide.** Alerts start `pending` with `validation_status=…unverified/pending_human_review`; only a Compliance Officer can confirm or mark false positive. Advisor drafts need approval. Unapproved rules and KB documents never fire / are never retrieved.
5. **Honest numbers.** Dashboard values are tagged `actual | predicted | simulated`; synthetic mode forces campaign financials to `simulated`.
6. **Encrypted at rest.** `crypto.py` encrypts PII/transcript/notes columns and recordings (Fernet, rotation via MultiFernet); the DB and backups only ever hold ciphertext.
7. **Least privilege.** Permission map in `core.py`; transcripts limited to Compliance/Super Admin; RMs scoped to their own book; contact data masked unless the role needs it; BI views exclude PII and transcript text.

## Module A data flow
transactions + activity → RFM + dormancy status → features (≤ snapshot date) → XGBoost → probability + contributions → CLV proxy → priority → campaign targets (consent-filtered, holdout) → post-contact transactions → incremental brokerage / ROI.

## Module B data flow
audio → consent gate → STT (Whisper-compatible or mock) → approved rules over advisor turns + LLM structured analysis → excerpt verification (hallucinated quotes flagged) → merge (`rule`, `llm`, `rule+llm`) → alerts → review queue → audit.

## Module C data flow
approved KB chunks (TF-IDF) + pseudonymised customer aggregates → guarded prompt → cited answer / draft → advisor approval.

## Deployment
Docker (backend, frontend, SQL Server) in `docker-compose.yml` — **untested here**. Async call analysis uses a database-backed job queue (`backend/app/jobs.py`, table `Jobs`): `CALL_PROCESSING=async` returns 202 at once and a worker (`JOB_WORKER=embedded` thread, or one or more `python scripts/worker.py` processes) analyses the call - one claim per job, retry with back-off, stale-lock recovery, idempotent handler. Swap for Celery/RQ if volume needs a broker; the handler contract is small.
