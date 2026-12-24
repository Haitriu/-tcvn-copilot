// Danh mục giấy tờ và bước pháp lý: người dùng khai loại dự án, đánh dấu mục đã có.
import { useEffect, useState } from "react";
import { request } from "../api";

type Mark = { state: "have" | "missing" | null; note: string };
interface Item {
  id: string; stage: string; title: string; note: string | null; need: "required" | "check" | "not_applicable";
  cites: { doc: string; title: string; url: string; at: string; page: number; quote: string }[];
  state: Mark["state"]; user_note: string;
}
interface Grades {
  doc: string; title: string; url: string; note: string;
  items: { name: string; grade_text: string; reasons: string[]; notes: string[]; at: string; pages: number[]; major: boolean | null }[];
}
interface Dossier {
  grades: Grades | null; suggested: Record<string, string>;
  version: string | null; updated_at: string | null; updated_by: string | null;
  questions: { id: string; label: string; basis: string; options: Record<string, string> }[];
  answers: Record<string, string>; items: Item[]; message: string; warnings: string[]; no_basis: string[];
}
const empty: Mark = { state: null, note: "" };

export function DossierPanel({ id, active, at }: { id: string; active: boolean; at: string }) {
  const [data, setData] = useState<Dossier>();
  const [marks, setMarks] = useState<Record<string, Mark>>({});
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [round, setRound] = useState(0);
  const url = `/drawing/projects/${encodeURIComponent(id)}/legal-dossier?at=${at}`;

  function show(next: Dossier) {
    setData(next);
    setMarks(Object.fromEntries(next.items.map(i => [i.id, { state: i.state, note: i.user_note }])));
    setDirty(false);
  }
  useEffect(() => {
    if (!active || !at) return;
    const abort = new AbortController();
    setError("");
    request<Dossier>(url, { signal: abort.signal, cache: "no-store" })
      // Đổi ngày khi đang đánh dấu dở: giữ phần đó và phiên bản cũ, để lúc lưu vẫn phát hiện người khác đã sửa.
      .then(next => dirty ? setData(old => ({ ...next, version: old ? old.version : next.version })) : show(next))
      .catch((e: Error) => { if (!abort.signal.aborted) setError(e.message); });
    return () => abort.abort();
  }, [url, active, round]);

  async function save(answers: Record<string, string>) {
    if (!data) return;
    setBusy(true); setError("");
    const kept = Object.fromEntries(Object.entries(marks).filter(([, m]) => m.state || m.note.trim()));
    try {
      show(await request<Dossier>(url, { method: "PUT", body: JSON.stringify({ answers, marks: kept, based_on: data.version }) }));
    } catch (e) { setError("Chưa lưu được: " + (e instanceof Error ? e.message : e)); }
    setBusy(false);
  }
  function mark(item: string, change: Partial<Mark>) {
    setMarks(old => ({ ...old, [item]: { ...(old[item] ?? empty), ...change } }));
    setDirty(true);
  }

  const shown = data?.items.filter(i => i.need !== "not_applicable") ?? [];
  const skipped = data?.items.filter(i => i.need === "not_applicable") ?? [];
  const stages = [...new Set(shown.map(i => i.stage))];
  return <section className="dossier" data-testid="dossier">
    <h3>Danh mục hồ sơ pháp lý</h3>
    {error && <div className="msg bad" role="alert">{error} <button type="button" className="secondary"
      onClick={() => { setDirty(false); setData(undefined); setRound(r => r + 1); }}>Tải lại</button></div>}
    {!data && !error && <p role="status">Đang tải danh mục…</p>}
    {data && <>
      <p>Trả lời các câu dưới đây để hệ thống lọc giấy tờ và bước cần có.</p>
      {data.grades && <div className="dossier-grades" data-testid="dossier-grades"><h4>Cấp công trình tính từ mô hình</h4>
        <ul>{data.grades.items.map(g => <li key={g.name} data-major={String(g.major)}><strong>{g.name}: {g.grade_text}</strong>
          {g.reasons.length > 0 && <span>{g.reasons.join("; ")}</span>}
          {g.notes.map(n => <small key={n}>{n}</small>)}
          <small>Căn cứ: {g.at}, trang {g.pages.join(", ")}</small></li>)}</ul>
        <small><a href={data.grades.url} target="_blank" rel="noreferrer">{data.grades.title} {data.grades.doc}</a>. {data.grades.note}</small></div>}
      <div className="dossier-questions">{data.questions.map(q => <label key={q.id}>{q.label}
        <select value={data.answers[q.id]} disabled={busy} onChange={e => void save({ ...data.answers, [q.id]: e.target.value })}>
          <option value="unknown">Chưa rõ</option>
          {Object.entries(q.options).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </select>{(q.options[data.answers[q.id]] ?? "").length > 32 && <span>{q.options[data.answers[q.id]]}</span>}<small>{q.basis}</small>
        {data.suggested[q.id] && <button type="button" className="secondary" disabled={busy}
          onClick={() => void save({ ...data.answers, [q.id]: data.suggested[q.id] })}>Chọn theo mô hình: {q.options[data.suggested[q.id]]}</button>}
      </label>)}</div>
      <p className="msg warning" data-testid="dossier-message">{data.message}{data.warnings.map(w => <small key={w}>{w}</small>)}</p>
      <fieldset disabled={busy} className="dossier-list">{stages.map(stage => <div key={stage}><h4>{stage}</h4><ul className="dossier-items">
        {shown.filter(i => i.stage === stage).map(i => {
          const m = marks[i.id] ?? empty;
          return <li key={i.id} data-item={i.id} data-need={i.need} data-state={m.state ?? "none"}>
            <div className="dossier-title"><strong>{i.title}</strong>
              <span className={"badge " + (i.need === "required" ? "warning" : "queued")}>{i.need === "required" ? "Cần có" : "Cần xác định"}</span></div>
            <div className="dossier-marks" role="group" aria-label={"Tình trạng: " + i.title}>
              {([["have", "Đã có"], ["missing", "Chưa có"]] as const).map(([state, text]) =>
                <button key={state} type="button" className="secondary" aria-pressed={m.state === state}
                  onClick={() => mark(i.id, { state: m.state === state ? null : state })}>{text}</button>)}
              <input aria-label={"Ghi chú: " + i.title} placeholder="Số hiệu, ngày, ghi chú" maxLength={300} value={m.note}
                onChange={e => mark(i.id, { note: e.target.value })}/>
            </div>
            {i.note && <small>{i.note}</small>}
            <details><summary>Căn cứ: {i.cites.map(c => `${c.at}, ${c.title}`).join("; ")}</summary>
              {i.cites.map(c => <blockquote key={c.doc + c.at}>“{c.quote}”
                <footer><a href={c.url} target="_blank" rel="noreferrer">{c.title} {c.doc}</a>, {c.at}, trang {c.page} của tệp</footer>
              </blockquote>)}</details>
          </li>;
        })}</ul></div>)}</fieldset>
      <div className="dossier-save"><button type="button" disabled={!dirty || busy} onClick={() => void save(data.answers)}>
        {busy ? "Đang lưu…" : dirty ? "Lưu đánh dấu" : "Đã lưu"}</button>
        {data.updated_at && <small>Lần lưu gần nhất: {new Date(data.updated_at).toLocaleString("vi-VN")}, {data.updated_by}</small>}</div>
      {skipped.length > 0 && <details><summary>{skipped.length} mục không áp dụng theo khai báo</summary>
        <ul>{skipped.map(i => <li key={i.id}>{i.title}</li>)}</ul></details>}
      <h4>Chưa có căn cứ trong kho</h4>
      <p>Các phần sau có thể vẫn bắt buộc, nhưng hệ thống chưa có văn bản để lập danh mục:</p>
      <ul>{data.no_basis.map(n => <li key={n}>{n}</li>)}</ul>
    </>}
  </section>;
}
