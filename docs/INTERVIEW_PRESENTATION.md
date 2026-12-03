# Interview Presentation — BrokerIQ (senior AI Project Manager)

## 1. Pitch (60 s)
"Brokers sit on dormant clients, review a sliver of calls, and give advisors scattered context. BrokerIQ is **one platform with three AI modules on one customer record**: it finds who is worth re-contacting, helps the advisor prepare, screens the call for *potential* conduct risk for a human to review, and measures what actually changed — against a holdout."

## 2. What to demo (8 min)
1. **Dashboard** — point at the badges: *actual / predicted / simulated*; "I refuse to show a modelled number as a fact."
2. **Dormant list → Customer 360** — priority, probability, plain-language drivers, consent flags. Click *Suggest engagement*; note the "Mock AI output" label and the approval gate.
3. **Call Monitoring → upload** with scenario `mis_selling` → flags appear. **Compliance Alerts**: excerpt, explanation, source (rule/LLM), validation status, **human decision**. Mark one *False positive* → dashboard false-positive rate becomes real.
4. **Campaigns** — create (consent + holdout), show historical results with the caveat.
5. **Model Monitoring** — registry, usage, and the **event stream** (call.analysed → draft; alert → notification).

## 3. Talk track: decisions a PM should defend
* *Scope control:* one platform, shared schema, event integration — avoids three stovepiped apps.
* *Risk-first AI:* human-in-the-loop, consent gates, PII masking, prompt/output validation, mock-by-default, audit trail.
* *Evidence discipline:* temporal split + embargo, baseline comparison (logistic ≥ XGBoost here — and I report it), no fabricated metrics.
* *Measurement:* randomised holdout → incremental revenue, not "customers who came back".
* *Transparency about gaps:* tracker lists what is untested (SQL Server, Docker, real audio, live LLM) and what is missing (encryption at rest, drift).

## 4. Likely questions
* *"How do you stop data leakage?"* → features ≤ T, label after T, time split + embargo, test that features are invariant to future rows.
* *"Can the AI accuse an advisor?"* → No; alerts are potential risks; only a Compliance Officer can confirm; rules need approval.
* *"What's the ROI?"* → Framework + pilot design; demo numbers are simulated by design.
* *"What would you do next?"* → SEC-1, AIG-1 (labelled call set), INF-1 (SQL Server), pilot with holdout.
* *"Why mock mode?"* → Reproducible demo, zero data egress, CI-safe; live is explicit opt-in after privacy review.

## 5. Timeline/effort framing
Phases 1–10 in the tracker with status and evidence; 41 automated tests green; open items ranked by risk.
