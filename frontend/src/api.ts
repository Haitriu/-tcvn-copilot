// Client API: token lưu ở sessionStorage; tự làm mới access token khi gặp 401.
const BASE = "/api";
let access = sessionStorage.getItem("access") ?? "";
let refresh = sessionStorage.getItem("refresh") ?? "";

export type Role = "admin" | "contributor" | "viewer";
export interface Me { id: number; username: string; role: Role }

function save(a: string, r: string) {
  access = a; refresh = r;
  sessionStorage.setItem("access", a); sessionStorage.setItem("refresh", r);
}
export const loggedIn = () => access !== "";
export function logout() {
  if (refresh) void fetch(`${BASE}/auth/logout`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: refresh }) });
  save("", "");
}

export async function login(username: string, password: string): Promise<void> {
  const r = await fetch(`${BASE}/auth/login`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username, password }) });
  if (r.status === 429) throw new Error("Đăng nhập sai quá nhiều lần, vui lòng thử lại sau.");
  if (!r.ok) throw new Error("Sai tên đăng nhập hoặc mật khẩu.");
  const t = await r.json();
  save(t.access_token, t.refresh_token);
}

// Một yêu cầu refresh dùng chung: nhiều request cùng gặp 401 không được đổi cùng một refresh token (server coi là bị đánh cắp và thu hồi mọi phiên).
let inflight: Promise<boolean> | null = null;
function tryRefresh(): Promise<boolean> {
  inflight ??= doRefresh().finally(() => { inflight = null; });
  return inflight;
}

async function doRefresh(): Promise<boolean> {
  if (!refresh) return false;
  const r = await fetch(`${BASE}/auth/refresh`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: refresh }) });
  if (!r.ok) { save("", ""); return false; }
  const t = await r.json();
  save(t.access_token, t.refresh_token);
  return true;
}

export async function requestResponse(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const headers = new Headers(init.headers);
  if (access) headers.set("Authorization", `Bearer ${access}`);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const r = await fetch(`${BASE}${path}`, { ...init, headers });
  if (r.status === 401 && retry && (await tryRefresh())) return requestResponse(path, init, false);
  if (r.status === 401) { window.dispatchEvent(new Event("session-expired")); throw new Error("Phiên đăng nhập đã hết hạn."); }
  if (!r.ok) {
    let detail = `Lỗi ${r.status}`;
    try { const j = await r.json(); detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* giữ mặc định */ }
    throw new Error(detail);
  }
  return r;
}

export async function request<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const r = await requestResponse(path, init, retry);
  if (r.status === 204) return undefined as T;
  return (r.headers.get("content-type")?.includes("json") ? r.json() : r.blob()) as Promise<T>;
}

export const get = <T,>(p: string) => request<T>(p);
export const postJson = <T,>(p: string, body: unknown) => request<T>(p, { method: "POST", body: JSON.stringify(body) });
export const postForm = <T,>(p: string, form: FormData) => request<T>(p, { method: "POST", body: form });

export function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click(); URL.revokeObjectURL(url);
}
