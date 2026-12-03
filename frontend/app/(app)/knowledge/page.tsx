"use client";
import { useState } from "react";
import { Badge, Btn, Card, PageHeader, State } from "@/components/ui";
import { api, Row, session } from "@/lib/api";
import { useApi } from "@/lib/hooks";

export default function Knowledge() {
  const { data, loading, error, reload } = useApi<Row[]>("/knowledge");
  const canManage = session.user?.permissions.includes("knowledge.manage");
  const [f, setF] = useState({ title: "", category: "policy", body: "" }); const [msg, setMsg] = useState("");
  async function add() { try { await api("/knowledge", { body: f }); setF({ title: "", category: "policy", body: "" }); setMsg("Saved as unapproved — it will not be used by the assistant until approved."); reload(); } catch (e) { setMsg((e as Error).message); } }
  async function approve(id: number) { await api(`/knowledge/${id}/approve`, { method: "POST" }); reload(); }
  return (
    <>
      <PageHeader title="Knowledge Base" sub="Only approved documents are retrievable by the Advisor Assistant." />
      {msg && <div role="status" className="mb-3 rounded-lg bg-teal-50 p-2 text-sm text-teal-900">{msg}</div>}
      <State loading={loading} error={error} />
      <div className="grid gap-4 md:grid-cols-2">
        {data?.map(d => (
          <Card key={d.id} title={d.title} right={<div className="flex items-center gap-2"><span className="text-xs text-slate-500">{d.category} · v{d.version}</span><Badge v={d.is_approved ? "approved" : "draft"} />{canManage && !d.is_approved && <Btn onClick={() => approve(d.id)}>Approve</Btn>}</div>}>
            <p className="whitespace-pre-wrap text-sm text-slate-700">{d.body}</p>
          </Card>))}
      </div>
      {canManage && (
        <Card title="Add document" className="mt-4"><div className="space-y-2 text-sm">
          <input placeholder="Title" value={f.title} onChange={e => setF({ ...f, title: e.target.value })} className="w-full rounded-lg border border-slate-300 px-2 py-1.5" />
          <textarea placeholder="Body" rows={5} value={f.body} onChange={e => setF({ ...f, body: e.target.value })} className="w-full rounded-lg border border-slate-300 px-2 py-1.5" />
          <Btn disabled={!f.title || !f.body} onClick={add}>Save (unapproved)</Btn></div></Card>)}
    </>
  );
}
