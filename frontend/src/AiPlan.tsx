import { useCallback, useEffect, useState } from "react";
import { get, postJson, request } from "./api";
import { Badge } from "./pages";

type Provider = { id: "claude" | "chatgpt"; name: string; installed: boolean; ready: boolean; detail: string; login_command: string; install_url: string; models: { id: string; name: string }[] };
type Server = { source: string | null; message: string | null; used_percent: number | null; spent_usd?: number; limit_usd?: number };
type State = { enabled: boolean; message: string | null; active: { provider: string; model: string; mine: boolean } | null; providers: Provider[] };
const fail = (e: unknown) => (e as Error).message;

export function AiPlan() {
  const [state, setState] = useState<State | null>(null); const [models, setModels] = useState<Record<string, string>>({});
  const [server, setServer] = useState<Server | null>(null);
  const [busy, setBusy] = useState(""); const [ok, setOk] = useState(""); const [err, setErr] = useState("");
  const load = useCallback(async () => {
    const next = await get<State>("/ai/personal"); setState(next);
    if (!next.enabled) setServer(await get<Server>("/ai/status"));
    if (next.active?.mine) setModels((m) => ({ ...m, [next.active!.provider]: next.active!.model }));
  }, []);
  const run = useCallback(async (name: string, work: () => Promise<string>) => {
    setBusy(name); setOk(""); setErr("");
    try { setOk(await work()); } catch (e) { setErr(fail(e)); }
    setBusy("");
  }, []);
  useEffect(() => { void run("load", async () => { await load(); return ""; }); }, [load, run]);
  const choose = (provider: string, model: string, done: string) => run(provider, async () => {
    await request("/ai/personal", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ provider, model }) });
    await load(); return done;
  });
  const test = () => run("test", async () => {
    const r = await postJson<{ text: string; model: string; seconds: number }>("/ai/personal/test", {});
    return `Đã kết nối (${r.model}, ${r.seconds} giây): ${r.text}`;
  });

  return (<div className="card" data-testid="ai-plan">
    <h2>{state && !state.enabled ? "AI của hệ thống" : "Dùng gói AI cá nhân làm mô hình chính"}</h2>
    {ok && <div className="msg good" data-testid="ai-ok">{ok}</div>}{err && <div className="msg bad" data-testid="ai-error">{err}</div>}
    {!state && busy && <p className="muted">Đang kiểm tra các gói trên máy…</p>}
    {state && !state.enabled && server && (server.source === "system" ? <>
      <p>Mọi người dùng đăng nhập là có AI ngay, chạy bằng API key của hệ thống.</p>
      {server.message && <p className="msg warning">{server.message}</p>}
      {server.limit_usd !== undefined && <p>Ước tính đã dùng <b>{server.spent_usd} USD</b> trên trần {server.limit_usd} USD của tháng này ({server.used_percent}%).</p>}
    </> : <p className="msg warning">AI chưa được bật. Đặt ANTHROPIC_API_KEY và LLM_PROVIDER=claude trên máy chủ rồi khởi động lại.</p>)}
    {state?.enabled && <>
      <p>Hỏi đáp và Rà soát hồ sơ sẽ dùng model và hạn mức của gói bạn chọn. Câu hỏi, điều khoản liên quan và nội dung hồ sơ được gửi tới Anthropic hoặc OpenAI, trừ hồ sơ bạn đánh dấu mật.</p>
      {state.active && !state.active.mine && <p className="msg warning">Một quản trị viên khác đang dùng gói của họ. Chọn gói ở đây sẽ thay lựa chọn đó.</p>}
      {state.providers.map((p) => {
        const active = !!state.active?.mine && state.active.provider === p.id;
        const model = models[p.id] ?? ""; const changed = active && model !== state.active!.model;
        return (<div className="card" key={p.id} data-testid={`ai-${p.id}`}>
          <h3>{p.name} {active && <Badge v="ok" text="đang dùng" />}</h3>
          <p>{p.detail}</p>
          {!p.installed && <p>Cài theo <a href={p.install_url} target="_blank" rel="noreferrer">hướng dẫn của hãng</a>, rồi bấm Kiểm tra lại.</p>}
          {p.installed && !p.ready && <p>Mở cửa sổ lệnh trên máy này, chạy <code>{p.login_command}</code>, đăng nhập trên trang của hãng, rồi bấm Kiểm tra lại.</p>}
          {p.ready && <div className="row">
            <div><label htmlFor={`model-${p.id}`}>Model</label>
              <select id={`model-${p.id}`} value={model} onChange={(e) => setModels({ ...models, [p.id]: e.target.value })}>
                <option value="">Mặc định của gói</option>{p.models.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                {model && !p.models.some((m) => m.id === model) && <option value={model}>{model}</option>}
              </select></div>
            {(!active || changed) && <button className="p" disabled={!!busy} onClick={() => void choose(p.id, model, `Đã chọn ${p.name}.`)}>{busy === p.id ? "Đang lưu…" : active ? "Đổi model" : "Dùng gói này"}</button>}
            {active && !changed && <button className="p" disabled={!!busy} onClick={() => void test()}>{busy === "test" ? "Đang gọi thử…" : "Gọi thử"}</button>}
            {active && <button className="s" disabled={!!busy} onClick={() => void choose("none", "", "Đã ngừng dùng gói AI cá nhân.")}>Ngừng dùng</button>}
          </div>}
        </div>);
      })}
      <p><button className="s" disabled={!!busy} onClick={() => void run("load", async () => { await load(); return ""; })}>{busy === "load" ? "Đang kiểm tra…" : "Kiểm tra lại"}</button></p>
      <p className="muted">Hệ thống không giữ mật khẩu hay mã đăng nhập của bạn. Gói cá nhân chỉ dành cho chính bạn: tài khoản khác trong hệ thống không dùng được. Anthropic chưa xác nhận cách nối này được phép, nên họ có thể giới hạn tài khoản; muốn chắc chắn, hãy dùng API key.</p>
    </>}
  </div>);
}
