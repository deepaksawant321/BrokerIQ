# Risk Register
| # | Risk | L | I | Mitigation | Owner |
|---|---|---|---|---|---|
| 1 | AI flag treated as a confirmed violation | M | H | Status model + mandatory human review + UI disclaimers | Compliance |
| 2 | Model/LLM hallucinated evidence | M | H | Quote verification; flagged `NOT_FOUND`; rules are deterministic | AI lead |
| 3 | Outreach to non-consented customers | L | H | Hard filters in campaign creation and draft generation; tested | Product |
| 4 | Call recordings/transcripts leak | L | H | Least-privilege role, access audit, retention delete, **field + file encryption at rest** (key custody: `_FILE`/`_COMMAND` secrets-manager sources built, untested against a real vault; KMS envelope encryption remains) | Security |
| 5 | Customer PII sent to external LLM | M | H | Mock default, explicit opt-in, PII masking, pseudonymised context; DPA/vendor review required before live use | Security/Legal |
| 6 | Over-claiming ROI | M | H | Holdout design; `simulated` labelling; no fabricated figures | PM |
| 7 | Weak model value on real data | M | M | Baseline comparison, temporal validation, pilot before rollout | Data science |
| 8 | Rule false positives erode trust | H | M | False-positive tracking; compliance-owned rule tuning | Compliance |
| 9 | Retention/erasure obligations unclear | M | H | Configurable retention; delete endpoint; **legal to set period** | Legal |
| 10 | STT quality on accents/noisy audio | M | M | Provider choice; confidence surfacing (pending) | AI lead |
| 11 | Vendor/API cost growth | L | M | Usage+cost log; budgets (pending) | PM |
| 13 | Encryption key lost or leaked | L | H | Key outside DB/backups, rotation CLI, secrets manager in prod; loss = data loss so key backup is mandatory | Security |
| 12 | Unvalidated SQL Server/Power BI artefacts | M | M | Tracker INF-1/PBI-1; validate in UAT | Data eng |
