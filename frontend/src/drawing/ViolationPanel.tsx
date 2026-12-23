import {sourceFor} from "./Library";
import { useEffect, useRef, useState } from "react";
import { request } from "../api";
import { exportReport, type Violation } from "./api";

const levels = { high: "Cao", medium: "Trung bình", low: "Thấp", info: "Thông tin" };
const number = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 3 });

function station(value: number): string {
  const metres = Math.round(Math.abs(value));
  return `Km ${value < 0 ? "-" : ""}${Math.floor(metres / 1000)}+${String(metres % 1000).padStart(3, "0")}`;
}

export function comparison({ measured, required }: Violation): string {
  return `Đo được ${number.format(measured.value)} ${measured.unit} · Yêu cầu ${required.op} ${number.format(required.value)} ${required.unit}`;
}

interface Explained { reason: string; fixes: string[]; note: string }

/** AI diễn giải một lỗi, chỉ gọi khi người dùng bấm. Đổi lỗi hoặc xử lý lại bản vẽ thì phần này được dựng lại. */
function Explain({ id, violation, ready }: { id: string; violation: Violation; ready: boolean | undefined }) {
  const [answer, setAnswer] = useState<Explained>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function ask() {
    setBusy(true); setError("");
    try { setAnswer(await request<Explained>(`/drawing/projects/${encodeURIComponent(id)}/violations/${encodeURIComponent(violation.id)}/explain`, { method: "POST" })); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  }
  if (ready === undefined) return null;
  if (!ready) return <p className="muted ai-explain">Hệ thống chưa nối AI nên chưa có phần giải thích thêm.</p>;
  return <div className="ai-explain" data-testid="ai-explain" aria-live="polite">
    {!answer && <><button type="button" disabled={busy} onClick={() => void ask()}>{busy ? "AI đang viết…" : "Nhờ AI giải thích và gợi ý sửa"}</button>
      <small>Số liệu của lỗi này được gửi tới nhà cung cấp AI. Tên dự án, tọa độ và tệp bản vẽ không được gửi.</small></>}
    {error && <p className="msg bad" role="alert">{error}</p>}
    {answer && <div className="msg info"><strong>AI giải thích</strong><p>{answer.reason}</p><strong>Hướng sửa để kỹ sư cân nhắc</strong>
      <ul>{answer.fixes.map(f => <li key={f}>{f}</li>)}</ul><small>{answer.note}</small></div>}
  </div>;
}

interface Props {
  id: string;
  violations: Violation[];
  /** Có ít nhất một luật đã được đánh giá. */
  evaluated: boolean;
  selected?: string;
  onSelect: (id: string) => void;
}

export function ViolationPanel({ id, violations, evaluated, selected, onSelect }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [ai, setAi] = useState<boolean>();
  useEffect(() => {
    if (!selected || ai !== undefined) return;
    request<{ source: string | null }>("/ai/status").then(s => setAi(s.source !== null)).catch(() => {});
  }, [selected, ai]);
  const active=useRef<HTMLButtonElement>(null);
  useEffect(()=>{active.current?.scrollIntoView({block:"nearest"});},[selected]);
  async function save() {
    setBusy(true);
    setError("");
    try { await exportReport(id); }
    catch { setError("Không tải được phiếu. Vui lòng thử lại."); }
    finally { setBusy(false); }
  }

  return <aside className="drawing-panel">
    <div className="drawing-heading">
      <strong>Vi phạm ({violations.length})</strong>
      <button className="p" data-testid="export-report" disabled={busy} onClick={save}>
        {busy ? "Đang tải…" : "Xuất phiếu"}
      </button>
    </div>
    {error && <div role="alert" className="msg bad">{error}</div>}
    <div className="drawing-list">
      {!violations.length && (evaluated
        ? <p className="msg info">Chưa có phát hiện trong phạm vi đã kiểm. Đây không phải kết luận đạt. Xem các luật chưa kiểm được ở bảng dưới.</p>
        : <p className="msg warning" role="alert"><strong>Chưa kiểm được luật nào.</strong> Không có vi phạm trong danh sách không có nghĩa là thiết kế đạt. Lý do của từng luật ở bảng dưới.</p>)}
      {violations.map(v => <div key={v.id}><button ref={selected===v.id?active:null} data-testid="violation-row"
        aria-pressed={selected === v.id} onClick={() => onSelect(v.id)}>
        <span><strong>{station(v.sta_from)}{v.sta_from !== v.sta_to && " – " + station(v.sta_to)}</strong>{" "}
          <span className={`badge ${v.severity === "high" ? "error" : "warning"}`}>{levels[v.severity]}</span>
        </span>
        <b>{v.id} · {v.rule_id} · {v.title}</b>
        <span>{v.rule_id==="G-ROW"?"Ngoài vùng đã khoanh":comparison(v)}</span>
        <span className="muted">{[v.citation.doc, v.citation.clause, v.citation.table].filter(Boolean).join(" · ") || "Đối chiếu hình học, chưa có căn cứ điều luật"}</span>
        {v.confidence === "needs_review" && <span className="badge warning">ngưỡng chưa xác minh</span>}
        {selected === v.id && <span>{v.explanation}</span>}
      </button>
      {selected===v.id&&sourceFor(v.citation.doc)&&<a className="reference" target="_blank" rel="noreferrer" href={sourceFor(v.citation.doc)}>Mở nguồn để đối chiếu ↗</a>}
      {selected===v.id&&<Explain key={v.id+v.explanation} id={id} violation={v} ready={ai}/>}
      </div>)}
    </div>
  </aside>;
}
