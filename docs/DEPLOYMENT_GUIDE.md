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
One command re-runs the whole validation (creates a throwaway DB, applies scripts, runs 31 tests, checks views):
```powershell
powershell -File scriptsalidate_mssql.ps1
```
Manual steps:
1. Create DB `BrokerIQ`; run `database/migrations/001_initial_schema.sql`, then `database/views/002_reporting_star_schema.sql`.
2. `.env`: `DATABASE_URL=mssql+pyodbc://…?driver=ODBC+Driver+18+for+SQL+Server`, `JWT_SECRET=<random 48+ chars>`, `ENVIRONMENT=prod`.
3. Seed demo data only in non-production.
## Live AI (opt-in)
Set `LLM_PROVIDER=gemini|openai|auto` with the key, and `STT_PROVIDER=openai-whisper` with `OPENAI_API_KEY`. Complete vendor/privacy review first — masked transcripts and aggregates leave the network. Verify `GEMINI_MODEL` is available to your key.
## Docker
`docker compose up --build` (needs `MSSQL_SA_PASSWORD` in `.env`). **Untested** — Docker was unavailable during the build.
## Production checklist
TLS termination · secrets in a vault · httpOnly-cookie auth (SEC-2) · encryption at rest (SEC-1) · backups · log shipping · retention job · remove `create_all` in favour of migrations · restrict CORS to the real origin.
