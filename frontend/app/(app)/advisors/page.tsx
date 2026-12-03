"use client";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, DataTable, KindBadge, PageHeader, State, pct } from "@/components/ui";
import { Row } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Advisors() {
  const { data, loading, error } = useApi<Row[]>("/advisors/performance");
  return (
    <>
      <PageHeader title="Advisor Performance" sub="Productivity and engagement. Reactivation figures are simulated while the environment uses synthetic data." />
      <State loading={loading} error={error} />
      {data && (<>
        <Card title="Book size vs reactivations" right={<KindBadge kind="simulated" />} className="mb-4"><div className="h-64"><ResponsiveContainer><BarChart data={data}><CartesianGrid strokeDasharray="3 3" stroke="#e6ebf2" /><XAxis dataKey="code" fontSize={11} /><YAxis fontSize={11} /><Tooltip /><Legend />
          <Bar dataKey="book_size" fill="#12304f" name="Book size" /><Bar dataKey="reactivated" fill="#0fa3a3" name="Reactivated" /></BarChart></ResponsiveContainer></div></Card>
        <Card title="Advisors"><DataTable rows={data.map(r => ({ ...r, id: r.advisor_id }))} cols={[
          { key: "code", label: "Code" }, { key: "name", label: "Advisor" }, { key: "branch", label: "Branch" }, { key: "book_size", label: "Book", align: "right" },
          { key: "calls", label: "Calls", align: "right" }, { key: "interactions", label: "Interactions", align: "right" }, { key: "ai_recommendations", label: "AI recs", align: "right" },
          { key: "recs_approved", label: "Approved", align: "right" }, { key: "campaign_contacts", label: "Campaign contacts", align: "right" },
          { key: "reactivation_rate", label: "Reactivation rate", align: "right", render: r => r.reactivation_rate == null ? "—" : pct(r.reactivation_rate) },
          { key: "avg_call_quality", label: "Avg call quality", align: "right" }]} /></Card></>)}
    </>
  );
}
