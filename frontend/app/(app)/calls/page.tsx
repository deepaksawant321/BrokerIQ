"use client";
import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import { Badge, Btn, Card, DataTable, PageHeader, State, ts } from "@/components/ui";
import { api, Row, session } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Calls() {
  const r = useRouter();
  const { data, loading, error, reload } = useApi<Row[]>("/calls");
  const canUpload = session.user?.permissions.includes("calls.upload");
  const [cust, setCust] = useState(""); const [adv, setAdv] = useState(session.user?.advisor_id?.toString() || "");
  const [consent, setConsent] = useState(false); const [file, setFile] = useState<File | null>(null);
  const [scn, setScn] = useState(""); const [msg, setMsg] = useState(""); const [busy, setBusy] = useState(false);

  async function upload(e: FormEvent) {
    e.preventDefault(); if (!file) return; setBusy(true); setMsg("");
    const fd = new FormData(); fd.append("customer_id", cust); fd.append("advisor_id", adv); fd.append("consent_verified", String(consent)); fd.append("file", file);
    if (scn) fd.append("scenario", scn);
    try {
      let x = await api<Row>("/calls/upload", { form: fd });
      if (x.queued) {  // async mode: the server queued a job; poll it until the worker finishes
        setMsg(`Call #${x.call_id} queued for analysis (job ${x.job_id})…`); reload();
        for (let i = 0; i < 90; i++) {
          await new Promise(res => setTimeout(res, 2000));
          const j = await api<Row>(`/jobs/${x.job_id}`);
          if (j.status === "succeeded") { x = { call_id: x.call_id, ...j.result, is_mock: x.is_mock }; break; }
          if (j.status === "failed") throw new Error(`Analysis failed: ${j.error ?? "unknown error"}`);
          if (i === 89) throw new Error(`Call #${x.call_id} is still queued - the background worker may not be running.`);
        }
      }
      setMsg(`Call #${x.call_id} analysed: ${x.alerts} potential risk flag(s), overall risk ${x.risk}${x.is_mock ? " (mock STT/LLM)" : ""}.`); reload();
    }
    catch (er) { setMsg((er as Error).message); } finally { setBusy(false); }
  }
  return (
    <>
      <PageHeader title="AI Call Monitoring" sub="Speech analytics and compliance screening. Outputs are potential risks for human review — never confirmed violations." />
      {canUpload && (
        <Card title="Upload a call recording" className="mb-4">
          <form onSubmit={upload} className="grid items-end gap-3 text-sm md:grid-cols-6">
            <label>Customer ID<input required type="number" value={cust} onChange={e => setCust(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2 py-1.5" /></label>
            <label>Advisor ID<input required type="number" value={adv} onChange={e => setAdv(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2 py-1.5" /></label>
            <label>Audio (wav/mp3/m4a, ≤25MB)<input required type="file" accept=".wav,.mp3,.m4a,.ogg,.flac" onChange={e => setFile(e.target.files?.[0] || null)} className="w-full text-xs" /></label>
            <label>Mock scenario (mock STT only)<select value={scn} onChange={e => setScn(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2 py-1.5">
              <option value="">auto</option>{["clean_winback", "mis_selling", "pressure_and_insider", "no_disclosure", "polite_service", "aggressive_tone"].map(s => <option key={s}>{s}</option>)}</select></label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} /> Customer recording consent verified</label>
            <Btn type="submit" disabled={busy || !file}>{busy ? "Processing…" : "Upload & analyse"}</Btn>
          </form>
          {msg && <div role="status" className="mt-3 rounded-lg bg-teal-50 p-2 text-sm text-teal-900">{msg}</div>}
        </Card>)}
      <Card title="Analysed calls"><State loading={loading} error={error} />
        {data && <DataTable onRow={x => r.push(`/calls/${x.id}`)} rows={data} cols={[
          { key: "id", label: "Call" }, { key: "started_at", label: "When", render: x => ts(x.started_at) },
          { key: "customer_id", label: "Customer" }, { key: "advisor_id", label: "Advisor" }, { key: "duration_sec", label: "Sec", align: "right" },
          { key: "overall_risk", label: "Risk", render: x => x.overall_risk ? <Badge v={x.overall_risk} /> : "—" },
          { key: "alerts", label: "Flags", align: "right" }, { key: "quality_score", label: "Quality", align: "right" },
          { key: "sentiment", label: "Sentiment" }, { key: "is_mock", label: "AI", render: x => x.is_mock ? <Badge v="draft">mock</Badge> : <Badge v="approved">live</Badge> },
        ]} />}
      </Card>
    </>
  );
}
