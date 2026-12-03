# Test Plan & Results

## Strategy
Automated: pytest (API integration via FastAPI TestClient on an isolated SQLite DB seeded with 500 synthetic customers; pure-function ML/rules unit tests). Manual: browser checks of the running app. Not yet: load, security (pen test), accessibility, real-audio, live-LLM, SQL Server.

## Latest actual results (2026-12-03)
| Suite | Result |
|---|---|
| `tests/test_platform.py` (auth, RBAC, RM scoping, PII masking, audit, user mgmt) | 7 passed |
| `tests/test_activation.py` (dormancy, RFM, leakage, temporal training, dormant list, campaigns, results labels) | 9 passed |
| `tests/test_calls_advisor.py` (injection block, output filter, rules, human review, transcripts access, consent, events, RAG guardrails, drafts, dashboard labels, AI usage) | 15 passed |
| **Total** | **31 passed, 0 failed** (~19 s) |
| Frontend `npm run build` | ✅ compiled, TypeScript clean, 21 routes |
| Manual browser | ✅ login → dashboard (real data + badges); ✅ Customer 360 (PII masked for Business Head); ✅ alerts page (all required fields) |

Run: `.venv\Scripts\python -m pytest tests -q`

## Defects found and fixed during build
* Seed picked a live Gemini provider because a key existed in the environment → default is now mock; live use is explicit opt-in.
* Provider outage lost call analysis → now falls back to rule-engine results with a visible "LLM UNAVAILABLE" summary.
* Business Head could not open Customer 360 (over-restrictive permission) → fixed.
* 360 explanation claimed "warmer signal" for active customers; heading said "dormant" → fixed.
* XGBoost overfit small data (below baseline) → stronger regularisation.

## Gaps (see tracker)
SQL Server execution of DDL/views, Docker compose, real recordings, live LLM, Playwright E2E, accessibility, performance.
