import { useEffect, useRef, useState } from "react";
import { googleLogin, login, loginOptions, signup, type LoginOptions } from "./api";

type Gsi = { initialize(o: { client_id: string; callback: (r: { credential: string }) => void }): void; renderButton(el: HTMLElement, o: Record<string, unknown>): void };
const GSI = "https://accounts.google.com/gsi/client";

function GoogleButton({ clientId, onToken, onFail }: { clientId: string; onToken: (credential: string) => void; onFail: () => void }) {
  const box = useRef<HTMLDivElement>(null); const token = useRef(onToken); const failed = useRef(onFail);
  token.current = onToken; failed.current = onFail;
  useEffect(() => {
    let live = true;
    const script = Object.assign(document.createElement("script"), { src: GSI, async: true });
    script.onload = () => {
      const gsi = (window as unknown as { google?: { accounts: { id: Gsi } } }).google?.accounts.id;
      if (!live || !box.current || !gsi) return;
      gsi.initialize({ client_id: clientId, callback: (r) => token.current(r.credential) });
      gsi.renderButton(box.current, { theme: "outline", size: "large", text: "continue_with", locale: "vi", width: Math.min(320, box.current.clientWidth) });
    };
    script.onerror = () => { if (live) failed.current(); };
    document.head.append(script);
    return () => { live = false; script.remove(); };
  }, [clientId]);
  return <div ref={box} data-testid="google" style={{ minHeight: 44 }} />;
}

export function Login({ onDone }: { onDone: () => void }) {
  const [options, setOptions] = useState<LoginOptions>({ signup: false, google_client_id: null });
  const [joining, setJoining] = useState(false); const [google, setGoogle] = useState(true);
  const [u, setU] = useState(""); const [p, setP] = useState(""); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  useEffect(() => { loginOptions().then(setOptions, () => { /* vẫn đăng nhập được bằng mật khẩu */ }); }, []);
  async function run(work: () => Promise<void>) {
    setErr(""); setBusy(true);
    try { await work(); onDone(); } catch (x) { setErr((x as Error).message); }
    setBusy(false);
  }
  return (
    <form className="card login" onSubmit={(e) => { e.preventDefault(); void run(() => (joining ? signup(u, p) : login(u, p))); }}>
      <h2>TCVN-Copilot</h2>
      {options.google_client_id && google && <>
        <GoogleButton clientId={options.google_client_id} onToken={(c) => void run(() => googleLogin(c))} onFail={() => setGoogle(false)} />
        <div className="or">hoặc</div></>}
      <label htmlFor="ten">Tên đăng nhập</label>
      <input id="ten" value={u} onChange={(e) => setU(joining ? e.target.value.toLowerCase() : e.target.value)} autoComplete="username" autoCapitalize="none" autoCorrect="off" spellCheck={false} />
      <label htmlFor="mat-khau">Mật khẩu</label>
      <input id="mat-khau" type="password" value={p} onChange={(e) => setP(e.target.value)} autoComplete={joining ? "new-password" : "current-password"} />
      {joining && <p className="muted">Tên gồm chữ thường không dấu và số, từ 3 ký tự. Mật khẩu từ 10 ký tự. Hãy lưu lại mật khẩu.</p>}
      {!joining && options.signup && <p className="muted">Quên mật khẩu? Hãy nhờ quản trị viên đặt lại.</p>}
      {err && <div className="msg bad" role="alert">{err}</div>}
      <button className="p" disabled={!u || !p || busy}>{busy ? "Đang vào…" : joining ? "Tạo tài khoản" : "Đăng nhập"}</button>
      {options.signup && <button type="button" className="link" onClick={() => { setJoining(!joining); setErr(""); }}>{joining ? "Đã có tài khoản? Đăng nhập" : "Chưa có tài khoản? Đăng ký"}</button>}
    </form>
  );
}
