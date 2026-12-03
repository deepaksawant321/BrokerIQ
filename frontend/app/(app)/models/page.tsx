"use client";
import { Badge, Card, DataTable, PageHeader, State } from "@/components/ui";
import { Row } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Models() {
  const { data: m, loading, error } = useApi<Row[]>("/ai/models");
  const { data: u } = useApi<Row[]>("/ai/usage");
  const { data: ev } = useApi<Row[]>("/events?limit=40");
  return (
    <>
      <PageHeader title="AI Model Monitoring" sub="Model registry, usage and cost tracking, and the cross-module event stream. Drift monitoring is on the roadmap (tracker AIG-2)." />
      <State loading={loading} error={error} />
      <Card title="Model versions" className="mb-4">{m && <DataTable rows={m} cols={[
        { key: "name", label: "Model" }, { key: "version", label: "Version" }, { key: "module", label: "Module" }, { key: "algorithm", label: "Algorithm" },
        { key: "is_active", label: "State", render: x => x.is_active ? <Badge v="approved">active</Badge> : <Badge v="draft">retired</Badge> },
        { key: "metrics", label: "Measured metrics", render: x => x.metrics.roc_auc ? `AUC ${x.metrics.roc_auc} · PR-AUC ${x.metrics.pr_auc} · lift ${x.metrics.lift_top_decile}×` : <span className="text-slate-400">{x.metrics.evaluation || "—"}</span> }]} />}</Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="AI usage & cost">{u && <DataTable rows={u.map((x, i) => ({ ...x, id: i }))} cols={[
          { key: "module", label: "Module" }, { key: "provider", label: "Provider" }, { key: "is_mock", label: "Mode", render: x => x.is_mock ? <Badge v="draft">mock</Badge> : <Badge v="approved">live</Badge> },
          { key: "calls", label: "Calls", align: "right" }, { key: "prompt_tokens", label: "Prompt tok", align: "right" }, { key: "completion_tokens", label: "Compl. tok", align: "right" },
          { key: "cost_usd", label: "Cost $", align: "right" }, { key: "blocked", label: "Blocked", align: "right" }]} />}</Card>
        <Card title="Event stream (module integration)">{ev && <DataTable rows={ev} cols={[{ key: "at", label: "At", render: x => new Date(x.at).toLocaleString() }, { key: "name", label: "Event" }, { key: "customer_id", label: "Customer" }, { key: "handled", label: "Handled", render: x => x.handled ? "✓" : <Badge v="failed">failed</Badge> }]} />}</Card>
      </div>
    </>
  );
}
