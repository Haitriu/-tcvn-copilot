import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { get, loggedIn, login, logout, type Me } from "./api";
import { AiPlan } from "./AiPlan";
import { Corpus, Eval, Jobs, Ask, Review, Validity } from "./pages";

const DrawingPage = lazy(() => import("./drawing/DrawingPage"));
const TrafficPage = lazy(() => import("./traffic/TrafficPage"));

const TABS = [
  ["ask", "Hỏi đáp"], ["review", "Rà soát hồ sơ"], ["drawing", "Duyệt bản vẽ"], ["traffic", "Giao thông"], ["corpus", "Kho văn bản"], ["validity", "Hiệu lực"], ["eval", "Chỉ mục & Eval"], ["jobs", "Tác vụ"], ["ai", "Kết nối AI"],
] as const;
type Tab = (typeof TABS)[number][0];

function Login({ onDone }: { onDone: () => void }) {
  const [u, setU] = useState(""); const [p, setP] = useState(""); const [err, setErr] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setErr("");
    try { await login(u, p); onDone(); } catch (x) { setErr((x as Error).message); }
  }
  return (
    <form className="card login" onSubmit={submit}>
      <h2>TCVN-Copilot</h2>
      <label>Tên đăng nhập</label><input value={u} onChange={(e) => setU(e.target.value)} autoFocus style={{ width: "100%" }} />
      <label>Mật khẩu</label><input type="password" value={p} onChange={(e) => setP(e.target.value)} style={{ width: "100%" }} />
      {err && <div className="msg bad">{err}</div>}
      <p><button className="p" disabled={!u || !p}>Đăng nhập</button></p>
    </form>
  );
}

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [tab, setTab] = useState<Tab>("ask");
  const load = useCallback(async () => { try { setMe(loggedIn() ? await get<Me>("/auth/me") : null); } catch { setMe(null); } }, []);
  useEffect(() => { void load(); window.addEventListener("session-expired", load); return () => window.removeEventListener("session-expired", load); }, [load]);
  if (!me) return <Login onDone={load} />;
  const canWrite = me.role !== "viewer";
  return (
    <>
      <header><h1>TCVN-Copilot</h1><span className="sp" /><span>{me.username} · {me.role}</span>
        <button className="s" onClick={() => { logout(); setMe(null); }}>Đăng xuất</button></header>
      <nav>{TABS.filter(([k]) => k !== "ai" || me.role === "admin").map(([k, label]) => <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{label}</button>)}</nav>
      <main>
        {tab === "ask" && <Ask />}
        {tab === "review" && <Review canWrite={canWrite} />}
        {tab === "drawing" && <Suspense fallback="Đang tải…"><DrawingPage userId={me.id} canWrite={canWrite} /></Suspense>}
        {tab === "traffic" && <Suspense fallback="Đang tải…"><TrafficPage userId={me.id} /></Suspense>}
        {tab === "corpus" && <Corpus canWrite={canWrite} />}
        {tab === "validity" && <Validity canWrite={canWrite} />}
        {tab === "eval" && <Eval canWrite={canWrite} isAdmin={me.role === "admin"} />}
        {tab === "jobs" && <Jobs />}
        {tab === "ai" && me.role === "admin" && <AiPlan />}
      </main>
    </>
  );
}
