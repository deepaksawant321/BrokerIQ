"use client";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useState } from "react";
import { Btn, Card, KindBadge, PageHeader, State } from "@/components/ui";
import { api, Row, session } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Predictions() {
  const { data: models, loading, error, reload } = useApi<Row[]>("/ai/models");
  const { data: dormant } = useApi<Row>("/dormant?limit=500");
  const [busy, setBusy] = useState(false); const [msg, setMsg] = useState("");
  const m = models?.find(x => x.module === "customer_activation" && x.is_active);
  const bins = Array.from({ length: 10 }, (_, i) => ({ bin: `${i * 10}–${i * 10 + 10}%`, n: 0 }));
  (dormant?.items || []).forEach((x: Row) => { bins[Math.min(9, Math.floor(x.reactivation_prob * 10))].n++; });
  const canRun = session.user?.permissions.includes("activation.run");
  async function retrain() {
    setBusy(true); setMsg("");
    try { const r = await api<Row>("/activation/run", { method: "POST" }); setMsg(`Retrained ${r.model_version}: scored ${r.scored} customers.`); reload(); } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <>
      <PageHeader title="AI Predictions" sub="Reactivation propensity: who is likely to trade again within the horizon" right={canRun && <Btn disabled={busy} onClick={retrain}>{busy ? "Training…" : "Re-run segmentation & model"}</Btn>} />
      {msg && <div className="mb-3 rounded-lg bg-teal-50 p-2 text-sm text-teal-900">{msg}</div>}
      <State loading={loading} error={error} />
      {m && (
        <div className="grid gap-4 lg:grid-cols-3">
          <Card title="Active model" right={<KindBadge kind="actual" />}>
            <dl className="space-y-1 text-sm">
              <div className="flex justify-between"><dt className="text-slate-500">Version</dt><dd className="num">{m.version}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">Algorithm</dt><dd>{m.algorithm}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">ROC-AUC (temporal holdout)</dt><dd className="num font-semibold">{m.metrics.roc_auc}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">PR-AUC</dt><dd className="num">{m.metrics.pr_auc}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">Top-decile lift</dt><dd className="num">{m.metrics.lift_top_decile}×</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">Baseline (logistic) AUC</dt><dd className="num">{m.metrics.baseline_roc_auc}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">Validation snapshot</dt><dd className="num">{m.metrics.val_snapshot}</dd></div>
            </dl>
            <p className="mt-3 rounded-lg bg-amber-50 p-2 text-xs text-amber-900">{m.metrics.data_origin}. Horizon {m.metrics.horizon_days}d · dormancy ≥ {m.metrics.dormant_days}d.</p>
          </Card>
          <Card title="Distribution of predicted reactivation probability" right={<KindBadge kind="predicted" />} className="lg:col-span-2">
            <div className="h-64"><ResponsiveContainer><BarChart data={bins}><CartesianGrid strokeDasharray="3 3" stroke="#e6ebf2" /><XAxis dataKey="bin" fontSize={11} /><YAxis fontSize={11} /><Tooltip /><Bar dataKey="n" fill="#0fa3a3" name="Customers" /></BarChart></ResponsiveContainer></div>
            <p className="mt-2 text-xs text-slate-500">Leakage controls: features use data ≤ snapshot date; label = trade in the following window; time-based split with embargo; only already-dormant customers are modelled.</p>
          </Card>
        </div>)}
    </>
  );
}
