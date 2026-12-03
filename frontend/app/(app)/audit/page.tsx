"use client";
import { useState } from "react";
import { Card, DataTable, PageHeader, State } from "@/components/ui";
import { Row } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Audit() {
  const [action, setAction] = useState("");
  const { data, loading, error } = useApi<Row[]>(`/audit-logs?limit=300${action ? `&action=${action}` : ""}`);
  return (
    <>
      <PageHeader title="Audit Logs" sub="Trail of logins, customer/transcript access, reviews and configuration changes." />
      <Card title="Events" right={<select value={action} onChange={e => setAction(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1 text-sm"><option value="">All actions</option>
        {["login", "login_failed", "customer_viewed", "customer_360_viewed", "transcript_viewed", "alert_reviewed", "rule_approved", "campaign_created", "user_created", "config_changed", "call_data_deleted"].map(a => <option key={a}>{a}</option>)}</select>}>
        <State loading={loading} error={error} />
        {data && <DataTable max="40rem" rows={data} cols={[{ key: "at", label: "Time", render: x => new Date(x.at).toLocaleString() }, { key: "user_id", label: "User" }, { key: "action", label: "Action" }, { key: "entity", label: "Entity" }, { key: "entity_id", label: "ID" }, { key: "detail", label: "Detail", render: x => <code className="text-xs">{JSON.stringify(x.detail)}</code> }, { key: "ip", label: "IP" }]} />}
      </Card>
    </>
  );
}
