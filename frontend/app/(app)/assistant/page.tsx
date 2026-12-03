"use client";
import { FormEvent, useState } from "react";
import Link from "next/link";
import { Badge, Btn, Card, PageHeader, State } from "@/components/ui";
import { api, Row } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Assistant() {
  const [q, setQ] = useState(""); const [ans, setAns] = useState<Row | null>(null); const [busy, setBusy] = useState(false); const [err, setErr] = useState("");
  const { data: recs, reload } = useApi<Row[]>("/advisor/recommendations");
  const { data: cust } = useApi<Row>("/dormant?limit=8");
  async function ask(e: FormEvent) {
    e.preventDefault(); setBusy(true); setErr(""); setAns(null);
    try { setAns(await api<Row>("/advisor/query", { body: { question: q } })); } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  }
  async function decide(id: number, approve: boolean) { await api(`/advisor/recommendations/${id}/decision`, { body: { approve } }); reload(); }
  return (
    <>
      <PageHeader title="Advisor Assistant" sub="Answers come only from approved company knowledge. No security-specific advice, return promises or trade execution." />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Ask the approved knowledge base" className="lg:col-span-2">
          <form onSubmit={ask} className="flex gap-2"><input value={q} onChange={e => setQ(e.target.value)} placeholder="e.g. What risk disclosure is required on a customer call?" className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm" /><Btn type="submit" disabled={busy || !q.trim()}>{busy ? "…" : "Ask"}</Btn></form>
          {err && <div role="alert" className="mt-3 rounded-lg bg-red-50 p-2 text-sm text-red-700">{err}</div>}
          {ans && (
            <div className={`mt-3 rounded-lg border p-3 text-sm ${ans.refused ? "border-amber-300 bg-amber-50" : "border-teal-200 bg-teal-50/50"}`}>
              {ans.is_mock && <div className="mb-1 text-[11px] font-semibold uppercase text-amber-700">Mock AI output</div>}
              <p className="whitespace-pre-wrap">{ans.answer}</p>
              {ans.sources?.length > 0 && <p className="mt-2 text-xs text-slate-500">Sources: {ans.sources.map((s: Row) => `${s.title} (${s.score})`).join(" · ")}</p>}
            </div>)}
        </Card>
        <Card title="Top priority customers"><ul className="space-y-1 text-sm">{cust?.items?.map((c: Row) => <li key={c.id}><Link className="text-teal-600 hover:underline" href={`/customers/${c.id}`}>{c.client_code}</Link> <span className="text-xs text-slate-500">prob {(c.reactivation_prob * 100).toFixed(0)}% · {c.rfm_segment}</span></li>)}</ul></Card>
      </div>
      <Card title="Drafts & recommendations awaiting your decision" className="mt-4">
        {!recs ? <State loading /> : recs.length === 0 ? <State empty /> : (
          <ul className="divide-y divide-slate-100">{recs.map(r => (
            <li key={r.id} className="py-3 text-sm">
              <div className="flex items-center gap-2"><Badge v={r.approval_status} /><span className="text-xs text-slate-500">{r.kind.replace(/_/g, " ")} · customer {r.customer_id}{r.is_mock ? " · mock" : ""}</span></div>
              <p className="mt-1 whitespace-pre-wrap">{r.content}</p>
              {r.approval_status === "draft" && r.kind === "follow_up_draft" && <div className="mt-2 flex gap-2"><Btn onClick={() => decide(r.id, true)}>Approve</Btn><Btn variant="ghost" onClick={() => decide(r.id, false)}>Reject</Btn><span className="self-center text-xs text-slate-500">Approval is recorded; delivery integration is pending.</span></div>}
            </li>))}</ul>)}
      </Card>
    </>
  );
}
