"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge, Card, DataTable, KindBadge, PageHeader, State, inr, pct } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import type { Row } from "@/lib/api";

export default function Dormant() {
  const r = useRouter();
  const [status, setStatus] = useState("dormant"); const [minProb, setMinProb] = useState(0);
  const { data, loading, error } = useApi<Row>(`/dormant?status=${status}&min_prob=${minProb}&limit=200`);
  return (
    <>
      <PageHeader title="Dormant Customer Management" sub="Ranked by priority = reactivation probability × value. Probabilities are model predictions, not facts." />
      <Card title={`${status === "dormant" ? "Dormant" : "At-risk"} customers${data ? ` (${data.total})` : ""}`} right={
        <div className="flex items-center gap-3 text-sm">
          <select value={status} onChange={e => setStatus(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1"><option value="dormant">Dormant</option><option value="at_risk">At risk</option></select>
          <label className="flex items-center gap-2">Min prob <input type="range" min={0} max={0.6} step={0.05} value={minProb} onChange={e => setMinProb(+e.target.value)} /> {pct(minProb, 0)}</label>
          <KindBadge kind="predicted" />
        </div>}>
        <State loading={loading} error={error} />
        {data && <DataTable max="38rem" onRow={x => r.push(`/customers/${x.id}`)} rows={data.items} cols={[
          { key: "client_code", label: "Client" }, { key: "rfm_segment", label: "RFM segment" },
          { key: "recency_days", label: "Days idle", align: "right" }, { key: "frequency", label: "Trades 12m", align: "right" },
          { key: "monetary", label: "Brokerage 12m", align: "right", render: x => inr(x.monetary) },
          { key: "reactivation_prob", label: "Reactivation prob.", align: "right", render: x => pct(x.reactivation_prob) },
          { key: "priority_score", label: "Priority", align: "right" }, { key: "clv_estimate", label: "CLV proxy", align: "right", render: x => inr(x.clv_estimate) },
          { key: "recommendation", label: "Suggested action", render: x => <span title={x.recommendation.note}><Badge v="analysed">{x.recommendation.channel}</Badge> <span className="text-xs text-slate-500">{x.recommendation.play}</span></span> },
          { key: "consent_marketing", label: "Contactable", render: x => x.consent_marketing && !x.do_not_contact ? "Yes" : <Badge v="rejected">Blocked</Badge> },
        ]} />}
      </Card>
    </>
  );
}
