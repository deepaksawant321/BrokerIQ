"use client";
import { useState } from "react";
import { Badge, Btn, Card, DataTable, KindBadge, PageHeader, State, inr } from "@/components/ui";
import { api, Row, session } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Campaigns() {
  const { data, loading, error, reload } = useApi<Row[]>("/campaigns");
  const [sel, setSel] = useState<Row | null>(null); const [res, setRes] = useState<Row | null>(null);
  const [f, setF] = useState({ name: "", channel: "call", offer: "", cost_per_contact: 45, fixed_cost: 5000, min_prob: 0.1, max_targets: 150 });
  const [msg, setMsg] = useState("");
  const canManage = session.user?.permissions.includes("campaigns.manage");
  async function pick(c: Row) { setSel(c); setRes(null); try { setRes(await api<Row>(`/campaigns/${c.id}/results`)); } catch (e) { setMsg((e as Error).message); } }
  async function create() { setMsg(""); try { const r = await api<Row>("/campaigns", { body: f }); setMsg(`Created campaign #${r.id} with ${r.targets} targets (consent-filtered, holdout reserved).`); reload(); } catch (e) { setMsg((e as Error).message); } }
  async function launch(id: number) { setMsg(""); try { await api(`/campaigns/${id}/launch`, { method: "POST" }); reload(); } catch (e) { setMsg((e as Error).message); } }
  return (
    <>
      <PageHeader title="Campaign Management" sub="Targets are the highest-priority consented dormant customers; a random holdout measures true incremental impact." />
      {msg && <div role="status" className="mb-3 rounded-lg bg-teal-50 p-2 text-sm text-teal-900">{msg}</div>}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Campaigns" className="lg:col-span-2"><State loading={loading} error={error} />
          {data && <DataTable rows={data} onRow={pick} cols={[{ key: "id", label: "#" }, { key: "name", label: "Name" }, { key: "channel", label: "Channel" }, { key: "status", label: "Status", render: x => <Badge v={x.status} /> },
            { key: "targets", label: "Targets", align: "right" }, { key: "start_date", label: "Start" },
            { key: "a", label: "", render: x => x.status === "draft" && canManage ? <Btn onClick={() => launch(x.id)}>Launch</Btn> : null }]} />}
        </Card>
        {canManage && (
          <Card title="New campaign">
            <div className="space-y-2 text-sm">
              <input placeholder="Name" className="w-full rounded-lg border border-slate-300 px-2 py-1.5" value={f.name} onChange={e => setF({ ...f, name: e.target.value })} />
              <select className="w-full rounded-lg border border-slate-300 px-2 py-1.5" value={f.channel} onChange={e => setF({ ...f, channel: e.target.value })}><option>call</option><option>whatsapp</option><option>email</option><option>sms</option></select>
              <input placeholder="Offer / play" className="w-full rounded-lg border border-slate-300 px-2 py-1.5" value={f.offer} onChange={e => setF({ ...f, offer: e.target.value })} />
              <div className="grid grid-cols-2 gap-2">
                <label>Cost/contact ₹<input type="number" className="w-full rounded-lg border border-slate-300 px-2 py-1" value={f.cost_per_contact} onChange={e => setF({ ...f, cost_per_contact: +e.target.value })} /></label>
                <label>Fixed cost ₹<input type="number" className="w-full rounded-lg border border-slate-300 px-2 py-1" value={f.fixed_cost} onChange={e => setF({ ...f, fixed_cost: +e.target.value })} /></label>
                <label>Min prob<input type="number" step="0.05" className="w-full rounded-lg border border-slate-300 px-2 py-1" value={f.min_prob} onChange={e => setF({ ...f, min_prob: +e.target.value })} /></label>
                <label>Max targets<input type="number" className="w-full rounded-lg border border-slate-300 px-2 py-1" value={f.max_targets} onChange={e => setF({ ...f, max_targets: +e.target.value })} /></label>
              </div>
              <Btn disabled={!f.name} onClick={create}>Create draft</Btn>
            </div>
          </Card>)}
      </div>
      {sel && res && (
        <Card title={`Results — ${sel.name}`} right={<KindBadge kind={res.value_kind} />} className="mt-4">
          <div className="grid gap-3 text-sm sm:grid-cols-3 lg:grid-cols-6">
            {[["Treated", res.treated], ["Control (holdout)", res.control], ["Treated conversion", `${(res.treated_reactivation_rate * 100).toFixed(1)}%`], ["Control conversion", `${(res.control_reactivation_rate * 100).toFixed(1)}%`],
              ["Uplift", `${res.uplift_pp} pp`], ["ROI", res.roi ?? "—"], ["Incremental brokerage", inr(res.incremental_brokerage)], ["Cost", inr(res.cost)]].map(([k, v]) => <div key={String(k)}><div className="text-xs text-slate-500">{k}</div><div className="num text-lg font-semibold">{String(v)}</div></div>)}
          </div>
          {res.caveat && <p className="mt-3 rounded-lg bg-amber-50 p-2 text-xs text-amber-900">{res.caveat}</p>}
        </Card>)}
    </>
  );
}
