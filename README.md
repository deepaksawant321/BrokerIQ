# BrokerIQ — AI-powered Stock Broking Intelligence Platform

One platform, three integrated AI modules on a shared customer record:
**A. Dormant Customer Activation** · **B. AI Call Monitoring** · **C. AI Advisor Assistant** — plus RBAC, audit, governance, an executive dashboard and a Power BI model.

> **Everything here is synthetic.** No real customers, calls or results. AI runs in **mock mode** unless you opt in to a live provider. Compliance flags are *potential risks for human review*, never legal findings. See `docs/IMPLEMENTATION_TRACKER.md` for exactly what is done, tested and pending.

## Quick start (Windows PowerShell)
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt
cd backend
..\.venv\Scripts\python -m app.seed --reset        # builds the DB, trains the model, runs demo calls
..\.venv\Scripts\python -m uvicorn app.main:app --port 8000
# new terminal
cd frontend ; npm install ; npm run dev            # http://localhost:3000
```
Demo logins + generated password: `.demo_credentials.txt` (git-ignored). API docs: http://localhost:8000/docs
Tests: `.venv\Scripts\python -m pytest tests -q`  → 151 passing.

## Layout
`backend/` FastAPI app · `ai-services/` (`customer_activation`, `call_monitoring`, `advisor_assistant`, `common`) · `ml-engine/` propensity model · `data-engineering/` synthetic generator · `database/` SQL Server DDL + reporting views · `powerbi/` DAX + model · `frontend/` Next.js · `docs/` · `scripts/` · `tests/` · `docker/`.
(AI-service folders use underscores so they are importable Python packages.)

## Live AI (opt-in)
Copy `.env.example` → `.env`; set `LLM_PROVIDER` / `STT_PROVIDER` and keys. Keys in your shell environment are **not** used unless you opt in. Review privacy/vendor terms first.

## Honest status
Built & tested: schema, auth/RBAC, Module A end-to-end, mock-mode B and C, cross-module events, UI, advisor meeting summaries, approved-message sending (mock by default, SMTP email opt-in), drift monitoring (PSI + realised AUC), call-compliance evaluation harness, async call analysis via a DB-backed job queue, pluggable secret sources (file/command), httpOnly-cookie sessions with refresh rotation and CSRF protection, Alembic migrations, encrypted staff identity with a blind index, 151 tests, encryption at rest (PII, transcripts, recordings), dedicated-instance provisioning with a database/key identity guard, operator control plane (named accounts, TOTP MFA, roles, optional OIDC SSO). Verified on SQL Server 2025 (LocalDB): schema, views, full test suite (`scripts/validate_mssql.ps1`). Not yet verified: Docker, Power BI Desktop, real audio, live LLM. Not yet built: SMS/WhatsApp vendors. Details in `docs/`.
