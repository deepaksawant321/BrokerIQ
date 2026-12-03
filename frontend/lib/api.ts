// API client. Token lives in sessionStorage (demo). Production: httpOnly cookie via a BFF route.
export const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api";

export type User = { id: number; email: string; full_name: string; role: string; advisor_id?: number | null; permissions: string[] };
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Row = Record<string, any>;

export const session = {
  get token() { return typeof window === "undefined" ? null : sessionStorage.getItem("biq_token"); },
  get user(): User | null { try { return JSON.parse(sessionStorage.getItem("biq_user") || "null"); } catch { return null; } },
  set(token: string, user: User) { sessionStorage.setItem("biq_token", token); sessionStorage.setItem("biq_user", JSON.stringify(user)); },
  clear() { sessionStorage.removeItem("biq_token"); sessionStorage.removeItem("biq_user"); },
};

export class ApiError extends Error { constructor(public status: number, msg: string) { super(msg); } }

export async function api<T = Row>(path: string, opts: { method?: string; body?: unknown; form?: FormData } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  if (opts.body) headers["Content-Type"] = "application/json";
  const res = await fetch(`${API}${path}`, {
    method: opts.method || (opts.body || opts.form ? "POST" : "GET"), headers,
    body: opts.form ?? (opts.body ? JSON.stringify(opts.body) : undefined),
  });
  if (res.status === 401 && !path.startsWith("/auth/login")) { session.clear(); window.location.href = "/login"; }
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new ApiError(res.status, msg);
  }
  return res.json();
}
