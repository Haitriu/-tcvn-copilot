// Client API: giữ đăng nhập khi mở lại trang hay điện thoại; tự làm mới access token khi gặp 401.
const BASE = "/api";
const stored = () => localStorage.getItem("access") ?? "";

// Cặp token gốc nằm ở IndexedDB: localStorage có thể trả giá trị cũ khi tab khác vừa ghi, mà dùng lại refresh token cũ
// thì máy chủ coi là bị đánh cắp và thu hồi mọi phiên. localStorage chỉ giữ bản sao access token để đọc nhanh.
type Pair = { access: string; refresh: string };
async function pairStore<T>(mode: IDBTransactionMode, use: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await new Promise<IDBDatabase>((done, fail) => {
    const open = indexedDB.open("dang-nhap", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("token");
    open.onsuccess = () => done(open.result); open.onerror = () => fail(open.error);
  });
  try {
    return await new Promise<T>((done, fail) => {
      const tx = db.transaction("token", mode); const request = use(tx.objectStore("token"));
      tx.oncomplete = () => done(request.result); tx.onabort = tx.onerror = () => fail(tx.error);
    });
  } finally { db.close(); }
}
const readPair = async (): Promise<Pair> => (await pairStore<Pair | undefined>("readonly", (t) => t.get("pair"))) ?? { access: "", refresh: "" };

export type Role = "admin" | "contributor" | "viewer";
export interface Me { id: number; username: string; role: Role; can_curate: boolean; google: boolean }

async function save(access: string, refresh: string) {
  await pairStore("readwrite", (t) => t.put({ access, refresh }, "pair"));
  localStorage.setItem("access", access);
}
export const loggedIn = () => stored() !== "";
export async function logout(): Promise<void> {
  localStorage.setItem("access", "");
  const { refresh } = await readPair();
  await save("", "");
  if (refresh) await fetch(`${BASE}/auth/logout`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: refresh }) }).catch(() => undefined);
}

export async function login(username: string, password: string): Promise<void> {
  const r = await fetch(`${BASE}/auth/login`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username, password }) });
  if (r.status === 429) throw new Error("Đăng nhập sai quá nhiều lần, vui lòng thử lại sau.");
  if (!r.ok) throw new Error("Sai tên đăng nhập hoặc mật khẩu.");
  const t = await r.json();
  await save(t.access_token, t.refresh_token);
}

export interface LoginOptions { signup: boolean; google_client_id: string | null }
export async function loginOptions(): Promise<LoginOptions> {
  const r = await fetch(`${BASE}/auth/options`);
  if (!r.ok) throw new Error("Chưa kết nối được máy chủ.");
  return r.json();
}

async function enter(path: string, body: unknown): Promise<void> {
  const r = await fetch(`${BASE}${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "Chưa đăng nhập được, vui lòng thử lại.");
  await save(j.access_token, j.refresh_token);
}
export const signup = (username: string, password: string) => enter("/auth/signup", { username, password });
export async function changePassword(current: string, next: string): Promise<void> {
  const t = await postJson<{ access_token: string; refresh_token: string }>("/auth/password", { current, new: next });
  await save(t.access_token, t.refresh_token);
}
export const googleLogin = (credential: string) => enter("/auth/google", { credential });

// Một yêu cầu refresh dùng chung: nhiều request cùng gặp 401 không được đổi cùng một refresh token (server coi là bị đánh cắp và thu hồi mọi phiên).
let inflight: Promise<boolean> | null = null;
function tryRefresh(used: string): Promise<boolean> {
  // Giữ khoá để chỉ một tab đổi token; tab đến sau thấy cặp token mới thì dùng luôn.
  const work = async () => {
    const pair = await readPair();
    if (pair.access === used) return doRefresh(pair.refresh);
    localStorage.setItem("access", pair.access);
    return pair.access !== "";
  };
  const start = async () => { try { return navigator.locks ? await navigator.locks.request("doi-token", work) : await work(); } finally { inflight = null; } };
  return (inflight ??= start());
}

async function doRefresh(refresh: string): Promise<boolean> {
  if (!refresh) return false;
  const r = await fetch(`${BASE}/auth/refresh`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: refresh }) });
  if (!r.ok) { await save("", ""); return false; }
  const t = await r.json();
  await save(t.access_token, t.refresh_token);
  return true;
}

/** Lỗi máy chủ trả về, kèm nguyên nội dung để nơi gọi dùng thêm dữ liệu trong đó. */
export class ApiError extends Error {
  constructor(message: string, readonly body?: unknown) { super(message); }
}

export async function requestResponse(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const headers = new Headers(init.headers);
  const access = stored();
  if (access) headers.set("Authorization", `Bearer ${access}`);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const r = await fetch(`${BASE}${path}`, { ...init, headers });
  if (r.status === 401 && retry && (await tryRefresh(access))) return requestResponse(path, init, false);
  if (r.status === 401) { window.dispatchEvent(new Event("session-expired")); throw new Error("Phiên đăng nhập đã hết hạn."); }
  if (!r.ok) {
    let detail = `Lỗi ${r.status}`, body: unknown;
    try { const j = body = await r.json(); detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* giữ mặc định */ }
    throw new ApiError(detail, body);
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
