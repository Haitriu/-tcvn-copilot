import { useCallback, useEffect, useState } from "react";
import { download, get, postForm, postJson, request } from "./api";
import { TechnicalResults, TechnicalStore, type TechnicalSource } from "./Technical";

type Job = { id: number; kind: string; status: string; attempts: number; error: string; result: Record<string, unknown> | null; created_at: string };

export const fail = (e: unknown) => (e as Error).message;
export const Badge = ({ v, text }: { v: string; text?: string }) => <span className={`badge ${v}`}>{text ?? v}</span>;
const SEV: Record<string, string> = { error: "Lỗi", warning: "Cảnh báo", info: "Ghi chú" };
const CAT: Record<string, string> = { validity: "Hiệu lực", rule: "Thông số", judge: "Định tính", coverage: "Phạm vi rà soát" };

function usePoll<T>(path: string, ms = 0) {
  const [data, setData] = useState<T | null>(null); const [err, setErr] = useState("");
  const reload = useCallback(async () => { try { setData(await get<T>(path)); setErr(""); } catch (e) { setErr(fail(e)); } }, [path]);
  useEffect(() => { void reload(); if (!ms) return; const t = setInterval(() => void reload(), ms); return () => clearInterval(t); }, [reload, ms]);
  return { data, err, reload };
}

type Ai = { source: "plan" | "system" | null; message: string | null; used_percent: number | null };
/** Một dòng cho biết AI có sẵn không, để người dùng không phải cài đặt hay đoán. */
function AiLine({ refresh }: { refresh?: unknown }) {
  const { data, reload } = usePoll<Ai>("/ai/status");
  useEffect(() => { void reload(); }, [refresh, reload]);
  if (!data) return null;
  const text = data.message ?? (data.source === "plan" ? "AI sẵn sàng, dùng gói cá nhân của bạn."
    : data.source === "system" ? `AI sẵn sàng${data.used_percent === null ? "." : `, đã dùng ${data.used_percent}% hạn mức tháng này.`}`
    : "AI chưa được bật. Hệ thống vẫn tìm điều khoản và kiểm hiệu lực văn bản.");
  return <p className={data.message ? "msg warning" : "muted"} data-testid="ai-line">{text}</p>;
}

export function Msg({ ok, err }: { ok?: string; err?: string }) {
  return <>{ok && <div className="msg good">{ok}</div>}{err && <div className="msg bad">{err}</div>}</>;
}

// ---- Hỏi đáp ------------------------------------------------------------------------------
type Answer = { answer: string; model: string | null; grounded: boolean; confidence: number; citations: { chunk_id: number; quote: string }[]; rejected_citations: number; sources: { chunk_id: number; label: string; text: string; doc_number: string | null; note: string | null }[]; technical_sources: TechnicalSource[]; technical_note: string | null };
/** Đoạn văn bản; các dòng dạng "| ô | ô |" hiện thành bảng, cuộn ngang được trên điện thoại. */
export function Passage({ text }: { text: string }) {
  const blocks: { table: boolean; lines: string[] }[] = [];
  for (const line of text.split("\n")) {
    const table = /^\|.*\|$/.test(line);
    if (blocks[blocks.length - 1]?.table !== table) blocks.push({ table, lines: [] });
    blocks[blocks.length - 1].lines.push(line);
  }
  const cells = (line: string) => line.slice(1, -1).split(/(?<!\\)\|/).map((c) => c.replace(/\\\|/g, "|").trim());
  return <>{blocks.map((b, i) => {
    if (!b.table || b.lines.length < 3 || !/^[|\s:-]+$/.test(b.lines[1])) return <pre key={i}>{b.lines.join("\n")}</pre>;
    const [head, , ...rows] = b.lines;
    return <div className="scroll passage" key={i} tabIndex={0} role="region" aria-label="Bảng, cuộn ngang để xem hết"><table>
      <thead><tr>{cells(head).map((c, j) => <th key={j}>{c}</th>)}</tr></thead>
      <tbody>{rows.map((r, k) => <tr key={k}>{cells(r).map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody>
    </table></div>;
  })}</>;
}

export function Ask() {
  const [q, setQ] = useState(""); const [at, setAt] = useState(""); const [res, setRes] = useState<Answer | null>(null);
  const [busy, setBusy] = useState(false); const [err, setErr] = useState(""); const [sent, setSent] = useState<Record<number, string>>({}); const [technical, setTechnical] = useState(false);
  async function submit() {
    setBusy(true); setErr(""); setRes(null); setSent({});
    try { setRes(await postJson<Answer>("/qa/ask", { question: q, at_date: at || null, include_technical: technical })); } catch (e) { setErr(fail(e)); }
    setBusy(false);
  }
  async function vote(chunk_id: number, label: "positive" | "negative") {
    try { await postJson("/feedback", { kind: "retrieval", label, query: q, chunk_id }); setSent((s) => ({ ...s, [chunk_id]: label })); } catch (e) { setErr(fail(e)); }
  }
  return (
    <div className="card">
      <h2>Hỏi đáp tiêu chuẩn có trích dẫn</h2>
      <AiLine refresh={res} />
      <textarea value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ví dụ: Bề rộng một làn xe tối thiểu đối với đường cấp III là bao nhiêu?" />
      <div className="row"><div><label>Áp dụng tại ngày (tuỳ chọn)</label><input type="date" value={at} onChange={(e) => setAt(e.target.value)} /></div>
        <button className="p" disabled={busy || q.trim().length < 3} onClick={submit}>{busy ? "Đang tra cứu…" : "Hỏi"}</button></div>
      <label className="check"><input type="checkbox" checked={technical} onChange={(e) => setTechnical(e.target.checked)} /> Xem thêm tài liệu kỹ thuật tham khảo</label>
      <Msg err={err} />
      {res && (<>
        <h3>Trả lời {res.grounded ? <Badge v="ok" text={`có căn cứ · ${Math.round(res.confidence * 100)}%`} /> : <Badge v="warning" text="chưa có câu trả lời" />}</h3>
        <p>{res.answer}</p>
        {res.model && <p className="muted">Do {res.model} viết từ các điều khoản bên dưới. Hãy đọc điều khoản gốc trước khi dùng.</p>}
        {res.rejected_citations > 0 && <p className="muted">{res.rejected_citations} trích dẫn không khớp nguyên văn đã bị loại.</p>}
        {res.citations.map((c, i) => <div className="quote" key={i}>“{c.quote}” <span className="muted">— đoạn #{c.chunk_id}</span></div>)}
        <h3>Căn cứ pháp luật và tiêu chuẩn</h3>
        {res.sources.length === 0 && <p className="muted">Không có đoạn nào.</p>}
        {res.sources.map((s) => (<div className="card" key={s.chunk_id}><b>{s.doc_number && `${s.doc_number} · `}{s.label}</b> <span className="muted">#{s.chunk_id}</span>{s.note && <p className="msg warning">{s.note}</p>}<Passage text={s.text} />
          <p><button className="s" disabled={!!sent[s.chunk_id]} onClick={() => vote(s.chunk_id, "positive")}>👍 Đúng</button>{" "}
            <button className="s" disabled={!!sent[s.chunk_id]} onClick={() => vote(s.chunk_id, "negative")}>👎 Sai</button> {sent[s.chunk_id] && <span className="muted">đã ghi nhận</span>}</p></div>))}
        {(res.technical_sources.length > 0 || res.technical_note) && <TechnicalResults sources={res.technical_sources} note={res.technical_note} />}
      </>)}
    </div>
  );
}

// ---- Rà soát ------------------------------------------------------------------------------
type Finding = { id: number; severity: string; category: string; message: string; evidence: string | null; clause: string | null; location: string | null; feedback: string | null };
type Run = { id: number; at_date: string; summary: Record<string, number>; findings: Finding[] };
export function Review({ canWrite }: { canWrite: boolean }) {
  const runs = usePoll<{ id: number; at_date: string; created_at: string; summary: Record<string, number> | null }[]>("/reviews", 5000);
  const [file, setFile] = useState<File | null>(null); const [at, setAt] = useState(""); const [conf, setConf] = useState(false);
  const [run, setRun] = useState<Run | null>(null); const [ok, setOk] = useState(""); const [err, setErr] = useState("");
  async function submit() {
    setErr(""); setOk("");
    const f = new FormData(); f.append("file", file!); if (at) f.append("at_date", at); f.append("confidential", String(conf));
    try { const r = await postForm<{ job_id: number }>("/reviews", f); setOk(`Đã gửi rà soát (tác vụ #${r.job_id}); kết quả sẽ xuất hiện trong danh sách bên dưới.`); setFile(null); } catch (e) { setErr(fail(e)); }
  }
  async function open(id: number) { setErr(""); try { setRun(await get<Run>(`/reviews/${id}`)); } catch (e) { setErr(fail(e)); } }
  async function vote(f: Finding, label: "positive" | "negative") {
    try { await postJson("/feedback", { kind: "finding", label, finding_id: f.id }); if (run) await open(run.id); } catch (e) { setErr(fail(e)); }
  }
  async function exp(fmt: "docx" | "xlsx") { try { download(await request<Blob>(`/reviews/${run!.id}/export?fmt=${fmt}`), `ra-soat-${run!.id}.${fmt}`); } catch (e) { setErr(fail(e)); } }
  return (<>
    {canWrite && <div className="card"><h2>Rà soát hồ sơ thiết kế / dự toán</h2>
      <AiLine refresh={runs.data?.length} />
      <div className="row"><div className="grow"><label>Tệp PDF hoặc Word</label><input type="file" accept=".pdf,.docx" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></div>
        <div><label>Áp dụng hiệu lực tại ngày</label><input type="date" value={at} onChange={(e) => setAt(e.target.value)} /></div>
        <label style={{ display: "flex", gap: 6, alignItems: "center" }}><input type="checkbox" checked={conf} onChange={(e) => setConf(e.target.checked)} />Hồ sơ mật (không gửi nội dung cho AI)</label>
        <button className="p" disabled={!file} onClick={submit}>Rà soát</button></div><Msg ok={ok} err={err} /></div>}
    <div className="card"><h2>Các lần rà soát</h2>
      <div className="scroll"><table><thead><tr><th>#</th><th>Ngày áp dụng</th><th>Lỗi</th><th>Cảnh báo</th><th /></tr></thead><tbody>
        {runs.data?.map((r) => <tr key={r.id}><td>{r.id}</td><td>{r.at_date}</td><td>{r.summary?.errors ?? "-"}</td><td>{r.summary?.warnings ?? "-"}</td><td><button className="s" onClick={() => open(r.id)}>Xem</button></td></tr>)}
      </tbody></table></div></div>
    {run && <div className="card"><h2>Kết quả rà soát #{run.id}</h2>
      <p><button className="s" onClick={() => exp("docx")}>Tải Word</button> <button className="s" onClick={() => exp("xlsx")}>Tải Excel</button>
        <span className="muted"> · Công cụ hỗ trợ; người có chuyên môn xác nhận kết luận.</span></p>
      <div className="scroll"><table><thead><tr><th>Mức</th><th>Nhóm</th><th>Nội dung</th><th>Căn cứ / vị trí</th><th>Phản hồi</th></tr></thead><tbody>
        {run.findings.map((f) => <tr key={f.id}><td><Badge v={f.severity} text={SEV[f.severity]} /></td><td>{CAT[f.category] ?? f.category}</td>
          <td>{f.message}{f.evidence && <div className="muted">Trong hồ sơ: {f.evidence}</div>}</td><td>{f.clause}<div className="muted">{f.location}</div></td>
          <td>{f.feedback ? <Badge v={f.feedback === "accepted" ? "ok" : "failed"} text={f.feedback === "accepted" ? "chấp nhận" : "bác bỏ"} /> : <>
            <button className="s" onClick={() => vote(f, "positive")}>✔</button> <button className="s" onClick={() => vote(f, "negative")}>✖</button></>}</td></tr>)}
        {run.findings.length === 0 && <tr><td colSpan={5}>Không phát hiện vấn đề.</td></tr>}
      </tbody></table></div></div>}
  </>);
}

// ---- Kho văn bản --------------------------------------------------------------------------
type Doc = { id: number; doc_number: string | null; doc_type: string; title: string | null; needs_ocr: boolean; page_count: number };
export function Corpus({ canWrite, isAdmin }: { canWrite: boolean; isAdmin: boolean }) {
  const docs = usePoll<Doc[]>("/documents", 5000);
  const [file, setFile] = useState<File | null>(null); const [source, setSource] = useState(""); const [number, setNumber] = useState(""); const [lic, setLic] = useState("");
  const [conf, setConf] = useState(false); const [ok, setOk] = useState(""); const [err, setErr] = useState("");
  const [chunks, setChunks] = useState<{ id: number; label: string; text: string; page_from: number }[] | null>(null);
  async function submit() {
    setErr(""); setOk("");
    const f = new FormData(); f.append("file", file!); f.append("source", source); if (number.trim()) f.append("doc_number", number.trim()); if (lic) f.append("license", lic); f.append("confidential", String(conf));
    try { const r = await postForm<{ job_id: number }>("/corpus/upload", f); setOk(`Đã nạp (tác vụ #${r.job_id}). Xem lại số hiệu ở bảng dưới.`); setFile(null); setNumber(""); } catch (e) { setErr(fail(e)); }
  }
  return (<>
    {canWrite && <div className="card"><h2>Nạp văn bản (TCVN, QCVN, Luật, Nghị định, Thông tư)</h2>
      <p className="muted">Chỉ nạp bản có nguồn hợp pháp; bắt buộc ghi rõ nguồn.</p>
      <div className="row"><div className="grow"><label>Tệp PDF/Word</label><input type="file" accept=".pdf,.docx" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></div>
        <div className="grow"><label>Nguồn (URL / nơi mua)</label><input style={{ width: "100%" }} value={source} onChange={(e) => setSource(e.target.value)} /></div>
        <div><label>Số hiệu (để trống thì tự đọc)</label><input placeholder="32/2026/TT-BXD" value={number} onChange={(e) => setNumber(e.target.value)} /></div>
        <div><label>Giấy phép / bản quyền</label><input value={lic} onChange={(e) => setLic(e.target.value)} /></div>
        <label style={{ display: "flex", gap: 6, alignItems: "center" }}><input type="checkbox" checked={conf} onChange={(e) => setConf(e.target.checked)} />Nội bộ</label>
        <button className="p" disabled={!file || source.trim().length < 3} onClick={submit}>Nạp</button></div><Msg ok={ok} err={err} /></div>}
    <div className="card"><h2>Văn bản trong kho</h2>
      <div className="scroll"><table><thead><tr><th>Số hiệu</th><th>Loại</th><th>Tiêu đề</th><th>Trang</th><th /></tr></thead><tbody>
        {docs.data?.map((d) => <tr key={d.id}><td>{d.doc_number ?? <Badge v="warning" text="chưa rõ, nạp lại và ghi số hiệu" />}</td><td>{d.doc_type}</td><td>{d.title}{d.needs_ocr && <> <Badge v="warning" text="bản quét" /></>}</td><td>{d.page_count}</td>
          <td><button className="s" onClick={async () => setChunks(await get(`/documents/${d.id}/chunks`))}>Xem đoạn</button></td></tr>)}
      </tbody></table></div></div>
    <TechnicalStore canWrite={canWrite} isAdmin={isAdmin} />
    {chunks && <div className="card"><h2>Các đoạn ({chunks.length})</h2>{chunks.map((c) => <div key={c.id} style={{ marginBottom: 10 }}><b>{c.label}</b> <span className="muted">trang {c.page_from} · #{c.id}</span><Passage text={c.text} /></div>)}</div>}
  </>);
}

// ---- Hiệu lực -----------------------------------------------------------------------------
type Res = { key: string; found: boolean; status: string; severity: string; message: string; replaced_by_chain: string[]; current: string | null };
export function Validity({ canWrite }: { canWrite: boolean }) {
  const list = usePoll<{ key: string; title: string | null; status: string; effective_date: string | null; note: string | null }[]>("/validity/docs");
  const [ref, setRef] = useState(""); const [at, setAt] = useState(""); const [res, setRes] = useState<Res | null>(null);
  const [docsCsv, setDocsCsv] = useState<File | null>(null); const [relCsv, setRelCsv] = useState<File | null>(null);
  const [ok, setOk] = useState(""); const [err, setErr] = useState("");
  async function check() { setErr(""); try { setRes(await get<Res>(`/validity/resolve?ref=${encodeURIComponent(ref)}${at ? `&at=${at}` : ""}`)); } catch (e) { setErr(fail(e)); } }
  async function imp() {
    setErr(""); setOk(""); const f = new FormData(); if (docsCsv) f.append("docs", docsCsv); if (relCsv) f.append("relations", relCsv);
    try { const r = await postForm<Record<string, { created: number; updated: number; errors: [number, string][] }>>("/validity/import", f);
      setOk(Object.entries(r).map(([k, v]) => `${k}: +${v.created} mới, ${v.updated} cập nhật, ${v.errors.length} dòng lỗi${v.errors.length ? ` (${v.errors.slice(0, 3).map(([l, m]) => `dòng ${l}: ${m}`).join("; ")})` : ""}`).join(" | ")); await list.reload();
    } catch (e) { setErr(fail(e)); }
  }
  return (<>
    <div className="card"><h2>Kiểm tra hiệu lực một văn bản</h2>
      <div className="row"><div className="grow"><label>Số hiệu</label><input style={{ width: "100%" }} value={ref} onChange={(e) => setRef(e.target.value)} placeholder="TCVN 4054:2005, Nghị định 10/2021/NĐ-CP…" /></div>
        <div><label>Tại ngày</label><input type="date" value={at} onChange={(e) => setAt(e.target.value)} /></div><button className="p" disabled={!ref.trim()} onClick={check}>Kiểm tra</button></div>
      {res && <p><Badge v={res.severity === "ok" ? "ok" : res.severity} text={res.severity === "ok" ? "hiệu lực" : res.severity === "error" ? "hết hiệu lực" : "lưu ý"} /> {res.message}</p>}
      <Msg err={err} /></div>
    {canWrite && <div className="card"><h2>Nạp danh mục & quan hệ thay thế (CSV)</h2>
      <div className="row"><div><label>Văn bản (docs.csv)</label><input type="file" accept=".csv" onChange={(e) => setDocsCsv(e.target.files?.[0] ?? null)} /></div>
        <div><label>Quan hệ (relations.csv)</label><input type="file" accept=".csv" onChange={(e) => setRelCsv(e.target.files?.[0] ?? null)} /></div>
        <button className="p" disabled={!docsCsv && !relCsv} onClick={imp}>Nạp</button></div><Msg ok={ok} /></div>}
    <div className="card"><h2>Danh mục văn bản ({list.data?.length ?? 0})</h2>
      <div className="scroll"><table><thead><tr><th>Số hiệu</th><th>Tiêu đề</th><th>Trạng thái</th><th>Hiệu lực từ</th><th>Ghi chú</th></tr></thead><tbody>
        {list.data?.map((d) => <tr key={d.key}><td>{d.key}</td><td>{d.title}</td><td>{d.status}</td><td>{d.effective_date}</td><td className="muted">{d.note}</td></tr>)}</tbody></table></div></div>
  </>);
}

// ---- Chỉ mục & Eval -----------------------------------------------------------------------
type Ver = { id: number; status: string; n_chunks: number; embedder: string; created_at: string; eval: Record<string, number> | null };
export function Eval({ canWrite, isAdmin }: { canWrite: boolean; isAdmin: boolean }) {
  const vers = usePoll<Ver[]>("/index/versions", 5000);
  const [golden, setGolden] = useState<File | null>(null); const [k, setK] = useState(5); const [ok, setOk] = useState(""); const [err, setErr] = useState("");
  const run = async (fn: () => Promise<unknown>, msg: string) => { setErr(""); setOk(""); try { await fn(); setOk(msg); await vers.reload(); } catch (e) { setErr(fail(e)); } };
  const fmt = (v?: number) => (v === undefined ? "—" : v.toFixed(3));
  const waiting = isAdmin && vers.data && !vers.data.some((v) => v.status === "active") ? vers.data.filter((v) => v.status === "ready").sort((a, b) => b.id - a.id)[0] : undefined;
  return (<>
    {waiting && <div className="card" data-testid="kho-cho-dung"><h2>Kho văn bản đã tải xong, chưa dùng</h2>
      <p>Có {waiting.n_chunks} đoạn chờ bạn duyệt. Bấm nút dưới đây thì mục Hỏi đáp mới tra cứu được.</p>
      <button className="p" onClick={() => run(() => request(`/index/${waiting.id}/promote`, { method: "POST" }), "Đã bắt đầu dùng. Mở mục Hỏi đáp để tra cứu.")}>Dùng kho văn bản này</button></div>}
    <div className="card"><h2>Phiên bản chỉ mục</h2>
      {canWrite && <p><button className="p" onClick={() => run(() => request("/index/reindex", { method: "POST" }), "Đã đưa re-index vào hàng đợi.")}>Re-index kho văn bản</button></p>}
      {canWrite && <div className="row"><div><label>Golden set (JSONL)</label><input type="file" accept=".jsonl,.json,.txt" onChange={(e) => setGolden(e.target.files?.[0] ?? null)} /></div>
        <div><label>k</label><input type="number" min={1} max={20} value={k} onChange={(e) => setK(+e.target.value)} style={{ width: 70 }} /></div></div>}
      <Msg ok={ok} err={err} />
      <div className="scroll"><table><thead><tr><th>#</th><th>Trạng thái</th><th>Đoạn</th><th>Embedder</th><th>hit@k</th><th>MRR</th><th /></tr></thead><tbody>
        {vers.data?.map((v) => { const hk = v.eval ? Object.keys(v.eval).find((x) => x.startsWith("hit@")) : undefined;
          return <tr key={v.id}><td>{v.id}</td><td><Badge v={v.status === "active" ? "ok" : "queued"} text={v.status} /></td><td>{v.n_chunks}</td><td>{v.embedder}</td>
            <td>{hk ? `${hk}: ${fmt(v.eval![hk])}` : "—"}</td><td>{fmt(v.eval?.mrr)}</td>
            <td>{canWrite && <button className="s" disabled={!golden} onClick={() => { const f = new FormData(); f.append("golden", golden!); f.append("k", String(k)); void run(() => postForm(`/index/${v.id}/evaluate`, f), "Đã gửi đánh giá — xem kết quả; admin bấm Promote để áp dụng.") }}>Đánh giá</button>}{" "}
              {isAdmin && v.status !== "active" && <button className="s" onClick={() => run(() => request(`/index/${v.id}/promote`, { method: "POST" }), `Đã promote #${v.id}.`)}>Promote</button>}</td></tr>; })}
      </tbody></table></div>
      <p className="muted">Hệ thống đề xuất Promote khi chưa có bản đang dùng hoặc khi cả hit@k và MRR đều không giảm.</p></div>
  </>);
}

// ---- Tác vụ -------------------------------------------------------------------------------
export function Jobs() {
  const jobs = usePoll<Job[]>("/jobs", 3000);
  return (<div className="card"><h2>Tác vụ nền</h2><div className="scroll"><table><thead><tr><th>#</th><th>Loại</th><th>Trạng thái</th><th>Lần</th><th>Kết quả / lỗi</th></tr></thead><tbody>
    {jobs.data?.map((j) => <tr key={j.id}><td>{j.id}</td><td>{j.kind}</td><td><Badge v={j.status} /></td><td>{j.attempts}</td>
      <td className="muted">{j.error ? j.error.slice(-160) : j.result ? JSON.stringify(j.result).slice(0, 160) : ""}</td></tr>)}</tbody></table></div></div>);
}
