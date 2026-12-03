"use client";
import { useState } from "react";
import { Badge, Btn, Card, DataTable, PageHeader, State } from "@/components/ui";
import { api, Row } from "@/lib/api";
import { useApi } from "@/lib/hooks";

const ROLES = ["Super Admin", "Business Head", "Sales Manager", "Relationship Manager", "Compliance Officer", "Data Analyst", "Management Viewer"];
export default function Users() {
  const { data, loading, error, reload } = useApi<Row[]>("/users");
  const [f, setF] = useState({ email: "", full_name: "", password: "", role: ROLES[3], advisor_id: "" }); const [msg, setMsg] = useState("");
  async function add() { setMsg(""); try { await api("/users", { body: { ...f, advisor_id: f.advisor_id ? +f.advisor_id : null } }); setF({ ...f, email: "", full_name: "", password: "" }); setMsg("User created."); reload(); } catch (e) { setMsg((e as Error).message); } }
  async function toggle(u: Row) { setMsg(""); try { await api(`/users/${u.id}/active?active=${!u.is_active}`, { method: "PATCH" }); reload(); } catch (e) { setMsg((e as Error).message); } }
  return (
    <>
      <PageHeader title="User Management" sub="Role-based access. All changes are written to the audit log." />
      {msg && <div role="status" className="mb-3 rounded-lg bg-teal-50 p-2 text-sm text-teal-900">{msg}</div>}
      <Card title="Users" className="mb-4"><State loading={loading} error={error} />{data && <DataTable rows={data} cols={[{ key: "email", label: "Email" }, { key: "full_name", label: "Name" }, { key: "role", label: "Role" }, { key: "advisor_id", label: "Advisor" },
        { key: "is_active", label: "Status", render: u => <Badge v={u.is_active ? "active" : "rejected"}>{u.is_active ? "active" : "disabled"}</Badge> }, { key: "a", label: "", render: u => <Btn variant="ghost" onClick={() => toggle(u)}>{u.is_active ? "Disable" : "Enable"}</Btn> }]} />}</Card>
      <Card title="Add user"><div className="grid gap-2 text-sm md:grid-cols-6">
        <input placeholder="Email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} className="rounded-lg border border-slate-300 px-2 py-1.5" />
        <input placeholder="Full name" value={f.full_name} onChange={e => setF({ ...f, full_name: e.target.value })} className="rounded-lg border border-slate-300 px-2 py-1.5" />
        <input type="password" placeholder="Password (12+ chars)" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} className="rounded-lg border border-slate-300 px-2 py-1.5" autoComplete="new-password" />
        <select value={f.role} onChange={e => setF({ ...f, role: e.target.value })} className="rounded-lg border border-slate-300 px-2 py-1.5">{ROLES.map(r => <option key={r}>{r}</option>)}</select>
        <input placeholder="Advisor ID (RM)" value={f.advisor_id} onChange={e => setF({ ...f, advisor_id: e.target.value })} className="rounded-lg border border-slate-300 px-2 py-1.5" />
        <Btn disabled={!f.email || !f.full_name || f.password.length < 12} onClick={add}>Create</Btn></div></Card>
    </>
  );
}
