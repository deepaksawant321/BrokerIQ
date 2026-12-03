# Test Plan & Results

## Strategy
Automated: pytest (API integration via FastAPI TestClient on an isolated SQLite DB seeded with 500 synthetic customers; pure-function ML/rules unit tests). Manual: browser checks of the running app. Not yet: load, security (pen test), accessibility, real-audio, live-LLM. (The suite also runs on SQL Server via `scripts/validate_mssql.ps1`.)

## Latest actual results (2026-12-03)
| Suite | Result |
|---|---|
| `tests/test_platform.py` (auth, RBAC, RM scoping, PII masking, audit, user mgmt, dashboard trends) | 8 passed |
| `tests/test_activation.py` (dormancy, RFM, leakage, temporal training, dormant list, campaigns, results labels) | 9 passed |
| `tests/test_encryption.py` (raw-DB ciphertext for PII/transcripts/notes, encrypted recordings round-trip + deletion, context-swap, tamper, key rotation, prod key requirement, migrate/verify/rotate CLI, audit email masking, **staff identity**: encrypted at rest, case-insensitive login via blind index, duplicate refused, blind key required outside dev, reindex repairs a wrong index, migration 0002 converts existing plaintext staff with referencing rows) | 16 passed |
| `tests/test_calls_advisor.py` (injection block, output filter, rules, human review, transcripts access, consent, events, RAG guardrails, drafts, dashboard labels, AI usage, **meeting summaries**: verbatim extraction, rule scan, draft-until-approved, filed once, reject files nothing, access/validation/injection guards, no note text in the audit log, **outbound send**: approval required, consent/DNC/preference re-checked at send time, sent once, internal items not sendable, other-book 403, misconfigured SMTP fails closed; **evaluation harness**: precision/recall maths, bad label files rejected, small/self-labelled sets flagged unreliable, paraphrase probe documents the rules' recall gap) | 26 passed |
| `tests/test_drift.py` (PSI ~0 for same distribution and large for a shift, constant/empty inputs, realised AUC refuses small/one-class samples, retrain verdict rules, endpoint stores a report and never retrains, no reference blob in `/ai/models`, CLI exit code) | 6 passed |
| `tests/test_jobs.py` (async upload returns 202 and nothing is analysed until the worker runs, consent refused up front, job visibility follows call visibility, retry with back-off then permanent failure, permanent errors never retry, one claim per job + stale-lock recovery, retried call job is idempotent, `scripts/worker.py --once` drains the queue) | 8 passed |
| `tests/test_secret_source.py` (file/value/command sources, failures fail closed and never leak output, ambiguity refused, malformed Fernet key refused without echo, key rotation via a secret file, JWT secret sources and the production minimum) | 7 passed |
| `tests/test_cookie_auth.py` (httpOnly/SameSite/path attributes, CSRF on cookie writes but not on Bearer clients, bad header never rescued by a cookie, refresh rotation + replay revokes the family, expiry and logout revoke server-side, only hashes stored, per-IP throttle) | 7 passed |
| `tests/test_migrations.py` (upgrade head yields exactly the models' schema, single head, stamp path for create_all databases, baseline refuses to downgrade, non-dev refuses to start without migration history) | 5 passed |
| **Total** | **110 passed, 0 failed** (~20 s) |
| **Same tests on SQL Server 2025 (LocalDB)** via `scripts/validate_mssql.ps1` | **101 passed** (before the control plane; its 9 tests run on SQLite instance DBs) (after fixing 3 SQL Server-only defects, see tracker) |
| Reporting views vs source tables (SQL Server) | ✅ row counts and sums reconcile; no PII columns |
| Frontend `npm run build` | ✅ compiled, TypeScript clean, 21 routes |
| Manual browser | ✅ login → dashboard (real data + badges); ✅ Customer 360 (PII masked for Business Head); ✅ alerts page (all required fields) |

Run: `.venv\Scripts\python -m pytest tests -q`

## Defects found and fixed during build
* Seed picked a live Gemini provider because a key existed in the environment → default is now mock; live use is explicit opt-in.
* Provider outage lost call analysis → now falls back to rule-engine results with a visible "LLM UNAVAILABLE" summary.
* Business Head could not open Customer 360 (over-restrictive permission) → fixed.
* 360 explanation claimed "warmer signal" for active customers; heading said "dormant" → fixed.
* SQL Server only: `VARCHAR(30)` truncation, `IS 0` booleans, `NULLS LAST` — all invisible on SQLite, found by running the suite on SQL Server.
* XGBoost overfit small data (below baseline) → stronger regularisation.

## Gaps (see tracker)
Docker compose, SQL Server full edition / performance at volume, real recordings, live LLM, Playwright E2E, accessibility, performance.
