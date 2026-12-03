# User Manual (by role)
**Sign in** with a demo account (see `.demo_credentials.txt`). Navigation shows only what your role may use.
* **Relationship Manager** — *Dormant Customers* → open a customer → read *Activity & dormancy explanation* → *Suggest engagement* / *Draft follow-up* → **Approve** (recorded; nothing is sent automatically). Use *Advisor Assistant* to ask policy/product questions (approved knowledge only). You see only your own customers.
* **Sales Manager / Business Head** — *Campaigns*: create from top-priority consented customers (a holdout is reserved), launch, then read treated-vs-control results. *Executive Dashboard* shows ACTUAL / PREDICTED / SIMULATED badges.
* **Compliance Officer** — *Compliance Alerts*: read the excerpt and explanation, then **Confirm**, **False positive** or **Escalate** (add notes). *Call Transcript* shows flagged lines. Manage rules (API) — new rules do nothing until approved. *Knowledge Base*: approve documents.
* **Data Analyst** — *AI Predictions* (metrics, distribution, re-run), *Model Monitoring* (usage, events), *Business Analytics*.
* **Super Admin** — *User Management*, *System Settings* (e.g. `dormancy_days`; re-run the model after changing), *Audit Logs*.
**Reading flags:** an alert means "a rule or model noticed something", not "the advisor broke a rule". Low confidence or `NOT_FOUND` validation means treat with extra scepticism.
