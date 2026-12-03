"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ReactNode, useEffect, useState } from "react";
import { api, Row, session, User } from "@/lib/api";

const NAV: { href: string; label: string; perm: string; group: string }[] = [
  { href: "/", label: "Executive Dashboard", perm: "dashboard.view", group: "Overview" },
  { href: "/analytics", label: "Business Analytics", perm: "dashboard.view", group: "Overview" },
  { href: "/customers", label: "Customer Intelligence", perm: "customers.view", group: "Customer Activation" },
  { href: "/dormant", label: "Dormant Customers", perm: "activation.view", group: "Customer Activation" },
  { href: "/predictions", label: "AI Predictions", perm: "activation.view", group: "Customer Activation" },
  { href: "/campaigns", label: "Campaigns", perm: "activation.view", group: "Customer Activation" },
  { href: "/calls", label: "Call Monitoring", perm: "calls.view", group: "Call Monitoring" },
  { href: "/alerts", label: "Compliance Alerts", perm: "calls.view", group: "Call Monitoring" },
  { href: "/assistant", label: "Advisor Assistant", perm: "advisor.use", group: "Advisor" },
  { href: "/knowledge", label: "Knowledge Base", perm: "knowledge.view", group: "Advisor" },
  { href: "/advisors", label: "Advisor Performance", perm: "customers.view", group: "Advisor" },
  { href: "/models", label: "AI Model Monitoring", perm: "models.view", group: "Governance" },
  { href: "/users", label: "User Management", perm: "users.manage", group: "Administration" },
  { href: "/audit", label: "Audit Logs", perm: "audit.view", group: "Administration" },
  { href: "/settings", label: "System Settings", perm: "config.manage", group: "Administration" },
];

export default function Shell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const path = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [notes, setNotes] = useState<Row[]>([]);
  const [open, setOpen] = useState(false);
  const [menu, setMenu] = useState(false);

  useEffect(() => {
    const u = session.user;
    if (!u || !session.token) { router.replace("/login"); return; }
    setUser(u);
    api<Row[]>("/notifications").then(setNotes).catch(() => {});
  }, [router]);
  useEffect(() => setMenu(false), [path]);

  // The page is rendered (and prerendered) even before the session is known so Next can validate it for instant
  // navigation; only the user-specific chrome waits. Pages fetch their own data and every API call needs a token.
  const items = user ? NAV.filter(n => user.permissions.includes(n.perm)) : [];
  const groups = [...new Set(items.map(i => i.group))];
  const unread = notes.filter(n => !n.is_read).length;

  return (
    <div className="min-h-screen lg:flex">
      <aside className={`${menu ? "block" : "hidden"} fixed inset-y-0 z-30 w-64 overflow-y-auto bg-navy-900 text-slate-200 lg:static lg:block`}>
        <div className="flex items-center gap-2 px-5 py-5">
          <div className="grid h-8 w-8 place-items-center rounded-lg bg-teal-500 text-sm font-bold text-navy-950">IQ</div>
          <div><div className="text-base font-semibold leading-none text-white">BrokerIQ</div><div className="text-[10px] uppercase tracking-widest text-teal-100/70">Broking Intelligence</div></div>
        </div>
        <nav className="px-3 pb-8">
          {groups.map(g => (
            <div key={g} className="mt-4">
              <div className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-widest text-slate-400">{g}</div>
              {items.filter(i => i.group === g).map(i => {
                const active = i.href === "/" ? path === "/" : path.startsWith(i.href);
                return <Link key={i.href} href={i.href} className={`block rounded-lg px-3 py-2 text-sm ${active ? "bg-navy-700 font-medium text-white ring-1 ring-teal-500/60" : "hover:bg-navy-800"}`}>{i.label}</Link>;
              })}
            </div>
          ))}
        </nav>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-20 flex items-center justify-between border-b border-slate-200 bg-white/90 px-4 py-3 backdrop-blur">
          <button className="rounded-lg border px-2 py-1 text-sm lg:hidden" onClick={() => setMenu(m => !m)} aria-label="Toggle navigation">☰</button>
          <div className="hidden text-xs text-slate-500 lg:block">Synthetic demo environment — no real customer data</div>
          {user && <div className="relative flex items-center gap-4">
            <button onClick={() => setOpen(o => !o)} className="relative rounded-lg border border-slate-200 px-2.5 py-1 text-sm" aria-label="Notifications">
              🔔{unread > 0 && <span className="absolute -right-1 -top-1 rounded-full bg-red-600 px-1 text-[10px] text-white">{unread}</span>}
            </button>
            {open && (
              <div className="absolute right-0 top-10 z-40 w-80 rounded-xl border border-slate-200 bg-white p-2 shadow-xl">
                {notes.length === 0 && <div className="p-3 text-sm text-slate-400">No notifications</div>}
                {notes.slice(0, 8).map(n => (
                  <Link key={n.id} href={n.link || "#"} onClick={() => { api(`/notifications/${n.id}/read`, { method: "POST" }); setOpen(false); }}
                    className={`block rounded-lg p-2 text-sm hover:bg-slate-50 ${n.is_read ? "text-slate-500" : "font-medium text-navy-900"}`}>
                    {n.title}<div className="text-[11px] font-normal text-slate-500">{n.body}</div>
                  </Link>))}
              </div>)}
            <div className="text-right"><div className="text-sm font-medium leading-tight text-navy-900">{user.full_name}</div><div className="text-[11px] text-slate-500">{user.role}</div></div>
            <button className="text-xs text-teal-600 hover:underline" onClick={() => { session.clear(); router.replace("/login"); }}>Sign out</button>
          </div>}
        </header>
        <main className="mx-auto max-w-[1400px] p-4 lg:p-6">{children}</main>
      </div>
    </div>
  );
}
