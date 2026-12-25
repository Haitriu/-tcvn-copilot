import { useCallback, useEffect, useState } from "react";
import { get, postForm, postJson, request } from "./api";
import { Badge, fail, Msg, Passage } from "./pages";

export type TechnicalSource = {
  chunk_id: number; source_id: number; title: string; authors: string | null; year: number | null; doi: string | null;
  url: string | null; license: string; origin: string; evidence: Evidence; page: number | null; position: string; text: string; label: string;
};
type Evidence = keyof typeof KINDS;
const KINDS = { measured: "số đo", simulated: "mô phỏng", study: "nghiên cứu", guidance: "hướng dẫn" };
const LABEL = "Tham khảo kỹ thuật, không phải căn cứ pháp lý";

const link = (s: { url: string | null; doi: string | null }) => s.url ?? (s.doi ? `https://doi.org/${s.doi}` : null);
function Origin({ s }: { s: { origin: string; evidence: Evidence; license: string; url: string | null; doi: string | null } }) {
  const href = link(s);
  return <span className="muted">Nơi có số liệu: {s.origin} · {KINDS[s.evidence]} · giấy phép {s.license}
    {href && <> · <a href={href} target="_blank" rel="noreferrer">nguồn gốc</a></>}</span>;
}

/** Nhóm nguồn thứ hai của Hỏi đáp, tách khỏi các điều khoản pháp luật. */
export function TechnicalResults({ sources, note }: { sources: TechnicalSource[]; note: string | null }) {
  return <section aria-label="Tài liệu kỹ thuật tham khảo" data-testid="technical-sources">
    <h3>Tài liệu kỹ thuật tham khảo</h3>
    <p className="muted">{LABEL}. Câu trả lời ở trên không dùng các đoạn này.</p>
    {note && <p className="msg warning">{note}</p>}
    {sources.map(s => <div className="card" key={s.chunk_id}><Badge v="info" text="tham khảo" /> <b>{s.title}</b>
      {(s.authors || s.year) && <> · {[s.authors, s.year].filter(Boolean).join(", ")}</>} · {s.position}
      <div><Origin s={s} /></div><Passage text={s.text} /></div>)}
  </section>;
}

type Source = {
  id: number; title: string; origin: string; evidence: Evidence; license: string; url: string | null; doi: string | null;
  confidential: boolean; total_rows: number; passages: number; warnings: string[];
};
type Index = { id: number; status: string; n_chunks: number };
const empty = { title: "", url: "", license: "", origin: "VN", evidence: "" };

/** Kho tài liệu kỹ thuật trong mục Kho văn bản: nạp, xem, gỡ và đưa vào tra cứu. */
export function TechnicalStore({ canWrite, isAdmin }: { canWrite: boolean; isAdmin: boolean }) {
  const [sources, setSources] = useState<Source[]>([]); const [indexes, setIndexes] = useState<Index[]>([]);
  const [file, setFile] = useState<File | null>(null); const [form, setForm] = useState(empty); const [secret, setSecret] = useState(false);
  const [ok, setOk] = useState(""); const [err, setErr] = useState(""); const [input, setInput] = useState(0);
  const [open, setOpen] = useState<{ title: string; items: { id: number; position: string; text: string }[] } | null>(null);
  const load = useCallback(async () => {
    try { setSources(await get<Source[]>("/knowledge/sources")); setIndexes(await get<Index[]>("/knowledge/index")); } catch (e) { setErr(fail(e)); }
  }, []);
  useEffect(() => { void load(); const t = setInterval(() => void load(), 5000); return () => clearInterval(t); }, [load]);
  async function act(work: () => Promise<unknown>, done: string) {
    setErr(""); setOk("");
    try { await work(); setOk(done); await load(); } catch (e) { setErr(fail(e)); }
  }
  const upload = () => act(async () => {
    const f = new FormData(); f.append("file", file!); f.append("confidential", String(secret));
    for (const [key, value] of Object.entries(form)) f.append(key, value);
    await postForm("/knowledge/documents", f);
    setFile(null); setForm(empty); setSecret(false); setInput(n => n + 1);
  }, "Đã nhận tài liệu. Khi đọc xong, bấm “Cập nhật tra cứu” để tìm được trong Hỏi đáp.");
  const field = (key: keyof typeof empty, label: string, hint = "") => <div className="grow"><label htmlFor={"tech-" + key}>{label}</label>
    <input id={"tech-" + key} style={{ width: "100%" }} placeholder={hint} value={form[key]} onChange={e => setForm({ ...form, [key]: e.target.value })} /></div>;
  const active = indexes.find(v => v.status === "active"), newest = indexes[0];
  const waiting = newest?.status === "ready" ? newest : undefined;
  return <div className="card technical-store"><h2>Tài liệu kỹ thuật tham khảo</h2>
    <p className="muted">{LABEL}. Kho này tách riêng, không dùng để kiểm bản vẽ hay làm căn cứ trả lời.</p>
    {canWrite && <details><summary>Nạp tài liệu kỹ thuật</summary>
      <div className="row"><div className="grow"><label htmlFor="tech-file">Tệp PDF hoặc Word</label>
        <input id="tech-file" key={input} type="file" accept=".pdf,.docx" onChange={e => setFile(e.target.files?.[0] ?? null)} /></div>
        {field("title", "Tên tài liệu")}{field("url", "Đường dẫn nguồn", "https://…")}{field("license", "Giấy phép sử dụng", "ví dụ CC BY 4.0")}
        {field("origin", "Mã quốc gia nơi có số liệu", "VN")}
        <div className="grow"><label htmlFor="tech-evidence">Loại tài liệu</label><select id="tech-evidence" style={{ width: "100%" }} value={form.evidence}
          onChange={e => setForm({ ...form, evidence: e.target.value })}><option value="">Chọn loại</option>
          {Object.entries(KINDS).map(([key, name]) => <option key={key} value={key}>{name[0].toUpperCase() + name.slice(1)}</option>)}</select></div></div>
      <label className="check"><input type="checkbox" checked={secret} onChange={e => setSecret(e.target.checked)} /> Tài liệu mật, không đưa vào tra cứu</label>
      <button className="p" disabled={!file || Object.values(form).some(v => !v.trim())} onClick={() => void upload()}>Nạp tài liệu</button></details>}
    <Msg ok={ok} err={err} />
    {sources.length === 0 ? <p>Chưa có tài liệu nào.</p> : <ul className="technical-list">{sources.map(s => <li key={s.id}>
      <div><b>{s.title}</b> {s.confidential && <Badge v="warning" text="mật" />} <Origin s={s} />
        <div>{s.passages > 0 ? `${s.passages} đoạn chữ` : s.total_rows > 0 ? `${s.total_rows} dòng số liệu` : "Chưa có nội dung"}</div>
        {s.warnings.slice(0, 3).map(w => <p className="msg warning" key={w}>{w}</p>)}</div>
      <div className="tools">{s.passages > 0 && <button className="s" onClick={() => void act(async () =>
        setOpen({ title: s.title, items: await get(`/knowledge/sources/${s.id}/passages`) }), "")}>Xem đoạn</button>}
        {canWrite && <button className="s" onClick={() => { if (confirm(`Gỡ “${s.title}” khỏi kho kỹ thuật?`))
          void act(() => request(`/knowledge/sources/${s.id}`, { method: "DELETE" }), "Đã gỡ tài liệu."); }}>Gỡ</button>}</div></li>)}</ul>}
    <p>{active ? `Hỏi đáp đang tra ${active.n_chunks} đoạn.` : "Hỏi đáp chưa tra tài liệu kỹ thuật nào."}
      {waiting && ` Bản mới có ${waiting.n_chunks} đoạn, chờ quản trị viên bật.`}</p>
    <div className="tools">{canWrite && <button className="s" onClick={() => void act(() => postJson("/knowledge/index", {}), "Đang cập nhật, thường mất vài giây.")}>Cập nhật tra cứu</button>}
      {isAdmin && waiting && <button className="p" onClick={() => void act(() => postJson(`/knowledge/index/${waiting.id}/promote`, {}), "Đã bật bản mới.")}>Bật bản mới</button>}</div>
    {open && <section aria-label={`Các đoạn của ${open.title}`}><h3>{open.title} ({open.items.length} đoạn)</h3>
      <button className="s" onClick={() => setOpen(null)}>Đóng</button>
      {open.items.map(p => <div key={p.id}><b>{p.position}</b><Passage text={p.text} /></div>)}</section>}
  </div>;
}
