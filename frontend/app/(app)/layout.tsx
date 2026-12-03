import { Suspense } from "react";
import Shell from "@/components/Shell";

// Shell reads the pathname and session on the client; Suspense lets the rest of the route prerender.
export default function AppLayout({ children }: { children: React.ReactNode }) {
  return <Suspense fallback={<div className="grid min-h-screen place-items-center text-sm text-slate-400">Loading…</div>}><Shell>{children}</Shell></Suspense>;
}
