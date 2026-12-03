# Software Requirements Specification (baseline)

## Functional requirements
| ID | Requirement | Verified by |
|---|---|---|
| FR-A1 | Dormancy = no trade ≥ N days (config); at-risk = last 60% of window | `test_dormancy_rule_is_configurable` |
| FR-A2 | RFM 1–5 scores and named segments computed only from data ≤ as-of | `test_rfm_ignores_future_transactions` |
| FR-A3 | Propensity model trained on temporal split with embargo; metrics stored per version | `test_training_is_temporal_*`, `test_features_never_use_future_rows_*` |
| FR-A4 | Campaigns exclude non-consented/DNC customers and reserve a holdout | `test_campaign_excludes_no_consent_and_reserves_holdout` |
| FR-A5 | Results = treated vs control, incremental brokerage, cost, ROI | `test_campaign_results_*` |
| FR-B1 | Audio upload (type/size validated), consent gate before processing | `test_upload_requires_consent_and_valid_type` |
| FR-B2 | Alert fields: call id, timestamp, excerpt, category, severity, explanation, confidence/validation, review status | `test_alerts_have_all_required_fields_*` |
| FR-B3 | Only approved + active rules fire; invalid regex rejected | `test_unapproved_rule_does_not_fire` |
| FR-B4 | Human review incl. false positive; feeds false-positive rate | `test_human_review_and_false_positive_flow` |
| FR-B5 | LLM quotes are verified against transcript; unverifiable flagged | `test_hallucinated_llm_excerpt_is_marked_unverified` |
| FR-C1 | Customer 360 with dormancy explanation and prediction | `test_customer_360_*` |
| FR-C2 | RAG over approved docs only; refusal for advice/guarantee/execution requests | `test_advisor_refuses_advice_*` |
| FR-C3 | Follow-up drafts need approval; blocked without consent | `test_followup_draft_requires_approval_*` |
| FR-X1 | Modules integrate through persisted events | `test_cross_module_event_chain` |
| FR-P1 | 7 roles, permission map, RM book scoping | `test_rbac_*`, `test_rm_sees_only_own_book` |
| FR-P2 | PII masked by role; transcript access audited | `test_pii_masked_*`, `test_transcripts_restricted_*` |
| FR-P5 | PII, transcripts, notes and recordings encrypted at rest; key required outside dev; rotation supported | `tests/test_encryption.py` |
| FR-P3 | Dashboard metrics tagged actual/predicted/simulated | `test_dashboard_labels_every_metric_kind` |
| FR-P4 | AI usage/cost logged; mock clearly labelled | `test_ai_usage_tracked_and_mock_labelled` |

## Non-functional
Security: PBKDF2-SHA256 (200k) hashing, 5-failure lockout (15 min), JWT 60 min, CORS locked to the web origin, `nosniff`, server-generated upload filenames. Observability: JSON request logs with request id. Portability: SQLAlchemy over SQL Server/SQLite. Performance: 1,500 customers seed+train ≈ 20 s on a laptop; not load-tested.
