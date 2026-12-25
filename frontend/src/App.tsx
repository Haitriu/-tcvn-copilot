import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { get, loggedIn, logout, type Me } from "./api";
import { Account } from "./Account";
import { AiPlan } from "./AiPlan";
import { Login } from "./Login";
import { Corpus, Eval, Jobs, Ask, Review, Validity } from "./pages";
import type { BridgeHandoff } from "./traffic/handoff";

const DrawingPage = lazy(() => import("./drawing/DrawingPage"));
const TrafficPage = lazy(() => import("./traffic/TrafficPage"));

const TABS = [
  ["ask", "Hỏi đáp"], ["review", "Rà soát hồ sơ"], ["drawing", "Duyệt bản vẽ"], ["traffic", "Giao thông"], ["corpus", "Kho văn bản"], ["validity", "Hiệu lực"], ["eval", "Chỉ mục & Eval"], ["jobs", "Tác vụ"], ["ai", "Kết nối AI"], ["account", "Tài khoản"],
] as const;
type Tab = (typeof TABS)[number][0];

const ROLE: Record<Me["role"], string> = { admin: "quản trị", contributor: "kỹ sư", viewer: "người xem" };

export default function App() {
  const [me, setMe] = useState<Me | null>(null); const [checking, setChecking] = useState(loggedIn);
  const [tab, setTab] = useState<Tab>("ask");
  const [handoff, setHandoff] = useState<BridgeHandoff | null>(null);
  const load = useCallback(async () => { try { setMe(loggedIn() ? await get<Me>("/auth/me") : null); } catch { setMe(null); } setChecking(false); }, []);
  useEffect(() => { void load(); window.addEventListener("session-expired", load); return () => window.removeEventListener("session-expired", load); }, [load]);
  if (!me) return checking ? <p className="login muted">Đang mở…</p> : <Login onDone={load} />;
  const canWrite = me.role !== "viewer"; const isAdmin = me.role === "admin";
  // Người đăng ký từ ngoài không thấy các mục vận hành kho văn bản.
  const hidden = (k: Tab) => (k === "ai" && !isAdmin) || ((k === "eval" || k === "jobs") && canWrite && !me.can_curate);
  return (
    <>
      <header><h1>TCVN-Copilot</h1><span className="sp" /><span className="who">{me.username} · {ROLE[me.role]}</span>
        <button className="s" onClick={() => { void logout(); setMe(null); }}>Đăng xuất</button></header>
      <nav>{TABS.filter(([k]) => !hidden(k)).map(([k, label]) => <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{label}</button>)}</nav>
      <main>
        {tab === "ask" && <Ask />}
        {tab === "review" && <Review canWrite={canWrite} />}
        {tab === "drawing" && <Suspense fallback="Đang tải…"><DrawingPage userId={me.id} canWrite={canWrite} handoff={handoff?.userId === me.id ? handoff : null} onHandoffDone={() => setHandoff(null)} /></Suspense>}
        {tab === "traffic" && <Suspense fallback="Đang tải…"><TrafficPage userId={me.id} onBuild={canWrite ? (next) => { setHandoff(next); setTab("drawing"); } : undefined} /></Suspense>}
        {tab === "corpus" && <Corpus canWrite={me.can_curate} isAdmin={isAdmin} />}
        {tab === "validity" && <Validity canWrite={me.can_curate} />}
        {tab === "eval" && <Eval canWrite={me.can_curate} isAdmin={isAdmin} />}
        {tab === "jobs" && <Jobs />}
        {tab === "ai" && isAdmin && <AiPlan />}
        {tab === "account" && <Account me={me} />}
      </main>
    </>
  );
}
