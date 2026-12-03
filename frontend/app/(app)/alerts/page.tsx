"use client";
import { useState } from "react";
import { Badge, Btn, Card, PageHeader, State } from "@/components/ui";
import { api, Row, session } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Alerts() {
  const [rs, setRs] = useState("pending"); const [sev, setSev] = useState("");
  const { data, loading, error, reload } = useApi<Row[]>(`/alerts?review_status=${rs}${sev ? `&severity=${sev}` : ""}`);
  const { data: stats } = useApi<Row>("/compliance/stats");
  const canReview = session.user?.permissions.includes("compliance.review");
  const [notes, setNotes] = useState<Record<number, string>>({}); const [msg, setMsg] = useState("");
  async function decide(id: number, decision: string) {
    setMsg(""); try { await api(`/alerts/${id}/review`, { body: { decision, notes: notes[id] || "" } }); reload(); } catch (e) { setMsg((e as Error).message); }
  }
  return (
    <>
      <PageHeader title="Compliance Alerts" sub="Each alert is a potential risk raised by approved rules and/or an AI model. A Compliance Officer decides — nothing here is a legal finding." />
      {stats && <div className="mb-4 flex flex-wrap gap-2 text-xs">{Object.entries(stats.by_review_status as Row).map(([k, v]) => <span key={k} className="rounded-full bg-white px-3 py-1 ring-1 ring-slate-200"><Badge v={k} /> <b className="num">{String(v)}</b></span>)}</div>}
      <div className="mb-3 flex gap-2 text-sm">
        <select value={rs} onChange={e => setRs(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1"><option value="pending">Pending review</option><option value="confirmed">Confirmed</option><option value="false_positive">False positive</option><option value="escalated">Escalated</option></select>
        <select value={sev} onChange={e => setSev(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1"><option value="">All severities</option><option>critical</option><option>high</option><option>medium</option><option>low</option></select>
      </div>
      {msg && <div role="alert" className="mb-3 rounded-lg bg-red-50 p-2 text-sm text-red-700">{msg}</div>}
      <State loading={loading} error={error} empty={!!data && data.length === 0} />
      <div className="space-y-3">
        {data?.map(a => (
          <Card key={a.id}>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <b>Alert #{a.id}</b><span className="text-slate-500">· <a className="text-teal-600 hover:underline" href={`/calls/${a.call_id}`}>Call #{a.call_id}</a> · {Math.round(a.call_timestamp_sec)}s · {new Date(a.detected_at).toLocaleString()}</span>
              <Badge v={a.severity} /><span className="rounded bg-slate-100 px-2 py-0.5 text-xs">{a.risk_category.replace(/_/g, " ")}</span><Badge v={a.review_status} />
            </div>
            <blockquote className="mt-2 border-l-4 border-red-300 bg-red-50/50 px-3 py-2 text-sm italic">“{a.excerpt}”</blockquote>
            <p className="mt-2 text-sm text-slate-700">{a.explanation}</p>
            <p className="mt-1 text-xs text-slate-500">Source: <b>{a.detection_source}</b> · Confidence: <b>{a.confidence ?? "n/a (rule match)"}</b> · Validation: <b>{a.validation_status.replace(/_/g, " ")}</b></p>
            {a.reviewer_notes && <p className="mt-1 text-xs text-slate-600">Reviewer notes: {a.reviewer_notes}</p>}
            {canReview && a.review_status === "pending" && (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <input placeholder="Reviewer notes" value={notes[a.id] || ""} onChange={e => setNotes({ ...notes, [a.id]: e.target.value })} className="min-w-64 flex-1 rounded-lg border border-slate-300 px-2 py-1 text-sm" />
                <Btn variant="danger" onClick={() => decide(a.id, "confirmed")}>Confirm</Btn><Btn variant="ghost" onClick={() => decide(a.id, "false_positive")}>False positive</Btn><Btn variant="ghost" onClick={() => decide(a.id, "escalated")}>Escalate</Btn>
              </div>)}
          </Card>))}
      </div>
    </>
  );
}
