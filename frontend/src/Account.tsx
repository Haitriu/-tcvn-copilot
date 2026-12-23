import { useCallback, useEffect, useState, type FormEvent } from "react";
import { changePassword, get, postJson, request, type Me } from "./api";
import { Badge } from "./pages";

type User = { id: number; username: string; role: Me["role"]; is_active: boolean };
const fail = (e: unknown) => (e as Error).message;

export function Account({ me }: { me: Me }) {
  return <>{me.google ? <div className="card"><h2>Mật khẩu</h2><p>Bạn đăng nhập bằng Google nên không có mật khẩu ở đây.</p></div> : <Password />}
    {me.role === "admin" && <Users me={me} />}</>;
}

function Password() {
  const [current, setCurrent] = useState(""); const [next, setNext] = useState("");
  const [ok, setOk] = useState(""); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setOk(""); setErr("");
    try { await changePassword(current, next); setCurrent(""); setNext(""); setOk("Đã đổi mật khẩu. Các thiết bị khác đã bị đăng xuất."); } catch (x) { setErr(fail(x)); }
    setBusy(false);
  };
  return (<form className="card" onSubmit={submit}>
    <h2>Đổi mật khẩu</h2>
    {ok && <div className="msg good">{ok}</div>}{err && <div className="msg bad">{err}</div>}
    <div className="row">
      <div><label htmlFor="pw-now">Mật khẩu hiện tại</label><input id="pw-now" type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} /></div>
      <div><label htmlFor="pw-new">Mật khẩu mới (từ 10 ký tự)</label><input id="pw-new" type="password" autoComplete="new-password" required minLength={10} value={next} onChange={(e) => setNext(e.target.value)} /></div>
      <button className="p" disabled={busy}>Đổi mật khẩu</button>
    </div>
  </form>);
}

function Users({ me }: { me: Me }) {
  const [users, setUsers] = useState<User[]>([]); const [find, setFind] = useState("");
  const [given, setGiven] = useState<{ name: string; password: string } | null>(null); const [err, setErr] = useState("");
  const load = useCallback(async () => { try { setUsers(await get<User[]>("/admin/users")); } catch (x) { setErr(fail(x)); } }, []);
  useEffect(() => { void load(); }, [load]);
  const act = async (question: string, work: () => Promise<void>) => {
    if (!window.confirm(question)) return;
    setErr(""); setGiven(null);
    try { await work(); await load(); } catch (x) { setErr(fail(x)); }
  };
  const reset = (u: User) => act(`Đặt lại mật khẩu của ${u.username}? Người này sẽ bị đăng xuất.`, async () => {
    setGiven({ name: u.username, password: (await postJson<{ password: string }>(`/admin/users/${u.id}/password`, {})).password });
  });
  const lock = (u: User) => act(u.is_active ? `Khoá tài khoản ${u.username}?` : `Mở lại tài khoản ${u.username}?`, async () => {
    await request(`/admin/users/${u.id}`, { method: "PATCH", body: JSON.stringify({ is_active: !u.is_active }) });
  });
  const shown = users.filter((u) => u.username.toLowerCase().includes(find.trim().toLowerCase()));
  return (<div className="card">
    <h2>Người dùng ({users.length})</h2>
    {given && <div className="msg good">Mật khẩu mới của {given.name}: <code>{given.password}</code>. Chỉ hiện một lần, hãy gửi cho người đó và nhắc họ đổi lại.</div>}
    {err && <div className="msg bad">{err}</div>}
    <label htmlFor="user-find">Tìm theo tên</label><input id="user-find" value={find} onChange={(e) => setFind(e.target.value)} />
    <div className="scroll"><table><thead><tr><th>Tên</th><th>Trạng thái</th><th /></tr></thead><tbody>
      {shown.slice(0, 100).map((u) => <tr key={u.id}><td>{u.username}</td><td>{u.is_active ? <Badge v="ok" text="hoạt động" /> : <Badge v="failed" text="đã khoá" />}</td>
        <td>{u.id !== me.id && <><button className="s" onClick={() => void reset(u)}>Đặt lại mật khẩu</button> <button className="s" onClick={() => void lock(u)}>{u.is_active ? "Khoá" : "Mở lại"}</button></>}</td></tr>)}
    </tbody></table></div>
    {shown.length > 100 && <p className="muted">Đang hiện 100 người đầu. Gõ tên để thu hẹp.</p>}
  </div>);
}
