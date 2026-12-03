# Deployment Guide
## Local (verified)
```powershell
cd brokeriq
python -m venv .venv ; .venv\Scripts\python -m pip install -r backend\requirements.txt
cd backend ; ..\.venv\Scripts\python -m app.seed --reset      # synthetic data; writes ..\.demo_credentials.txt
..\.venv\Scripts\python -m uvicorn app.main:app --port 8000   # API  (/docs for Swagger)
cd ..\frontend ; npm install ; npm run dev                     # UI on http://localhost:3000
```
Note: in dev the JWT secret is random per process, so restarting the API signs everyone out.
## SQL Server (validated on SQL Server 2025 Express / LocalDB)
One command re-runs the whole validation (creates a throwaway DB, applies scripts, runs 122 tests, checks views):
```powershell
powershell -File scripts/validate_mssql.ps1
```
Manual steps:
1. Create an empty DB `BrokerIQ`, then from the repo root with `DATABASE_URL` set: `alembic upgrade head` (schema; Alembic is the migration path), then run `database/views/002_reporting_star_schema.sql` (reporting views). The generated `database/migrations/001_initial_schema.sql` is the same schema as plain T-SQL for DBAs who prefer to review/apply it by hand - then run `alembic stamp head`. A database that already matches the models (e.g. built by dev `create_all`) only needs `alembic stamp head`. Change the schema with `alembic revision --autogenerate -m "..."`, review the file, then `alembic upgrade head`; never edit `0001_baseline.py`. Non-dev environments refuse to start on a database without migration history; the Docker image runs `alembic upgrade head` before starting the API. Verified on SQL Server 2025 LocalDB: a fresh `upgrade head` matches the models exactly (no diff).
2. `.env`: `DATABASE_URL=mssql+pyodbc://…?driver=ODBC+Driver+18+for+SQL+Server`, `JWT_SECRET=<random 48+ chars>`, `ENVIRONMENT=prod`.
3. Seed demo data only in non-production.
## Live AI (opt-in)
Set `LLM_PROVIDER=gemini|openai|auto` with the key, and `STT_PROVIDER=openai-whisper` with `OPENAI_API_KEY`. Complete vendor/privacy review first — masked transcripts and aggregates leave the network. Verify `GEMINI_MODEL` is available to your key.
## Docker
`docker compose up --build` (needs `MSSQL_SA_PASSWORD` in `.env`). **Untested** — Docker was unavailable during the build.
## Sending approved messages
Default `MESSAGING_PROVIDER=mock`: the Send button records a *simulated* attempt and delivers nothing. For real email set `MESSAGING_PROVIDER=smtp`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` (store the password in a secrets manager). SMS/WhatsApp have no vendor integration and are refused by the SMTP provider. Review consent/e-communication rules and archiving requirements with compliance before enabling; test against a sandbox mailbox first - the SMTP path is covered only by a fail-closed test, not by a live send.
## Drift monitoring
Schedule `python scripts/drift_check.py` (daily/weekly) with cron or Windows Task Scheduler; it stores a report, exits 1 on significant drift so the scheduler can alert, and retrains only if you add `--retrain-if-drifted`. Run `POST /api/activation/run` once after upgrading so the active model carries its training reference.
## Evaluating call monitoring
`python scripts/evaluate_calls.py <labels.jsonl> [--db] [--json report.json]` (label format in `ai-services/call_monitoring/evaluation.py`). Use calls labelled by Compliance reviewers; the output says when the sample is too small to quote.
## Background processing
Default is synchronous. For async call analysis set `CALL_PROCESSING=async` and run a worker: either `JOB_WORKER=embedded` (a thread inside the API process; simplest) or one or more separate `python scripts/worker.py` processes with the same `DATABASE_URL` and `FIELD_ENCRYPTION_KEY`. Failed jobs retry 3 times with back-off, then the call is marked `failed`; `GET /api/jobs/{id}` shows state. Monitor the `Jobs` table for `failed` and long-`queued` rows.
## Browser sessions (cookie auth)
The UI signs in with httpOnly cookies, so page scripts cannot read the token: `biq_session` (access JWT, 15 min, `SESSION_MINUTES`), `biq_refresh` (rotating opaque token, 7 days, `REFRESH_DAYS`, sent only to `/api/auth`, stored server-side as a SHA-256 hash) and `biq_csrf` (readable; writes must echo it in `X-CSRF-Token`). Reusing a rotated refresh token revokes that whole login (theft/replay signal, audited). Logins are throttled per IP (`LOGIN_IP_LIMIT` failures / `LOGIN_IP_WINDOW_MINUTES`, then 429) on top of the 5-strikes account lock. API clients can still use the Bearer token from the login response. Cookies use `SameSite=Lax`; this works across ports on the same host (localhost dev) and across subdomains of one site, but a UI on an unrelated domain would need a proxy. Add the real UI origin to the CORS list in `main.py`.
## Encryption at rest
* Set `FIELD_ENCRYPTION_KEY` (Fernet; comma-separated for rotation). Non-dev environments refuse to start without it. In dev a key file `.dev_field_key` (git-ignored) is created automatically.
* Existing plaintext data: `python scripts/encrypt_data.py verify` (report) → `migrate` (encrypt rows + recordings in place) → `verify` (must say OK). Back up first.
* Staff emails are searched through an HMAC blind index, which needs its own key: set `BLIND_INDEX_KEY` (32+ random characters; `_FILE`/`_COMMAND` variants exist; required outside dev; dev auto-creates git-ignored `.dev_blind_key`). Keep it separate from the Fernet key: rotating the Fernet key never touches it; if you ever change the blind key, run `python scripts/encrypt_data.py reindex` (verify reports wrong indexes). Losing it locks every staff user out until reindexed with the old key restored. Upgrading an existing database: back up, `alembic upgrade head` (migration 0002 backfills the index and widens the columns), then `encrypt_data.py migrate` and `verify`.
* Rotate: put the new key first (`new,old`), run `rotate`, run `verify`, remove the old key.
* Secrets manager: instead of putting the key in `.env`, set `FIELD_ENCRYPTION_KEY_FILE` (a mounted secret: Docker/Kubernetes secrets, Key Vault CSI driver) or `FIELD_ENCRYPTION_KEY_COMMAND` (a command that prints the key, e.g. `az keyvault secret show ... -o tsv`, `aws secretsmanager get-secret-value ...`, `vault kv get -field=key ...`); the same `_FILE`/`_COMMAND` pair exists for `JWT_SECRET`. Set only one source per secret (ambiguity refuses to start), a malformed or unreadable key refuses to start, and the key value is never logged. The command runs without a shell with a 15 s timeout and comes only from server configuration. This is a secrets-manager seam, not KMS envelope encryption: the key still lives in process memory. Not tested against a real vault.
* Store the key in a secrets manager, never in the database or its backups. **Losing the key makes the data unrecoverable.**
* Also enable SQL Server TDE and disk encryption (defence in depth; this layer protects against DB/backup/file-share exposure, not a compromised app server).

## Dedicated instances (SaaS delivery model)
One customer firm = one isolated instance: its own database, field-encryption key, blind-index key, JWT secret, recordings store, ports and (optionally) compose project. Nothing is shared, so a leak or key compromise at one firm cannot reach another, and each firm can be upgraded, backed up and restored on its own schedule.
```powershell
python scripts/provision_instance.py acme --name "Acme Securities" --admin-email it@acme.example           # SQLite file (small/pilot)
python scripts/provision_instance.py acme --name "Acme Securities" --admin-email it@acme.example --database-url "<EMPTY SQL Server db>"
python scripts/instances.py list | verify [slug] | upgrade [slug] | run <slug>
```
Provisioning writes `instances/<slug>/` (git-ignored): `.env` with freshly generated secrets, `instance.json` (non-secret metadata), `credentials.txt` (first admin password), `docker-compose.yml` (own project/ports/volumes, untested). It then applies Alembic, stamps the database with the instance id plus a key check value, and creates roles, the first Super Admin and the default call-compliance rules **unapproved** (the firm's Compliance Officer approves them). No demo data is loaded. Mock providers are the defaults.
**Guard against wiring mistakes:** when `INSTANCE_ID` is set the API and `scripts/worker.py` refuse to start if the database is stamped for another instance, is unstamped, or the configured field key cannot decrypt the stamp (e.g. instance A's key on B's database). Fleet commands run each instance in a child process with only its own `.env`.
### Control plane (operator console)
```powershell
python scripts/control_plane.py init                    # once: first admin, temporary password shown ONCE
python scripts/control_plane.py run                     # http://127.0.0.1:8900
python scripts/control_plane.py reset-password <user>   # break-glass (needs shell access to the host; audited as "cli")
python scripts/control_plane.py reset-mfa <user>
```
A separate service (not part of any customer instance) for the operator team. It lists every instance with a read-only health probe (running / not running / **identity mismatch** if a port answers for the wrong instance) and can verify, provision, upgrade and decommission. Upgrade needs a "backup exists" confirmation; decommission needs the typed slug, refuses while the instance still answers, and *moves* the folder to `instances/_archived/` (database, recordings and keys are **not** deleted: that is your retention decision).
**Accounts and MFA.** Everyone has a named account with a role: `admin` (everything, including operator accounts and decommission), `operator` (provision, verify, upgrade) or `viewer` (read-only). Sign-in is password, then, on first use, a forced password change and authenticator enrolment (any TOTP app; enter the key manually, RFC 6238, 6 digits), then the 6-digit code. MFA is mandatory: no session exists until the second factor is accepted. Eight one-time recovery codes are shown once at enrolment. Admins create accounts (temporary password shown once), change roles, deactivate/reactivate, reset passwords and reset MFA; the last active admin and your own account are protected. Role changes, deactivation and password/MFA resets end that person's sessions on their next request. Passwords: 12+ characters, PBKDF2-SHA256 (600k). TOTP codes cannot be replayed. An account locks for 15 minutes after 5 failed password/MFA attempts; there is also a 5-failures-per-IP throttle. A control plane created by the first release (single shared login) is migrated to an admin account that must then enrol MFA.
**Audit.** Every action is appended to `instances/_control/audit.jsonl` with the person's username and role (sign-ins, failures, MFA enrolment/recovery use, operator changes, instance operations). No endpoint returns `.env` contents or database URLs, and no password, TOTP secret or code is logged.
**Hardening notes.** httpOnly SameSite=Strict session (30 min), custom-header requirement on writes, strict CSP. It binds to 127.0.0.1; to reach it remotely put it behind your TLS reverse proxy plus VPN/IP allow-list and set `CP_SECURE_COOKIES=1` (not tested behind a proxy). TOTP secrets are Fernet-encrypted with `instances/_control/totp.key` on the same host: back up `_control/` (operators.db, totp.key, session.key) together, keep it owner-only, and treat host access as the root of trust. Not built: SSO/OIDC, WebAuthn/passkeys, e-mail or SMS recovery, QR code display (the key and an otpauth link are shown instead), per-IP allow-listing inside the app. It starts/stops no customer processes.
Operator responsibilities that the scripts do not cover: creating the empty database on your SQL Server/Azure SQL (and one database per firm), DNS/TLS and the reverse proxy per firm (UI and API on one site, `ENVIRONMENT=prod`), per-instance backups together with that instance's `.env` (losing `FIELD_ENCRYPTION_KEY` loses the data), moving each `.env` secret into a vault, rotating the one-time admin password, offboarding (export, then delete database, recordings and `instances/<slug>/`), billing and a control-plane UI. `upgrade` is a plain `alembic upgrade head` per instance: back up first and upgrade one canary instance before the rest. Not yet verified: Docker/compose, a real multi-instance deployment behind a proxy.
## Production checklist
TLS termination · secrets in a vault (incl. `FIELD_ENCRYPTION_KEY`) · set `ENVIRONMENT=prod` so cookies are `Secure` · serve UI and API from the same site (e.g. one domain behind a reverse proxy) and run uvicorn with `--proxy-headers` so the per-IP login throttle sees real client IPs · TDE on SQL Server · backups · log shipping · retention job · (`create_all` is already dev-only; apply `alembic upgrade head` as a deploy step) · restrict CORS to the real origin.
