"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, Legend } from "recharts";
import { Badge, Card, DataTable, PageHeader, State } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import type { Row } from "@/lib/api";

export default function Customers() {
  const r = useRouter();
  const [status, setStatus] = useState(""); const [q, setQ] = useState("");
  const { data, loading, error } = useApi<Row>(`/customers?limit=200${status ? `&status=${status}` : ""}${q ? `&q=${encodeURIComponent(q)}` : ""}`);
  const { data: seg } = useApi<Row[]>("/segments/summary");
  const byRfm: Row = {};
  (seg || []).forEach(s => { byRfm[s.rfm_segment] ??= { name: s.rfm_segment, active: 0, at_risk: 0, dormant: 0 }; byRfm[s.rfm_segment][s.dormancy_status] = s.customers; });
  return (
    <>
      <PageHeader title="Customer Intelligence" sub="RFM segments and the customer base. Contact data is masked unless your role permits it." />
      <Card title="RFM segments by dormancy status" className="mb-4">
        <div className="h-64"><ResponsiveContainer><BarChart data={Object.values(byRfm)}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e6ebf2" /><XAxis dataKey="name" fontSize={11} /><YAxis fontSize={11} /><Tooltip /><Legend />
          <Bar dataKey="active" stackId="a" fill="#0fa3a3" /><Bar dataKey="at_risk" stackId="a" fill="#e0a82e" /><Bar dataKey="dormant" stackId="a" fill="#12304f" />
        </BarChart></ResponsiveContainer></div>
      </Card>
      <Card title={`Customers${data ? ` (${data.total})` : ""}`} right={
        <div className="flex gap-2">
          <input placeholder="Client code…" value={q} onChange={e => setQ(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1 text-sm" />
          <select value={status} onChange={e => setStatus(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1 text-sm">
            <option value="">All statuses</option><option>active</option><option>at_risk</option><option>dormant</option></select>
        </div>}>
        <State loading={loading} error={error} />
        {data && <DataTable onRow={x => r.push(`/customers/${x.id}`)} rows={data.items} cols={[
          { key: "client_code", label: "Client" }, { key: "full_name", label: "Name" }, { key: "email", label: "Email" }, { key: "phone", label: "Phone" },
          { key: "city", label: "City" }, { key: "age_band", label: "Age" }, { key: "risk_profile", label: "Risk profile" },
          { key: "status", label: "Status", render: x => <Badge v={x.status} /> },
          { key: "consent_marketing", label: "Consent", render: x => x.do_not_contact ? <Badge v="rejected">DNC</Badge> : x.consent_marketing ? "Yes" : <Badge v="at_risk">No</Badge> },
        ]} />}
      </Card>
    </>
  );
}
