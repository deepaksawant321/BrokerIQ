# AI Model Documentation

## 1. Reactivation propensity (Module A) — `ml-engine/propensity.py`
**Question answered:** of customers already dormant at date T, who will trade again in the next 60 days?
**Population:** dormant at snapshot T (recency ≥ `dormancy_days`). **Label:** ≥1 trade in (T, T+60d].
**Features (14):** recency, 12m/3m trade frequency, 12m and peak-12m brokerage, tenure, avg ticket, 90d/30d app activity, balance, product segments, risk/age codes, dormancy depth. All computed from rows dated ≤ T.
**Algorithm:** XGBoost (depth 2, 120 trees, strong regularisation, class-weight capped at 8) with a standardised logistic-regression baseline, so we can see whether complexity earns anything.
**Leakage controls:** (a) features ≤ snapshot; (b) label strictly after; (c) time-based split — the latest snapshot whose label window has fully elapsed is validation, earlier snapshots train; (d) embargo: training snapshots whose label window overlaps validation are dropped; (e) only dormant customers modelled. Unit test `test_features_never_use_future_rows_and_labels_are_future_only` proves features are identical with and without future data.
**Explanations:** per-customer top-3 XGBoost native SHAP contributions, shown in plain words on Customer 360.
**Priority score:** percentile of `probability × CLV proxy`. **CLV proxy:** peak trailing-12-month brokerage × 2 (historical, undiscounted) — a placeholder to be replaced with the firm's definition.

**Measured performance (synthetic data, seed run, temporal holdout, 1,500 customers):** ROC-AUC ≈ 0.63, logistic baseline ≈ 0.66 (varies by run; always read the live value on *AI Predictions*). ~4–5% positive rate. This is **modest** and the baseline is competitive — an honest result for small synthetic data. These numbers are **not evidence of real-world performance**; the registry stores them with that caveat.
**Known limits:** small positive counts → noisy metrics; no calibration step; predicts propensity, not *causal uplift* (see ML-1); synthetic reactivation depends mostly on a latent "warmth" proxy.
**Monitoring:** model versions + metrics stored; drift monitoring pending (AIG-2).

## 2. Call compliance screening (Module B) — `ai-services/call_monitoring`
**Components:** (1) approved regex rules over advisor turns (deterministic, auditable); (2) LLM structured analysis (summary, sentiment, flags with exact quotes and confidence); (3) quote verification; (4) merge into alerts; (5) checklist-based quality score (greeting, risk disclosure, recording disclosure, courtesy, next step, talk-ratio).
**Status semantics:** rule hit → `rule_matched_pending_human_review`; LLM flag → `llm_flag_excerpt_verified` or `…NOT_FOUND_in_transcript`; humans set `human_confirmed` / `human_rejected_false_positive`. Nothing is a violation until a human says so.
**Evaluation:** **none yet.** No precision/recall claim is made. Plan: label ≥300 calls with Compliance, report per-category precision/recall, tune rules (AIG-1). In mock mode the "LLM" returns no flags; only rules fire.
**Known limits:** regex misses paraphrase/other languages; Whisper gives no diarisation (speakers stay `unlabelled`, so customer speech may also be screened); STT errors propagate.

## 3. Advisor assistant (Module C) — `ai-services/advisor_assistant`
Retrieval: TF-IDF (1–2-grams) over paragraph chunks of approved documents, minimum similarity 0.08 else "no approved answer". Generation: guarded LLM call with pseudonymised aggregates. Guardrails in code: advice/guarantee/execution questions refused; output filter strips guaranteed-return language; drafts require approval; consent gate. **Meeting summaries:** key points, action items and concerns are extracted verbatim from the advisor's notes by sentence rules (never generated), the approved compliance rules are run over the notes, and only a 3–4 sentence prose summary comes from the LLM (extractive in mock mode, labelled `[MOCK SUMMARY]`). The LLM receives the masked notes and the client code only. Output is a draft; approval files it to the interaction history and nothing is sent. The action-item and concern rules are keyword heuristics, so they can miss items or include false ones, which is why the heading says "extracted - verify". **Evaluation:** none beyond unit tests; groundedness/faithfulness evaluation (including live-LLM summary quality on real notes) is pending.

## 4. LLM governance — `ai-services/common/llm.py`
Injection screen → PII masking (email, phone, PAN-style IDs, long numbers) → provider call → output filter → usage row (module, provider, model, tokens, indicative cost, latency, blocked, `is_mock`). Token counts for cost are estimated (chars/4) and prices are indicative — reconcile with provider invoices.
