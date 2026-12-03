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
  const [sendMsg, setSendMsg] = useState<Record<number, string>>({});
  async function send(id: number) {
    try { const r = await api<Row>(`/advisor/recommendations/${id}/send`, { body: {} }); setSendMsg(m => ({ ...m, [id]: r.status === "simulated" ? "Simulated - no message was delivered (mock provider)" : "Sent" })); }
    catch (x) { setSendMsg(m => ({ ...m, [id]: (x as Error).message })); }
    reload();
  }

  // Meeting summary: generate a draft from the advisor's notes, let them edit it, then approve (files it) or reject.
  const [mCid, setMCid] = useState(""); const [mChannel, setMChannel] = useState("meeting"); const [mNotes, setMNotes] = useState("");
  const [ms, setMs] = useState<Row | null>(null); const [msText, setMsText] = useState(""); const [mBusy, setMBusy] = useState(false); const [mErr, setMErr] = useState("");
  const canSummarise = Number(mCid) > 0 && mNotes.trim().length >= 20 && !mBusy;
  async function summarise(e: FormEvent) {
    e.preventDefault(); setMBusy(true); setMErr(""); setMs(null);
    try {
      const r = await api<Row>(`/advisor/customer/${Number(mCid)}/meeting-summary`, { body: { notes: mNotes, channel: mChannel } });
      setMs(r); setMsText(r.content);
    } catch (x) { setMErr((x as Error).message); } finally { setMBusy(false); }
  }
  async function decideSummary(approve: boolean) {
    if (!ms) return;
    setMErr("");
    try {
      await api(`/advisor/recommendations/${ms.recommendation_id}/decision`, { body: { approve, edited_content: approve ? msText : undefined } });
      setMs(null); setMsText(""); if (approve) setMNotes(""); reload();
    } catch (x) { setMErr((x as Error).message); }
  }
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
      <Card title="Meeting summary" className="mt-4">
        <p className="mb-3 text-xs text-slate-500">Paste your notes from a customer meeting. Key points, action items and concerns are extracted from your notes only. The result is a draft: approving it files it to the customer&apos;s interaction history. Nothing is sent to the customer.</p>
        <form onSubmit={summarise} className="grid gap-2 sm:grid-cols-[9rem_10rem_1fr]">
          <input type="number" min={1} value={mCid} onChange={e => setMCid(e.target.value)} placeholder="Customer ID" aria-label="Customer ID" className="rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          <select value={mChannel} onChange={e => setMChannel(e.target.value)} aria-label="Channel" className="rounded-lg border border-slate-300 px-3 py-2 text-sm">
            {["meeting", "call", "email", "chat"].map(c => <option key={c} value={c}>{c}</option>)}
          </select>
          <span className="self-center text-xs text-slate-500">{mNotes.trim().length}/8000 characters (minimum 20)</span>
          <textarea value={mNotes} onChange={e => setMNotes(e.target.value)} maxLength={8000} rows={5} aria-label="Meeting notes" placeholder="Your notes from the meeting…" className="rounded-lg border border-slate-300 px-3 py-2 text-sm sm:col-span-3" />
          <div className="sm:col-span-3"><Btn type="submit" disabled={!canSummarise}>{mBusy ? "Summarising…" : "Summarise"}</Btn></div>
        </form>
        {mErr && <div role="alert" className="mt-3 rounded-lg bg-red-50 p-2 text-sm text-red-700">{mErr}</div>}
        {ms && (
          <div className="mt-3 rounded-lg border border-teal-200 bg-teal-50/50 p-3 text-sm">
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <Badge v="draft" />
              {ms.is_mock && <span className="text-[11px] font-semibold uppercase text-amber-700">Mock AI output</span>}
              {ms.output_blocked && <span className="text-[11px] font-semibold uppercase text-red-700">Output filtered</span>}
            </div>
            {ms.flags?.length > 0 && (
              <div className="mb-3 rounded-lg border border-amber-300 bg-amber-50 p-2 text-xs text-amber-900">
                <b>Potential risks in your notes - review before filing (not findings):</b>
                <ul className="mt-1 list-disc pl-5">{ms.flags.map((f: Row, i: number) => <li key={i}>{f.category.replace(/_/g, " ")} ({f.severity}): &ldquo;{f.excerpt}&rdquo;</li>)}</ul>
              </div>)}
            <label className="text-xs text-slate-500" htmlFor="ms-text">Edit if needed, then approve to file it to the customer record</label>
            <textarea id="ms-text" value={msText} onChange={e => setMsText(e.target.value)} rows={12} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm" />
            <div className="mt-2 flex gap-2"><Btn onClick={() => decideSummary(true)} disabled={!msText.trim()}>Approve &amp; file to customer record</Btn><Btn variant="ghost" onClick={() => decideSummary(false)}>Reject</Btn></div>
          </div>)}
      </Card>
      <Card title="Drafts & recommendations awaiting your decision" className="mt-4">
        {!recs ? <State loading /> : recs.length === 0 ? <State empty /> : (
          <ul className="divide-y divide-slate-100">{recs.map(r => (
            <li key={r.id} className="py-3 text-sm">
              <div className="flex items-center gap-2"><Badge v={r.approval_status} /><span className="text-xs text-slate-500">{r.kind.replace(/_/g, " ")} · customer {r.customer_id}{r.is_mock ? " · mock" : ""}</span></div>
              <p className="mt-1 whitespace-pre-wrap">{r.content}</p>
              {r.approval_status === "approved" && r.kind === "follow_up_draft" && <div className="mt-2 flex items-center gap-2"><Btn onClick={() => send(r.id)}>Send to customer</Btn><span className="text-xs text-slate-500">{sendMsg[r.id] ?? "Consent and channel preference are re-checked when you send."}</span></div>}
              {r.approval_status === "draft" && (r.kind === "follow_up_draft" || r.kind === "meeting_summary") && <div className="mt-2 flex gap-2"><Btn onClick={() => decide(r.id, true)}>Approve</Btn><Btn variant="ghost" onClick={() => decide(r.id, false)}>Reject</Btn><span className="self-center text-xs text-slate-500">{r.kind === "meeting_summary" ? "Approving files this summary to the customer's interaction history; nothing is sent." : "Approval is recorded; delivery integration is pending."}</span></div>}
            </li>))}</ul>)}
      </Card>
    </>
  );
}
