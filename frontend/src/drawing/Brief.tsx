// Dựng cầu vượt mới từ một câu: đọc câu, xem lại từng số, chọn hai điểm trên bản đồ rồi dựng. Máy chủ đọc câu và tính.
import { useEffect, useRef, useState } from "react";
import { postJson, request } from "../api";
import type { BridgeDeclaration } from "./bridge";
import type { XY } from "./trace";

type Fields = { spans: number[]; lanes: number; lane_width: number; shoulder_width: number; median_width: number; speed: number;
  clearance: number | null; deck_depth: number; grade_pct: number; ground_m: number };
type Reply = { fields: Fields; said: string[]; place: string; unread: string[]; by: "rules" | "ai" };
export type BriefPlan = { needed_m: number; length_m: number | null; grade_pct: number; crest_m: number; sketch: unknown; bridge: BridgeDeclaration | null };
type Preset = { id: string; label: string; value_m: number; source: string; verified_by: string | null };
type Key = keyof Fields;

const labels: [Key, string][] = [
  ["clearance", "Tĩnh không dưới cầu (m)"], ["spans", "Các nhịp (m)"], ["lanes", "Số làn mỗi chiều"], ["lane_width", "Bề rộng làn (m)"],
  ["shoulder_width", "Lề mỗi bên (m)"], ["median_width", "Dải phân cách (m)"], ["speed", "Tốc độ thiết kế (km/h)"],
  ["deck_depth", "Chiều cao dầm (m)"], ["grade_pct", "Dốc dọc lớn nhất (%)"], ["ground_m", "Cao độ mặt đất (m)"],
];
const vn = (v: number, digits = 2) => v.toLocaleString("vi-VN", { maximumFractionDigits: digits, useGrouping: false });
const num = (v: string) => v.trim() ? Number(v.trim().replace(",", ".")) : NaN;
const problem = (e: unknown) => e instanceof Error && !(e instanceof TypeError) ? e.message : "Không kết nối được máy chủ. Hãy thử lại.";
const examples = ["Cầu vượt 5 nhịp, nhịp giữa 50 m, nhịp biên 30 m, 4 làn xe, tĩnh không 4,75 m", "Cầu vượt 3 nhịp 30 m, 2 làn mỗi chiều, tốc độ 60 km/h"];

export function useBrief(crs: string, points: XY[]) {
  const [text, setText] = useState("");
  const [reply, setReply] = useState<Reply>();
  const [values, setValues] = useState<Record<Key, string>>();
  const [edited, setEdited] = useState<Set<Key>>(new Set());
  const [made, setMade] = useState<{ key: string; plan: BriefPlan }>();
  const [error, setError] = useState("");
  const [reading, setReading] = useState(false);
  const [agreed, setAgreed] = useState("");
  const turn = useRef(0);
  // Bản tính và lời xác nhận chỉ có giá trị với đúng bộ số liệu và vị trí này, đổi một số là hết hiệu lực ngay.
  const key = JSON.stringify([values, crs, points]);
  const plan = made?.key === key ? made.plan : undefined, confirmed = agreed === key;
  const setConfirmed = (yes: boolean) => setAgreed(yes ? key : "");

  async function read(sentence = text) {
    if (!sentence.trim()) return;
    const mine = ++turn.current;
    setText(sentence); setReading(true); setError("");
    try {
      const next = await postJson<Reply>("/drawing/brief", { text: sentence });
      if (mine !== turn.current) return;
      const f = next.fields;
      setReply(next); setEdited(new Set());
      setValues(Object.fromEntries(labels.map(([k]) => [k, k === "spans" ? f.spans.map(v => vn(v)).join(" + ") : f[k] === null ? "" : vn(f[k] as number)])) as Record<Key, string>);
    } catch (e) { if (mine === turn.current) setError(problem(e)); }
    finally { if (mine === turn.current) setReading(false); }
  }
  function set(key: Key, value: string) { setValues(v => v && { ...v, [key]: value }); setEdited(s => new Set(s).add(key)); }
  function close() { turn.current++; setReply(undefined); setValues(undefined); setMade(undefined); setError(""); setReading(false); setConfirmed(false); setText(""); }

  useEffect(() => {
    if (!values) return;
    const spans = values.spans.split(/[+;\s]+/).filter(Boolean).map(num);
    const fields = Object.fromEntries(labels.map(([k]) => [k, k === "spans" ? spans : num(values[k])])) as unknown as Fields;
    if (!values.clearance.trim()) { setError(""); return; }
    const bad = labels.find(([k]) => k === "spans" ? !spans.length || spans.some(Number.isNaN) : Number.isNaN(fields[k]));
    if (bad) { setError(`${bad[1]}: hãy nhập số.`); return; }
    const abort = new AbortController(), timer = setTimeout(() => {
      request<BriefPlan>("/drawing/brief/plan", { method: "POST", headers: { "Content-Type": "application/json" }, signal: abort.signal,
        body: JSON.stringify({ fields, crs, points }) })
        .then(p => { setMade({ key, plan: p }); setError(""); }).catch(e => { if (!abort.signal.aborted) setError(problem(e)); });
    }, 300);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [key]);

  return { text, setText, reply, values, edited, plan, error, reading, confirmed, setConfirmed, read, set, close, open: !!values };
}
export type BriefState = ReturnType<typeof useBrief>;

/** Câu lệnh và bảng số liệu đã hiểu. */
export function BriefForm({ brief, busy, provinces, province, onProvince }: { brief: BriefState; busy: boolean; provinces: string[]; province: string; onProvince: (p: string) => void }) {
  const [presets, setPresets] = useState<Preset[]>([]);
  // Không tải được danh sách thì vẫn tự nhập được tĩnh không.
  useEffect(() => { request<Preset[]>("/drawing/clearance-presets").then(setPresets).catch(() => undefined); }, []);
  const { reply, values, edited } = brief;
  return <section className="card brief" aria-labelledby="brief-title" data-testid="brief">
    <h2 id="brief-title">Dựng cầu vượt từ một câu</h2>
    <form className="brief-line" onSubmit={e => { e.preventDefault(); void brief.read(); }}>
      <textarea aria-label="Mô tả cầu vượt" rows={2} maxLength={500} value={brief.text} disabled={busy} onChange={e => brief.setText(e.target.value)}
        onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void brief.read(); } }}
        placeholder="Ví dụ: cầu vượt 5 nhịp 30 m, 4 làn xe, tĩnh không 4,75 m"/>
      <button className="p" disabled={busy || brief.reading || !brief.text.trim()}>{brief.reading ? "Đang đọc…" : "Đọc câu"}</button>
    </form>
    {!values && <div className="brief-examples">{examples.map(t => <button key={t} type="button" className="s" disabled={busy || brief.reading} onClick={() => void brief.read(t)}>{t}</button>)}</div>}
    {brief.error && <p className="msg bad" role="alert">{brief.error}</p>}
    {reply && values && <>
      {reply.unread.length > 0 && <p className="msg warning" data-testid="brief-unread">Chưa hiểu: “{reply.unread.join("”, “")}”. Phần này không được đưa vào bản nháp.</p>}
      {reply.by === "ai" && <p className="msg info">AI đã đọc một phần câu này. Hãy kiểm lại từng số.</p>}
      <p>Xem lại từng số. Số ghi <strong>Giả định</strong> do hệ thống tạm chọn, không phải thiết kế.</p>
      <div className="brief-fields">{labels.map(([key, label]) => {
        const from = edited.has(key) ? "Bạn sửa" : reply.said.includes(key) ? "Trong câu" : key === "clearance" ? "Cần chọn" : "Giả định";
        return <label key={key}>{label} <small data-from={from}>{from}</small>
          <input inputMode={key === "spans" ? "text" : "decimal"} value={values[key]} disabled={busy} onChange={e => brief.set(key, e.target.value)}/></label>;
      })}
        <label>Khu vực<select value={province} disabled={busy} onChange={e => onProvince(e.target.value)}>{provinces.map(p => <option key={p}>{p}</option>)}</select></label>
      </div>
      {!values.clearance.trim() && <div className="msg info" data-testid="brief-clearance"><p>Đường bên dưới cầu là loại nào? Chọn để lấy tĩnh không theo quy chuẩn, hoặc tự nhập ở ô trên.</p>
        <div className="brief-examples">{presets.map(p => <button key={p.id} type="button" className="s" disabled={busy} title={p.source}
          onClick={() => brief.set("clearance", vn(p.value_m))}>{p.label}: {vn(p.value_m)} m</button>)}</div>
        {presets.length > 0 && <p className="muted">Nguồn: {presets[0].source.split(",")[0]}. Chưa có kỹ sư duyệt.</p>}</div>}
      <button type="button" className="s" disabled={busy} onClick={brief.close}>Bỏ bản nháp này</button>
    </>}
  </section>;
}

/** Cột cạnh bản đồ: khoảng cách hai điểm, xác nhận và nút dựng. */
export function BriefBuild({ brief, busy, points, onClear, onBuild }: { brief: BriefState; busy: boolean; points: XY[]; onClear: () => void; onBuild: (plan: BriefPlan) => void }) {
  const { plan, reply } = brief, ready = !!plan?.sketch && !!plan.bridge;
  return <fieldset disabled={busy} className="site-form"><h2>Chọn vị trí</h2>
    {reply?.place && <p>Bạn muốn đặt cầu <strong>{reply.place}</strong>. Hệ thống chưa tự tìm được địa điểm theo tên, nên hãy kéo bản đồ tới đó.</p>}
    <p>Chạm điểm đầu, rồi chạm điểm cuối của đoạn đường có cầu. Đỉnh cầu nằm giữa hai điểm. Bản nháp này là đường thẳng.</p>
    <div data-testid="brief-length">
      {!plan ? <p className="muted">{brief.values?.clearance.trim() ? "Đang chờ số liệu hợp lệ." : "Chọn tĩnh không trước để biết đoạn đường cần dài bao nhiêu."}</p> :
        <p className={plan.length_m !== null && !ready ? "msg warning" : ""}>Hai điểm cần cách nhau ít nhất <strong>{vn(Math.ceil(plan.needed_m), 0)} m</strong>
          {plan.length_m !== null && <>, đang cách nhau <strong>{vn(plan.length_m, 0)} m</strong></>}.{plan.length_m !== null && !ready && " Hãy chọn lại xa hơn, giảm số nhịp hoặc tăng dốc."}</p>}
      {ready && <p>Dốc lên cầu {vn(plan.grade_pct)} %, mặt cầu cao nhất ở cao độ {vn(plan.crest_m)} m.</p>}</div>
    {points.length > 0 && <button type="button" className="s" onClick={onClear}>Chọn lại hai điểm</button>}
    <label><input type="checkbox" checked={brief.confirmed} disabled={!ready} onChange={e => brief.setConfirmed(e.target.checked)}/> Tôi đã xem lại số liệu và vị trí.</label>
    <button type="button" className="p" data-testid="brief-build" disabled={!ready || !brief.confirmed} onClick={() => onBuild(plan!)}>Dựng 3D và kiểm tra</button>
  </fieldset>;
}
