"use client";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Badge, Btn, Card, KindBadge, PageHeader, State, inr, pct, ts } from "@/components/ui";
import { api, Row, session } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Customer360() {
  const { id } = useParams<{ id: string }>();
  const { data: c, error: e1 } = useApi<Row>(`/customers/${id}`);
  const { data: p, loading, error, reload } = useApi<Row>(`/advisor/customer/${id}/360`);
  const [out, setOut] = useState<Row | null>(null); const [msg, setMsg] = useState(""); const [busy, setBusy] = useState(false);

  async function run(path: string) {
    setBusy(true); setMsg(""); setOut(null);
    try { setOut(await api<Row>(path, { body: {} })); reload(); } catch (x) { setMsg((x as Error).message); } finally { setBusy(false); }
  }
  async function decide(approve: boolean) {
    if (!out?.recommendation_id) return;
    await api(`/advisor/recommendations/${out.recommendation_id}/decision`, { body: { approve } });
    setMsg(approve ? "Approved. (Delivery integration is pending — nothing has been sent.)" : "Rejected."); setOut(null);
  }
  if (loading || error || !p) return <State loading={loading} error={error || e1} />;
  const pr = p.prediction;
  return (
    <>
      <PageHeader title={`Customer 360 — ${p.client_code}`} sub={c ? `${c.full_name} · ${c.city} · ${c.age_band} · ${c.risk_profile}` : ""} right={<Badge v={p.status} />} />
      <div className="mb-4 grid gap-3 md:grid-cols-4">
        <Card><div className="text-xs text-slate-500">Last trade</div><div className="num text-lg font-semibold">{p.days_since_last_trade ?? "—"} days ago</div></Card>
        <Card><div className="text-xs text-slate-500">12m brokerage</div><div className="num text-lg font-semibold">{inr(p.trading_12m.brokerage)}</div><div className="text-xs text-slate-500">{p.trading_12m.trades} trades</div></Card>
        <Card><div className="flex items-center justify-between text-xs text-slate-500">Reactivation probability <KindBadge kind="predicted" /></div><div className="num text-lg font-semibold">{pr ? pct(pr.reactivation_prob) : "—"}</div><div className="text-xs text-slate-500">priority {pr?.priority ?? "—"}</div></Card>
        <Card><div className="text-xs text-slate-500">Engagement (90d)</div><div className="num text-lg font-semibold">{p.engagement_90d}</div><div className="text-xs text-slate-500">app / research touches</div></Card>
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Activity & dormancy explanation" className="lg:col-span-2">
          <p className="text-sm leading-relaxed text-slate-700">{p.dormancy_explanation}</p>
          {pr && <div className="mt-3 flex flex-wrap gap-2">{Object.entries(pr.factors as Row).map(([k, v]) => <span key={k} className={`rounded-full px-2 py-0.5 text-xs ${(v as number) > 0 ? "bg-emerald-100 text-emerald-800" : "bg-red-100 text-red-800"}`}>{k.replace(/_/g, " ")} {(v as number) > 0 ? "▲" : "▼"}</span>)}</div>}
          {session.user?.permissions.includes("advisor.use") && <div className="mt-4 flex flex-wrap gap-2">
            <Btn disabled={busy} onClick={() => run(`/advisor/customer/${id}/suggestions`)}>Suggest engagement</Btn>
            <Btn disabled={busy} variant="ghost" onClick={() => run(`/advisor/customer/${id}/follow-up-draft`)}>Draft follow-up</Btn>
          </div>}
          {msg && <div role="status" className="mt-3 rounded-lg bg-amber-50 p-2 text-sm text-amber-900">{msg}</div>}
          {out && (
            <div className="mt-3 rounded-lg border border-teal-200 bg-teal-50/50 p-3 text-sm">
              {out.is_mock && <div className="mb-1 text-[11px] font-semibold uppercase text-amber-700">Mock AI output</div>}
              <p className="whitespace-pre-wrap">{out.suggestions || out.draft}</p>
              {out.sources?.length > 0 && <p className="mt-1 text-xs text-slate-500">Sources: {out.sources.map((s: Row) => s.title).join(", ")}</p>}
              {out.recommendation_id && <div className="mt-2 flex items-center gap-2"><span className="text-xs text-slate-500">Draft — advisor approval required before sending.</span><Btn onClick={() => decide(true)}>Approve</Btn><Btn variant="ghost" onClick={() => decide(false)}>Reject</Btn></div>}
            </div>)}
        </Card>
        <Card title="Consent & preferences">
          <ul className="space-y-1 text-sm"><li>Marketing consent: <b>{p.consent.marketing ? "Yes" : "No"}</b></li><li>Call recording consent: <b>{p.consent.recording ? "Yes" : "No"}</b></li>
            <li>Do not contact: <b>{p.consent.do_not_contact ? "Yes" : "No"}</b></li><li>Preferred channel: <b>{p.consent.preferred_channel}</b></li>
            {p.segment && <li>RFM: <b>{p.segment.rfm}</b> (R{p.segment.r}/F{p.segment.f}/M{p.segment.m})</li>}</ul>
        </Card>
        <Card title="Interaction history" className="lg:col-span-2">
          {p.interactions.length === 0 ? <State empty /> : <ul className="divide-y divide-slate-100 text-sm">{p.interactions.map((i: Row, k: number) => <li key={k} className="py-2"><span className="text-xs text-slate-500">{ts(i.at)} · {i.channel}</span><div className="whitespace-pre-wrap">{i.summary}</div></li>)}</ul>}
        </Card>
        <Card title="Recent calls">{p.calls.length === 0 ? <State empty /> : <ul className="space-y-1 text-sm">{p.calls.map((x: Row) => <li key={x.id}><a className="text-teal-600 hover:underline" href={`/calls/${x.id}`}>Call #{x.id}</a> <Badge v={x.status} /></li>)}</ul>}</Card>
      </div>
    </>
  );
}
