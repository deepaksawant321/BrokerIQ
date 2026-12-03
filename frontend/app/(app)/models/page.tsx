"use client";
import { useState } from "react";
import { Badge, Btn, Card, DataTable, PageHeader, State, ts } from "@/components/ui";
import { Row, api } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Models() {
  const { data: m, loading, error } = useApi<Row[]>("/ai/models");
  const { data: u } = useApi<Row[]>("/ai/usage");
  const { data: ev } = useApi<Row[]>("/events?limit=40");
  const { data: dr, reload: reloadDrift } = useApi<Row[]>("/ai/drift");
  const [dBusy, setDBusy] = useState(false); const [dErr, setDErr] = useState("");
  async function check() { setDBusy(true); setDErr(""); try { await api("/ai/drift/check", { body: {} }); reloadDrift(); } catch (x) { setDErr((x as Error).message); } finally { setDBusy(false); } }
  const latest = dr?.[0];
  return (
    <>
      <PageHeader title="AI Model Monitoring" sub="Model registry, usage and cost tracking, and the cross-module event stream. Drift is measured against the training distribution; it never retrains the model by itself." />
      <State loading={loading} error={error} />
      <Card title="Model versions" className="mb-4">{m && <DataTable rows={m} cols={[
        { key: "name", label: "Model" }, { key: "version", label: "Version" }, { key: "module", label: "Module" }, { key: "algorithm", label: "Algorithm" },
        { key: "is_active", label: "State", render: x => x.is_active ? <Badge v="approved">active</Badge> : <Badge v="draft">retired</Badge> },
        { key: "metrics", label: "Measured metrics", render: x => x.metrics.roc_auc ? `AUC ${x.metrics.roc_auc} · PR-AUC ${x.metrics.pr_auc} · lift ${x.metrics.lift_top_decile}×` : <span className="text-slate-400">{x.metrics.evaluation || "—"}</span> }]} />}</Card>
      <Card title="Drift monitoring (active model)" className="mb-4">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <Btn onClick={check} disabled={dBusy}>{dBusy ? "Checking…" : "Run drift check"}</Btn>
          {dErr && <span className="text-red-600">{dErr}</span>}
          {latest ? <span className="text-slate-600">Last check {ts(latest.checked_at)} · <Badge v={latest.status === "significant" ? "failed" : latest.status === "moderate" ? "draft" : "approved"}>{latest.status}</Badge> · score PSI {latest.score_psi ?? "n/a"} · {latest.retrain_recommended ? "retrain recommended" : "no retrain recommended"}</span> : <span className="text-slate-500">No check has been run yet.</span>}
        </div>
        {latest && <>
          {latest.details.reasons?.length > 0 && <ul className="mt-2 list-disc pl-5 text-sm text-amber-700">{latest.details.reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>}
          <p className="mt-2 text-xs text-slate-500">PSI compares today&apos;s dormant population with the training data: under 0.10 stable, 0.10–0.25 moderate, over 0.25 significant. It shows the inputs moved, not that predictions got worse. {latest.realised_auc != null ? `Realised AUC on matured predictions: ${latest.realised_auc}.` : latest.details.realised_note}</p>
          <div className="mt-3">{<DataTable rows={Object.entries(latest.details.features as Record<string, Row>).map(([f, v], i): Row => ({ ...v, id: i, feature: f })).sort((a, b) => b.psi - a.psi)} cols={[
            { key: "feature", label: "Feature" }, { key: "psi", label: "PSI", align: "right" },
            { key: "status", label: "Shift", render: x => <Badge v={x.status === "significant" ? "failed" : x.status === "moderate" ? "draft" : "approved"}>{x.status}</Badge> }]} />}</div>
        </>}
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="AI usage & cost">{u && <DataTable rows={u.map((x, i) => ({ ...x, id: i }))} cols={[
          { key: "module", label: "Module" }, { key: "provider", label: "Provider" }, { key: "is_mock", label: "Mode", render: x => x.is_mock ? <Badge v="draft">mock</Badge> : <Badge v="approved">live</Badge> },
          { key: "calls", label: "Calls", align: "right" }, { key: "prompt_tokens", label: "Prompt tok", align: "right" }, { key: "completion_tokens", label: "Compl. tok", align: "right" },
          { key: "cost_usd", label: "Cost $", align: "right" }, { key: "blocked", label: "Blocked", align: "right" }]} />}</Card>
        <Card title="Event stream (module integration)">{ev && <DataTable rows={ev} cols={[{ key: "at", label: "At", render: x => ts(x.at) }, { key: "name", label: "Event" }, { key: "customer_id", label: "Customer" }, { key: "handled", label: "Handled", render: x => x.handled ? "✓" : <Badge v="failed">failed</Badge> }]} />}</Card>
      </div>
    </>
  );
}
