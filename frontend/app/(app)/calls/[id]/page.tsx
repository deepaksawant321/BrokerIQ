"use client";
import { useParams } from "next/navigation";
import { Badge, Card, PageHeader, State } from "@/components/ui";
import { Row } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function CallDetail() {
  const { id } = useParams<{ id: string }>();
  const { data: c, loading, error } = useApi<Row>(`/calls/${id}`);
  const { data: t, error: terr } = useApi<Row>(`/calls/${id}/transcript`);
  const { data: alerts } = useApi<Row[]>("/alerts?limit=1000");
  if (loading || error || !c) return <State loading={loading} error={error} />;
  const mine = (alerts || []).filter(a => a.call_id === Number(id));
  const flagged = new Set(mine.map(a => a.excerpt));
  const a = c.analysis;
  return (
    <>
      <PageHeader title={`Call #${c.id} — transcription & analysis`} sub={`Customer ${c.customer_id} · Advisor ${c.advisor_id} · retention until ${c.retention_until}`} right={a && <Badge v={a.overall_risk} />} />
      {a && (
        <div className="mb-4 grid gap-4 lg:grid-cols-3">
          <Card title="Summary" className="lg:col-span-2">
            {a.is_mock && <div className="mb-1 text-[11px] font-semibold uppercase text-amber-700">Mock AI output</div>}
            <p className="text-sm">{a.summary}</p><p className="mt-2 text-xs text-slate-500">{a.disclaimer}</p>
          </Card>
          <Card title="Call quality">
            <div className="num text-3xl font-semibold text-navy-900">{a.quality_score}<span className="text-sm text-slate-500">/100</span></div>
            <ul className="mt-2 space-y-0.5 text-xs">{Object.entries(a.detail.quality_checks as Row).map(([k, v]) => <li key={k}>{typeof v === "boolean" ? (v ? "✅" : "⬜") : "•"} {k.replace(/_/g, " ")}{typeof v !== "boolean" ? `: ${v}` : ""}</li>)}</ul>
          </Card>
        </div>)}
      <Card title="Transcript" right={t && <span className="text-xs text-slate-500">{t.provider}{t.is_mock ? " · mock" : ""} · {t.language}</span>}>
        {terr && <State error="Transcripts are restricted to Compliance Officers and Super Admins." />}
        {t && <ol className="space-y-2">{(t.segments as Row[]).map(s => (
          <li key={s.idx} className={`rounded-lg p-2 text-sm ${flagged.has(s.text) ? "bg-red-50 ring-1 ring-red-200" : "bg-slate-50"}`}>
            <span className="num mr-2 text-xs text-slate-400">{Math.floor(s.start / 60)}:{String(Math.floor(s.start % 60)).padStart(2, "0")}</span>
            <b className={s.speaker === "Advisor" ? "text-teal-700" : "text-navy-800"}>{s.speaker}</b>: {s.text}
            {flagged.has(s.text) && <span className="ml-2 text-[11px] font-semibold text-red-700">⚑ potential risk — see alerts</span>}
          </li>))}</ol>}
      </Card>
    </>
  );
}
