"use client";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, KindBadge, PageHeader, State, inr } from "@/components/ui";
import { Row } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Analytics() {
  const { data: t, loading, error } = useApi<Row[]>("/dashboard/trends");
  const { data: seg } = useApi<Row[]>("/segments/summary");
  const byRfm = Object.values((seg || []).reduce((a: Row, s) => { a[s.rfm_segment] ??= { name: s.rfm_segment, customers: 0 }; a[s.rfm_segment].customers += s.customers; return a; }, {}));
  return (
    <>
      <PageHeader title="Business Analytics" sub="Trading activity and segment value from recorded transactions. Power BI dashboards use the same star schema (see powerbi/)." />
      <State loading={loading} error={error} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Monthly brokerage (₹)" right={<KindBadge kind="actual" />}><div className="h-72"><ResponsiveContainer><AreaChart data={t || []}><CartesianGrid strokeDasharray="3 3" stroke="#e6ebf2" /><XAxis dataKey="month" fontSize={11} /><YAxis fontSize={11} tickFormatter={v => `${Math.round(v / 1000)}k`} /><Tooltip formatter={(v) => inr(Number(v))} />
          <Area dataKey="brokerage" stroke="#0fa3a3" fill="#d5f1f1" name="Brokerage" /></AreaChart></ResponsiveContainer></div></Card>
        <Card title="Customers by RFM segment" right={<KindBadge kind="actual" />}><div className="h-72"><ResponsiveContainer><BarChart data={byRfm} layout="vertical"><CartesianGrid strokeDasharray="3 3" stroke="#e6ebf2" /><XAxis type="number" fontSize={11} /><YAxis type="category" dataKey="name" width={110} fontSize={11} /><Tooltip /><Legend />
          <Bar dataKey="customers" fill="#12304f" name="Customers" /></BarChart></ResponsiveContainer></div></Card>
      </div>
    </>
  );
}
