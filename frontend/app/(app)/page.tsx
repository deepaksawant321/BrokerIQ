"use client";
import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, Kpi, PageHeader, State, inr } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import type { Row } from "@/lib/api";

const PIE = ["#0fa3a3", "#12304f", "#e0a82e", "#c0504d", "#6b7fd7", "#7aa6c2", "#8c6d9f"];
const M = (m: Row) => m;

export default function Dashboard() {
  const { data: d, loading, error } = useApi<Row>("/dashboard/executive");
  const { data: trend } = useApi<Row[]>("/dashboard/trends");
  if (loading || error || !d) return <State loading={loading} error={error} />;
  const c = d.customers, k = d.calls, a = d.advisors, b = d.business;
  const dist = Object.entries(k.risk_distribution.value as Row).map(([name, value]) => ({ name: name.replace(/_/g, " "), value }));
  return (
    <>
      <PageHeader title="Executive Dashboard" sub="Customer, call and advisor intelligence with business impact" />
      {d.banner && <div className="mb-4 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">{d.banner} Badges: <b>ACTUAL</b> = recorded rows · <b>PREDICTED</b> = model output · <b>SIMULATED</b> = derived from synthetic data.</div>}

      <h2 className="mb-2 text-xs font-semibold uppercase tracking-widest text-slate-500">Customer Intelligence</h2>
      <div className="mb-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        <Kpi label="Total customers" value={c.total_customers.value.toLocaleString()} kind={c.total_customers.kind} />
        <Kpi label="Dormant" value={c.dormant.value.toLocaleString()} kind={c.dormant.kind} />
        <Kpi label="At risk" value={c.at_risk.value.toLocaleString()} kind={c.at_risk.kind} />
        <Kpi label="Reactivation potential" value={inr(c.reactivation_potential.value)} kind={c.reactivation_potential.kind} hint="prob × CLV proxy" />
        <Kpi label="Reactivated" value={c.reactivated.value} kind={c.reactivated.kind} hint="traded after campaign contact" />
      </div>

      <h2 className="mb-2 text-xs font-semibold uppercase tracking-widest text-slate-500">Call Intelligence</h2>
      <div className="mb-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        <Kpi label="Calls analysed" value={k.calls_analysed.value} kind="actual" />
        <Kpi label="Calls needing review" value={k.calls_requiring_review.value} kind="actual" />
        <Kpi label="Review completion" value={k.review_completion_pct.value ?? "—"} unit={k.review_completion_pct.value != null ? "%" : undefined} kind="actual" />
        <Kpi label="False-positive rate" value={k.false_positive_rate_pct.value ?? "—"} unit={k.false_positive_rate_pct.value != null ? "%" : undefined} kind="actual" hint="of human-reviewed alerts" />
        <Kpi label="Avg call quality" value={k.avg_quality_score.value} kind="actual" hint="checklist score /100" />
      </div>

      <h2 className="mb-2 text-xs font-semibold uppercase tracking-widest text-slate-500">Advisor Intelligence</h2>
      <div className="mb-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Kpi label="Advisors" value={a.total_advisors.value} kind="actual" />
        <Kpi label="Customer interactions" value={a.customer_interactions.value} kind="actual" />
        <Kpi label="AI recommendations" value={a.ai_recommendations.value} kind="actual" />
        <Kpi label="Recommendation approval" value={a.recommendation_approval_rate_pct.value ?? "—"} unit={a.recommendation_approval_rate_pct.value != null ? "%" : undefined} kind="actual" />
      </div>

      <h2 className="mb-2 text-xs font-semibold uppercase tracking-widest text-slate-500">Business Performance (vs holdout control)</h2>
      <div className="mb-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        <Kpi label="Campaign conversion" value={b.campaign_conversion_pct.value ?? "—"} unit="%" kind={b.campaign_conversion_pct.kind} hint={`control ${b.control_conversion_pct.value ?? "—"}%`} />
        <Kpi label="Incremental revenue" value={inr(b.incremental_revenue.value)} kind={b.incremental_revenue.kind} hint="brokerage vs control" />
        <Kpi label="Campaign spend" value={inr(b.campaign_expenditure.value)} kind={b.campaign_expenditure.kind} />
        <Kpi label="Campaign ROI" value={b.campaign_roi.value ?? "—"} unit="×" kind={b.campaign_roi.kind} hint="(incr. − cost) / cost" />
        <Kpi label="Campaigns measured" value={b.campaigns_measured.value} kind="actual" />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Monthly brokerage & active traders (actual)" className="lg:col-span-2">
          <div className="h-72"><ResponsiveContainer><LineChart data={trend || []}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e6ebf2" /><XAxis dataKey="month" fontSize={11} />
            <YAxis yAxisId="l" fontSize={11} tickFormatter={v => `${Math.round(v / 1000)}k`} /><YAxis yAxisId="r" orientation="right" fontSize={11} />
            <Tooltip /><Legend />
            <Line yAxisId="l" type="monotone" dataKey="brokerage" stroke="#0fa3a3" strokeWidth={2} dot={false} name="Brokerage (₹)" />
            <Line yAxisId="r" type="monotone" dataKey="active_traders" stroke="#12304f" strokeWidth={2} dot={false} name="Active traders" />
          </LineChart></ResponsiveContainer></div>
        </Card>
        <Card title="Alert risk categories (potential risks)">
          {dist.length === 0 ? <State empty /> : <div className="h-72"><ResponsiveContainer><PieChart>
            <Pie data={dist} dataKey="value" nameKey="name" innerRadius={50} outerRadius={90}>{dist.map((_, i) => <Cell key={i} fill={PIE[i % PIE.length]} />)}</Pie>
            <Tooltip /><Legend wrapperStyle={{ fontSize: 11 }} /></PieChart></ResponsiveContainer></div>}
        </Card>
      </div>
    </>
  );
}
