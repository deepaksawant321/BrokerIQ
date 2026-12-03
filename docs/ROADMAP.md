# Roadmap
**Now (built):** unified schema, three modules with mock providers, event integration, RBAC/audit, 18-page UI, Power BI spec, advisor meeting summaries, 51 tests, encryption at rest.
**Delivery model:** dedicated instance per customer firm (built: provisioning, identity guard, fleet commands, operator control plane with named accounts, roles and mandatory MFA). True shared multi-tenancy is deliberately deferred - see docs/DEPLOYMENT_GUIDE.md "Dedicated instances" for what it would add.
**Next 4 weeks:** (SEC-1 encryption and SEC-2 cookie auth done) ·  AIG-1 labelled call set (harness built; needs reviewers' labels) · Playwright E2E · PBI .pbix.
**Quarter:** Celery/Redis if volume needs a broker · in-app scheduler for the drift check · uplift modelling · SMS/WhatsApp vendor integration (approved sending via mock/SMTP email and meeting summaries are built; live-LLM evaluation on real notes still needed) · SSO (OIDC) · pilot with one branch and a real holdout.
**Later:** multilingual STT/analysis, embedding-based RAG, regulator-specific rule packs, advisor coaching analytics.
