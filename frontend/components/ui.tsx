"use client";
import { ReactNode } from "react";
import type { Row } from "@/lib/api";

const KIND: Record<string, string> = {
  actual: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  predicted: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  simulated: "bg-amber-50 text-amber-800 ring-amber-300",
};
export function KindBadge({ kind }: { kind: string }) {
  return <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ring-1 ${KIND[kind] || "bg-slate-100 text-slate-600 ring-slate-200"}`}>{kind}</span>;
}

const TONE: Record<string, string> = {
  critical: "bg-red-100 text-red-800", high: "bg-orange-100 text-orange-800", medium: "bg-amber-100 text-amber-800",
  low: "bg-sky-100 text-sky-800", none: "bg-emerald-100 text-emerald-800", pending: "bg-amber-100 text-amber-800",
  confirmed: "bg-red-100 text-red-800", false_positive: "bg-slate-200 text-slate-700", escalated: "bg-purple-100 text-purple-800",
  dormant: "bg-red-100 text-red-800", at_risk: "bg-amber-100 text-amber-800", active: "bg-emerald-100 text-emerald-800",
  draft: "bg-slate-100 text-slate-700", approved: "bg-emerald-100 text-emerald-800", rejected: "bg-red-100 text-red-800",
  completed: "bg-slate-200 text-slate-700", analysed: "bg-teal-100 text-teal-800", failed: "bg-red-100 text-red-800",
};
export function Badge({ v, children }: { v: string; children?: ReactNode }) {
  return <span className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-medium ${TONE[v] || "bg-slate-100 text-slate-700"}`}>{children ?? v.replace(/_/g, " ")}</span>;
}

export function Card({ title, right, children, className = "" }: { title?: string; right?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-xl border border-slate-200 bg-white shadow-sm ${className}`}>
      {title && <header className="flex items-center justify-between border-b border-slate-100 px-4 py-3"><h2 className="text-sm font-semibold text-navy-900">{title}</h2>{right}</header>}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Kpi({ label, value, kind, hint, unit }: { label: string; value: ReactNode; kind: string; hint?: string; unit?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex items-start justify-between gap-2"><span className="text-xs font-medium text-slate-500">{label}</span><KindBadge kind={kind} /></div>
      <div className="num mt-2 text-2xl font-semibold text-navy-900">{value ?? "—"}{value != null && unit ? <span className="ml-1 text-sm font-normal text-slate-500">{unit}</span> : null}</div>
      {hint && <div className="mt-1 text-[11px] text-slate-500">{hint}</div>}
    </div>
  );
}

export function PageHeader({ title, sub, right }: { title: string; sub?: string; right?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div><h1 className="text-xl font-semibold text-navy-900">{title}</h1>{sub && <p className="mt-0.5 text-sm text-slate-500">{sub}</p>}</div>
      <div className="flex gap-2">{right}</div>
    </div>
  );
}

export function Btn({ children, onClick, variant = "primary", disabled, type = "button" }:
  { children: ReactNode; onClick?: () => void; variant?: "primary" | "ghost" | "danger"; disabled?: boolean; type?: "button" | "submit" }) {
  const cls = variant === "primary" ? "bg-teal-600 text-white hover:bg-teal-500" : variant === "danger" ? "bg-red-600 text-white hover:bg-red-500" : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50";
  return <button type={type} disabled={disabled} onClick={onClick} className={`rounded-lg px-3 py-1.5 text-sm font-medium transition disabled:opacity-50 ${cls}`}>{children}</button>;
}

export function State({ loading, error, empty }: { loading?: boolean; error?: string | null; empty?: boolean }) {
  if (loading) return <div className="animate-pulse py-8 text-center text-sm text-slate-400">Loading…</div>;
  if (error) return <div role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</div>;
  if (empty) return <div className="py-8 text-center text-sm text-slate-400">Nothing to show yet.</div>;
  return null;
}

export type Col = { key: string; label: string; render?: (r: Row) => ReactNode; align?: "right" };
export function DataTable({ cols, rows, onRow, max = "28rem" }: { cols: Col[]; rows: Row[]; onRow?: (r: Row) => void; max?: string }) {
  if (!rows.length) return <State empty />;
  return (
    <div className="overflow-auto rounded-lg border border-slate-200" style={{ maxHeight: max }}>
      <table className="data-table w-full">
        <thead><tr>{cols.map(c => <th key={c.key} className={c.align === "right" ? "text-right" : ""}>{c.label}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => (
          <tr key={r.id ?? i} onClick={onRow ? () => onRow(r) : undefined} className={onRow ? "cursor-pointer" : ""}>
            {cols.map(c => <td key={c.key} className={c.align === "right" ? "num text-right" : ""}>{c.render ? c.render(r) : String(r[c.key] ?? "—")}</td>)}
          </tr>))}</tbody>
      </table>
    </div>
  );
}

/** The API sends UTC datetimes without a zone suffix; `new Date()` would read those as local time (wrong by the UTC offset). */
export const ts = (s: string | null | undefined) => {
  if (!s) return "—";
  return new Date(/(Z|[+-]\d\d:?\d\d)$/.test(s) ? s : s + "Z").toLocaleString();
};

export const inr = (n: number | null | undefined) => n == null ? "—" : "₹" + Math.round(n).toLocaleString("en-IN");
export const pct = (n: number | null | undefined, d = 1) => n == null ? "—" : `${(n * 100).toFixed(d)}%`;
