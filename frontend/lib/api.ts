// API client. Authentication is an httpOnly cookie set by the API (JavaScript cannot read the token, so XSS cannot steal it).
// Writes send the double-submit CSRF header; a 401 triggers one silent refresh. Only the non-secret user profile is
// kept in sessionStorage so the UI can show the name and hide menu items - the server enforces every permission.
export const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api";

export type User = { id: number; email: string; full_name: string; role: string; advisor_id?: number | null; permissions: string[] };
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Row = Record<string, any>;

export const session = {
  get user(): User | null { try { return JSON.parse(sessionStorage.getItem("biq_user") || "null"); } catch { return null; } },
  set(user: User) { sessionStorage.setItem("biq_user", JSON.stringify(user)); },
  clear() { sessionStorage.removeItem("biq_user"); },
};

function csrfToken(): string {
  if (typeof document === "undefined") return "";
  const m = document.cookie.match(/(?:^|; )biq_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

export class ApiError extends Error { constructor(public status: number, msg: string) { super(msg); } }

let refreshing: Promise<boolean> | null = null;
function refreshSession(): Promise<boolean> {
  refreshing ??= fetch(`${API}/auth/refresh`, { method: "POST", credentials: "include", headers: { "X-CSRF-Token": csrfToken() } })
    .then(async r => { if (r.ok) session.set(await r.json()); return r.ok; }).catch(() => false).finally(() => { refreshing = null; });
  return refreshing;
}

export async function logout() {
  try { await fetch(`${API}/auth/logout`, { method: "POST", credentials: "include" }); } finally { session.clear(); }
}

export async function api<T = Row>(path: string, opts: { method?: string; body?: unknown; form?: FormData } = {}): Promise<T> {
  const method = opts.method || (opts.body || opts.form ? "POST" : "GET");
  const send = () => {
    const headers: Record<string, string> = {};
    if (opts.body) headers["Content-Type"] = "application/json";
    if (method !== "GET") headers["X-CSRF-Token"] = csrfToken();
    return fetch(`${API}${path}`, { method, headers, credentials: "include", body: opts.form ?? (opts.body ? JSON.stringify(opts.body) : undefined) });
  };
  let res = await send();
  if (res.status === 401 && !path.startsWith("/auth/") && (await refreshSession())) res = await send();
  if (res.status === 401 && !path.startsWith("/auth/login")) { session.clear(); window.location.href = "/login"; }
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new ApiError(res.status, msg);
  }
  return res.json();
}
