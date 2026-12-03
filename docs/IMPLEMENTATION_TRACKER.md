# Implementation Tracker

_Last updated: 2026-12-03. Status key: ✅ done & tested · 🟡 built, partially verified · ⬜ pending._
Test evidence: `pytest tests` → **151 passed** (also 101/101 before the control plane was added on SQL Server via `scripts/validate_mssql.ps1`) (backend, ML, rules, RBAC, governance, cross-module events). Frontend: `npm run build` passes (TypeScript clean, 21 routes). Manually exercised in browser: login, executive dashboard, Customer 360 (masked PII), compliance alerts.

## Phase status
| Phase | Scope | Status | Evidence / notes |
|---|---|---|---|
| 1 | BRD, SRS, PRD, architecture | 🟡 | Written (concise baselines); need stakeholder validation against a real broker's policies |
| 2 | DB design, auth, synthetic data | ✅ | 30 tables, FKs/indexes/constraints; SQL Server DDL generated from models (`database/migrations/001`) and **applied to SQL Server 2025 (LocalDB)**; JWT auth, lockout, RBAC (7 roles); synthetic generator |
| 3 | Dormant Customer Activation AI | ✅ | Configurable dormancy, RFM, time-aware XGBoost + logistic baseline, SHAP-style contributions, CLV proxy, campaigns with holdout, incremental ROI. Tests prove no look-ahead |
| 4 | AI Advisor Assistant | 🟡 | Customer 360, dormancy explanation, RAG over approved KB (TF-IDF), guardrails, draft + approval, **meeting summaries** (extractive structure + rule scan of the notes, draft -> advisor edit/approve -> filed to the customer's interaction history; tested, mock LLM only). Approved follow-up drafts can be **sent** (`POST /advisor/recommendations/{id}/send`): consent, do-not-contact and channel preference re-checked at send time, one send per draft, attempts logged without message text; mock provider by default, SMTP email opt-in (live SMTP untested); SMS/WhatsApp vendors pending |
| 5 | AI Call Monitoring | 🟡 | Upload, STT (mock / Whisper), rules + LLM analysis, alerts, human review, retention delete. **Real audio only via Whisper key; diarisation not implemented for Whisper; not tested with real recordings/live LLM** |
| 6 | Cross-module workflows | ✅ | Persisted event bus; call→interaction→draft; alert→notification; reactivation tracking. Tested |
| 7 | Power BI | 🟡 | Star-schema views **created and reconciled on SQL Server 2025** (row counts, sums, no PII). DAX + model doc authored. **DAX not opened in Power BI Desktop; no .pbix** (PBI-2..3) |
| 8 | Security, audit, governance | 🟡 | RBAC, row scoping for RMs, PII masking, **encryption at rest (fields + recordings)**, audit trail (attempted emails masked), prompt/output validation, usage+cost log. **Drift monitoring built; secrets-manager seam built (`*_FILE`/`*_COMMAND`); KMS envelope encryption pending** |
| 9 | E2E testing & deployment | 🟡 | Backend suite green; Dockerfiles + compose written, **Docker not available here → untested**; full suite also passes on real SQL Server via `scripts/validate_mssql.ps1`; no browser E2E suite |
| 10 | Interview material | ✅ | `INTERVIEW_PRESENTATION.md` talk track + demo script |

## Pending work (ranked)
| ID | Item | Why it matters |
|---|---|---|
| ~~SEC-1~~ | ✅ **Done 2026-12-03:** Fernet field encryption (customer name/email/phone, transcripts, call summaries, alert excerpts + reviewer notes, interaction summaries, advisor drafts) and encrypted recordings (`BIQ1` files); key rotation; migrate/verify/rotate CLI; 10 tests incl. raw-DB inspection, tamper and context-swap detection. Verified on SQLite and SQL Server. **Remaining:** **staff email/name now encrypted too (2026-12-03):** login looks users up through a keyed HMAC blind index (`Users.email_bidx`, separate `BLIND_INDEX_KEY`; Alembic `0002`; `encrypt_data.py reindex` after changing that key; the index only supports exact match, not partial search, and a DB holder without the key sees only which rows share an email). Still open: `city`/`age_band` are quasi-identifiers left clear; no KMS/HSM integration (key from env/file); no automatic retention purge job | Closes the encryption requirement for customer data |
| ~~SEC-2~~ | ✅ **Done 2026-12-03:** httpOnly session cookie + rotating refresh token (hashed, reuse detection revokes the family), double-submit CSRF, per-IP login throttle (429), UI no longer stores a token; verified in a real browser across :3000/:8000. **Remaining:** no BFF needed while UI and API share a site; no MFA/SSO (OIDC) yet; the login body still returns a Bearer token for API clients; throttle counts audit rows (fine for one DB, not a WAF) | Removes the XSS-steals-token path |
| AIG-1 | 🟡 **Harness done 2026-12-03** (`scripts/evaluate_calls.py`: per-category precision/recall, missed/false-alarm lists, reliability gating; rules layer only). **Still pending: the labelled set itself** - >=100 calls (ideally 300) labelled by independent Compliance reviewers - and an LLM-layer evaluation with a live key. Bundled samples are builder-written smoke tests | No accuracy claim can be made for Module B today — none is made |
| ~~AIG-2~~ | ✅ **Done 2026-12-03:** PSI on 14 features + score distribution against training deciles stored with the model, realised-AUC check once outcomes mature, `DriftReports` table, API + Models page card, `scripts/drift_check.py` (exit code for schedulers, opt-in retrain). **Remaining:** no in-app scheduler (use cron/Task Scheduler until INF-2); realised AUC is not measurable on the demo data yet (needs >= 50 matured predictions from an earlier run) | Closes the drift gap; thresholds are conventions to tune on real data |
| ~~INF-1~~ | ✅ **Done 2026-12-03:** schema + views run on SQL Server 2025 Express (LocalDB); 41/41 tests pass; found and fixed 3 SQL Server-only defects (below). **Alembic added later the same day:** frozen `0001` baseline (31 tables), `alembic upgrade head` on a fresh SQL Server 2025 LocalDB database matches the models exactly, `stamp` path for existing databases, non-dev refuses to start without migration history, Docker CMD migrates first (Docker untested). **Remaining:** a run on a full SQL Server edition/Azure SQL; the first real schema change will be the true test of the revision workflow | Closed the main portability gap |
| ~~INF-2~~ | ✅ **Done 2026-12-03 (without Redis):** DB-backed job queue + embedded/standalone worker, async call analysis (`CALL_PROCESSING=async`), job status API, UI polling. **Remaining:** default stays sync; no load test, so throughput is unmeasured; Celery/Redis only if a broker is needed at volume; transcription of long audio still happens inside the job (single-threaded per worker) | Upload no longer has to block on STT/LLM |
| PBI-2..3 | Open DAX in Power BI Desktop and build .pbix; window-aware incremental-revenue measure (PBI-1, view validation, is done) | See `powerbi/README.md` |
| ADV-1 | ✅ **Done 2026-12-03:** meeting summaries and approved-message sending (mock + SMTP email). **Remaining:** SMS/WhatsApp vendor integration; a live SMTP send and live-LLM summary quality not exercised | Approval no longer ends at a flag; delivery is a separate gated step |
| ML-1 | Hyper-parameter search, calibration, uplift (causal) modelling | Current AUC is modest on synthetic data; see AI model doc |
| QA-1 | Playwright E2E suite; accessibility audit | Only manual browser checks done |

## Encryption at rest (2026-12-03)
Design: `backend/app/crypto.py` — Fernet (AES-128-CBC + HMAC-SHA256, authenticated); `EncryptedText`/`EncryptedJSON` column types encrypt on write and decrypt on read transparently; per-column context label is sealed inside the ciphertext so values copied between columns fail to decrypt; `MultiFernet` gives rotation. Recordings are written only as encrypted files. The activation pipeline selects only non-PII customer columns (data minimisation). Encrypted columns are not searchable in SQL (customer search uses the plaintext pseudonymous `client_code`).
Evidence: raw-table inspection on SQLite and SQL Server shows only `enc:v1:` values and 0 plaintext emails; on-disk recording contains no plaintext bytes and round-trips; tampering and wrong-key reads raise `DecryptionError`; production refuses to start without a key.
Threat model: protects against database/backup/file-share exposure; does **not** protect against a compromised app server or key holder, and complements (not replaces) TDE and disk encryption.
Found during this work: a LocalDB orphan process after a stop/start cycle blocked connections; fixed by terminating the stale `sqlservr` and restarting. Also: encrypted columns now emit `VARCHAR(max)` on SQL Server instead of deprecated `TEXT`.

## SQL Server validation (2026-12-03)
Target: Microsoft SQL Server 2025 Express (LocalDB), ODBC Driver 18, `scripts/validate_mssql.ps1` (drops/recreates a throwaway DB, applies migration + views, runs the whole suite against it, then queries every view).
Defects SQLite had been hiding, all fixed:
1. `ComplianceAlerts.validation_status` was `VARCHAR(30)`; real values reach 40 chars → *string truncated* error. Widened to 60.
2. `.is_(False)` / `.is_(True)` render `IS 0` → invalid T-SQL. Replaced with `== False/True`.
3. `ORDER BY … NULLS LAST` is not T-SQL. Replaced with a portable `CASE` expression.
View reconciliation: transactions 38,015 = 38,015; brokerage sum equal; campaign targets 356 = 356; reactivated 30 = 30; alerts 14 = 14; calls 7 = 7; 0 orphan dates; 0 PII columns; no transcript text.
Not covered: full-edition SQL Server/Azure SQL specifics, performance at volume, DAX semantics.

## Known limitations (stated plainly)
* All data is synthetic; any ROI/uplift shown is **simulated** and labelled as such.
* Mock STT reads scripted transcripts keyed by file hash/scenario — it does **not** understand audio.
* Model metrics are from synthetic data and will differ run to run.
* Rule engine is keyword/regex-based; it will miss paraphrases and produce false positives — hence mandatory human review.
