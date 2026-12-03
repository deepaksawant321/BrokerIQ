"use client";
import { useState } from "react";
import { Btn, Card, PageHeader, State } from "@/components/ui";
import { api, Row } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Settings() {
  const { data, loading, error, reload } = useApi<Row[]>("/config");
  const [edit, setEdit] = useState<Record<string, string>>({}); const [msg, setMsg] = useState("");
  async function save(k: string) { setMsg(""); try { await api(`/config/${k}`, { method: "PUT", body: { value: edit[k] } }); setMsg(`${k} updated (audited). Re-run the model to apply dormancy changes.`); reload(); } catch (e) { setMsg((e as Error).message); } }
  return (
    <>
      <PageHeader title="System Settings" sub="Configurable business rules. Changes are audited." />
      {msg && <div role="status" className="mb-3 rounded-lg bg-teal-50 p-2 text-sm text-teal-900">{msg}</div>}
      <Card><State loading={loading} error={error} />
        <ul className="divide-y divide-slate-100">{data?.map(c => (
          <li key={c.key} className="flex flex-wrap items-center gap-3 py-3 text-sm"><div className="w-64"><div className="font-medium text-navy-900">{c.key}</div><div className="text-xs text-slate-500">{c.description}</div></div>
            <input value={edit[c.key] ?? c.value} onChange={e => setEdit({ ...edit, [c.key]: e.target.value })} className="w-56 rounded-lg border border-slate-300 px-2 py-1.5" />
            <Btn variant="ghost" disabled={edit[c.key] === undefined || edit[c.key] === c.value} onClick={() => save(c.key)}>Save</Btn></li>))}</ul></Card>
    </>
  );
}
