import { useEffect, useMemo, useRef, useState } from "react";
import { postJson, request } from "../api";
import type { Drawing } from "./api";
import { downloadIfc, loadBridge, projectPath, type Barrier, type BridgeDeclaration, type BridgeEnd, type BridgeFile, type BridgeState, type GirderShape } from "./bridge";
import { metres, ProfileChart, profileAt } from "./ProfileChart";

type Declared = BridgeState & { sta_from: number; sta_to: number; parts: Record<string, number>; warnings: string[] };

// `shape`, `detail` và `barrier` không có ô nhập ở đây, chỉ được giữ nguyên để lưu lại không làm mất.
type SpanRow = { count: string; length: string; type: string; depth: string; shape?: GirderShape | null };
type PartKey = "pier" | "abutment" | "approach_start" | "approach_end";
type PartRow = { type: string; along: string; across: string; detail?: object };
type Draft = { id: string; sta: string; ground: string; spans: SpanRow[]; parts: Record<PartKey, PartRow>; barrier?: Barrier | null; assumed?: boolean };

const parts: [PartKey, string][] = [["pier", "Trụ giữa nhịp"], ["abutment", "Mố hai đầu"],
  ["approach_start", "Cầu dẫn đầu"], ["approach_end", "Cầu dẫn cuối"]];
const partNames: Record<string, string> = { deck: "nhịp", pier: "trụ", abutment: "mố", approach: "đoạn cầu dẫn", barrier: "lan can", footing: "bệ", pile: "cọc" };
const noPart: PartRow = { type: "", along: "", across: "" };
const noSpan: SpanRow = { count: "1", length: "", type: "", depth: "" };
const empty: Draft = { id: "C1", sta: "", ground: "", spans: [noSpan],
  parts: { pier: noPart, abutment: noPart, approach_start: noPart, approach_end: noPart } };

const num = (value: string) => value.trim() && Number.isFinite(Number(value)) ? Number(value) : null;
const text = (value: number | null | undefined) => value === null || value === undefined ? "" : String(value);
const message = (e: unknown) => !(e instanceof Error) || e instanceof TypeError ? "Không kết nối được máy chủ."
  : e.message.startsWith("[") ? "Số liệu chưa đúng định dạng. Kiểm tra lại các ô đã nhập." : e.message;

/** Dòng trống hoàn toàn nghĩa là không có bộ phận đó; nhập dở thì gửi lên để máy chủ báo thiếu gì. */
function toForm(d: Draft): BridgeDeclaration {
  const end = (key: PartKey): BridgeEnd | null => {
    const p = d.parts[key];
    return p.type.trim() || p.along.trim() ? { ...p.detail, type: p.type, length: num(p.along) } : null;
  };
  const pier = d.parts.pier;
  return {
    id: d.id, sta_from: num(d.sta), ground_m: num(d.ground),
    spans: d.spans.flatMap(s => Array.from({ length: Math.min(200, Math.max(1, Math.floor(num(s.count) ?? 1))) },
      () => ({ length: num(s.length), girder_type: s.type, deck_depth: num(s.depth), shape: s.shape }))),
    pier: pier.type.trim() || pier.along.trim() || pier.across.trim()
      ? { ...pier.detail, type: pier.type, along: num(pier.along), across: num(pier.across) } : null,
    abutment: end("abutment"), approach_start: end("approach_start"), approach_end: end("approach_end"),
    barrier: d.barrier, assumed: d.assumed,
  };
}

function toDraft(f: BridgeDeclaration): Draft {
  const spans: SpanRow[] = [];
  for (const s of f.spans) {
    const last = spans[spans.length - 1], row = { length: text(s.length), type: s.girder_type, depth: text(s.deck_depth), shape: s.shape };
    if (last && last.length === row.length && last.type === row.type && last.depth === row.depth
      && JSON.stringify(last.shape) === JSON.stringify(row.shape)) last.count = String(Number(last.count) + 1);
    else spans.push({ count: "1", ...row });
  }
  const end = (e: BridgeEnd | null): PartRow => {
    if (!e) return noPart;
    const { type, length, ...detail } = e;
    return { type, along: text(length), across: "", detail };
  };
  const pier = () => {
    if (!f.pier) return noPart;
    const { type, along, across, ...detail } = f.pier;
    return { type, along: text(along), across: text(across), detail };
  };
  return { id: f.id, sta: text(f.sta_from), ground: text(f.ground_m), spans, barrier: f.barrier, assumed: f.assumed, parts: {
    pier: pier(),
    abutment: end(f.abutment), approach_start: end(f.approach_start), approach_end: end(f.approach_end),
  } };
}

/** `version` tăng mỗi khi Xưởng 3D lưu cầu: lấy lại số liệu và hình mới. */
export function BridgeForm({ id, drawing, bridge, version, onBridge, onStudio }: {
  id: string; drawing: Drawing; bridge: BridgeFile | null; version: number; onBridge: (file: BridgeFile | null) => void; onStudio: () => void;
}) {
  const base = projectPath(id) + "/infra";
  const [draft, setDraft] = useState<Draft>(empty);
  const [state, setState] = useState<BridgeState>();
  const [done, setDone] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const call = useRef<AbortController>();
  const loaded = useRef(-1);
  const { alignment, typical_sections } = drawing.model;
  const last = alignment.horizontal[alignment.horizontal.length - 1];
  const end = last ? last.sta_start + last.length : 0;
  const missing = alignment.vertical.length < 2 ? "trắc dọc" : !typical_sections.length ? "mặt cắt ngang" : "";

  async function show(next: BridgeState, signal: AbortSignal) {
    const file = await loadBridge(id, next.bridges[0], next.declaration?.form.ground_m ?? undefined, signal);
    if (next.declaration && !next.road_changed) {
      if (next.declaration.form.id === file.id) file.declaration = next.declaration.form;
      // Chỉ để nhìn cho đúng: thiếu tệp này thì vẫn hiện thân đường đầy đủ.
      file.road = await request<Blob>(base + "/road.glb", { signal, cache: "no-store" }).catch(() => undefined);
    }
    if (next.note) file.warnings = [next.note, file.warnings].filter(Boolean).join(" | ");
    if (!signal.aborted) onBridge(file);
  }

  // Mở dự án đã lưu, hoặc tuyến vừa chạy lại: hiện cầu đang có và báo nếu tuyến đã đổi.
  useEffect(() => {
    const controller = new AbortController();
    call.current?.abort();
    call.current = controller;
    void request<BridgeState>(base + "/bridge", { signal: controller.signal }).then(async next => {
      if (controller.signal.aborted) return;
      const first = loaded.current !== version;
      loaded.current = version;
      setState(next);
      if (first && next.declaration) setDraft(toDraft(next.declaration.form));
      if (next.placed && next.bridges.length && (first || next.road_changed)) await show(next, controller.signal);
    }).catch(e => { if (!controller.signal.aborted) setError(message(e)); });
    // Hủy cả lần dựng cầu đang chờ: phản hồi trễ không được hiện lên dự án khác.
    return () => call.current?.abort();
  }, [id, drawing, version]);

  async function build() {
    const controller = new AbortController();
    call.current?.abort();
    call.current = controller;
    setBusy("Đang dựng cầu…"); setError(""); setDone(""); setWarnings([]);
    try {
      const result = await postJson<Declared>(base + "/bridge", toForm(draft));
      if (controller.signal.aborted) return;
      setState(result);
      setWarnings(result.warnings);
      await show(result, controller.signal);
      if (controller.signal.aborted) return;
      setDone(`Đã dựng cầu ${result.bridges[0]}, lý trình ${metres(result.sta_from, 2)} đến ${metres(result.sta_to, 2)} m: `
        + Object.entries(result.parts).map(([k, n]) => `${n} ${partNames[k] ?? k}`).join(", ") + ". Có thể sang thẻ Giao cắt.");
    } catch (e) { if (!controller.signal.aborted) setError(message(e)); }
    finally { if (!controller.signal.aborted) setBusy(""); }
  }

  async function ifc() {
    setBusy("Đang xuất IFC…"); setError(""); setDone("");
    try {
      setWarnings(await downloadIfc(id, bridge?.ground));
      setDone("Đã tải tệp IFC 4.3.");
    } catch (e) { setError(message(e)); }
    finally { setBusy(""); }
  }

  const form = useMemo(() => toForm(draft), [draft]);
  const total = form.spans.reduce((sum, s) => sum + (s.length ?? 0), 0);
  const complete = form.sta_from !== null && form.spans.every(s => (s.length ?? 0) > 0);
  const from = form.sta_from ?? 0, to = from + total;
  const low = from - (form.approach_start?.length ?? 0), high = to + (form.approach_end?.length ?? 0);
  const outside = complete && (low < alignment.start_station - 1e-6 || high > end + 1e-6);
  let at = from;
  const joints = form.spans.map(s => ({ from: at, to: at += s.length ?? 0, depth: s.deck_depth ?? 0 }));
  const structure = complete && !outside ? {
    spans: joints,
    piers: form.pier ? joints.slice(1).map(j => ({ sta: j.from, along: form.pier!.along ?? 0 })) : [],
    approaches: [form.approach_start && { from: low, to: from }, form.approach_end && { from: to, to: high }].filter(a => !!a),
  } : undefined;
  const heights = structure && form.ground_m !== null
    ? joints.flatMap(j => [j.from, (j.from + j.to) / 2, j.to].map(s => profileAt(alignment.vertical, s).elev - j.depth - form.ground_m!)) : [];

  const span = (i: number, key: keyof SpanRow, value: string) =>
    setDraft(d => ({ ...d, spans: d.spans.map((s, k) => k === i ? { ...s, [key]: value } : s) }));
  const part = (key: PartKey, field: keyof PartRow, value: string) =>
    setDraft(d => ({ ...d, parts: { ...d.parts, [key]: { ...d.parts[key], [field]: value } } }));

  return <div className="bridge-form">
    <h3>Khai báo cầu trên tuyến</h3>
    {state?.note && <p className="msg warning" role="alert">{state.note}</p>}
    {draft.assumed && <p className="msg warning">Cầu này còn dùng số giả định. Khi đã thay bằng số của hồ sơ, <label className="check"><input type="checkbox" checked={false} onChange={() => setDraft({ ...draft, assumed: false })}/> đánh dấu là số liệu thật</label>.</p>}
    {(draft.spans.some(s => s.shape) || draft.barrier) && <p className="msg info">Cầu này có mặt cắt dầm, xà mũ, bệ, cọc hoặc lan can đã khai trong Xưởng 3D. Dựng lại ở đây vẫn giữ các chi tiết đó.</p>}
    {missing ? <p className="msg warning">Tuyến chưa có {missing} nên chưa dựng được cầu. Khai thêm ở khung “Bản vẽ không có…” phía trên, hoặc bổ sung vào bản vẽ rồi tải lại.</p> : <>
      <p>Tuyến dài {metres(end - alignment.start_station)} m và đã đúng tọa độ, chỉ cần nhập cầu nằm ở đâu. Hệ thống không tự điền kích thước.</p>
      {state && !!state.bridges.length && !state.declaration && <p className="msg info">Dự án đang dùng cầu {state.bridges[0]} từ tệp JSON. Dựng cầu ở đây sẽ thay mô hình đó.</p>}
      <fieldset disabled={!!busy}>
        <label>Mã cầu <input size={8} maxLength={60} value={draft.id} onChange={e => setDraft({ ...draft, id: e.target.value })} /></label>
        <label>Lý trình đầu cầu (m) <input type="number" step="any" value={draft.sta} onChange={e => setDraft({ ...draft, sta: e.target.value })} /></label>
        <label>Cao độ nền phẳng (m) <input type="number" step="any" value={draft.ground} onChange={e => setDraft({ ...draft, ground: e.target.value })} /></label>
      </fieldset>
      <fieldset disabled={!!busy}>
        <table><thead><tr><th>Số nhịp</th><th>Dài mỗi nhịp (m)</th><th>Loại dầm</th><th title="Từ mặt cầu tới đáy dầm">Cao kết cấu (m)</th><th /></tr></thead>
          <tbody>{draft.spans.map((s, i) => <tr key={i}>
            <td className="narrow"><input type="number" min={1} max={200} aria-label={`Số nhịp giống nhau, dòng ${i + 1}`} value={s.count} onChange={e => span(i, "count", e.target.value)} /></td>
            <td><input type="number" step="any" aria-label={`Chiều dài nhịp, dòng ${i + 1}`} value={s.length} onChange={e => span(i, "length", e.target.value)} /></td>
            <td className="wide"><input list="girder-types" aria-label={`Loại dầm, dòng ${i + 1}`} value={s.type} onChange={e => span(i, "type", e.target.value)} /></td>
            <td><input type="number" step="any" aria-label={`Chiều cao kết cấu nhịp, dòng ${i + 1}`} value={s.depth} onChange={e => span(i, "depth", e.target.value)} /></td>
            <td className="icon"><button type="button" className="s" aria-label={`Xóa dòng nhịp ${i + 1}`} disabled={draft.spans.length === 1}
              onClick={() => setDraft(d => ({ ...d, spans: d.spans.filter((_, k) => k !== i) }))}>✕</button></td>
          </tr>)}</tbody></table>
        <datalist id="girder-types">{["Dầm hộp bê tông", "Dầm Super T", "Dầm chữ I", "Dầm bản", "Dầm thép liên hợp"].map(t => <option key={t} value={t} />)}</datalist>
        <button type="button" className="s" onClick={() => setDraft(d => ({ ...d, spans: [...d.spans, noSpan] }))}>Thêm dòng nhịp</button>
        <span className="muted">{complete ? `${form.spans.length} nhịp, dài ${metres(total, 2)} m, tới lý trình ${metres(to, 2)} m` : "Các nhịp giống nhau ghi chung một dòng."}</span>
      </fieldset>
      <fieldset disabled={!!busy}>
        <table><thead><tr><th>Bộ phận</th><th>Loại</th><th>Dọc tuyến (m)</th><th>Ngang tuyến (m)</th></tr></thead>
          <tbody>{parts.map(([key, label]) => <tr key={key}>
            <th scope="row">{label}</th>
            <td className="wide"><input aria-label={`Loại: ${label}`} placeholder="Không có" value={draft.parts[key].type} onChange={e => part(key, "type", e.target.value)} /></td>
            <td><input type="number" step="any" aria-label={`Dọc tuyến: ${label}`} value={draft.parts[key].along} onChange={e => part(key, "along", e.target.value)} /></td>
            <td>{key === "pier" ? <input type="number" step="any" aria-label={`Ngang tuyến: ${label}`} value={draft.parts[key].across} onChange={e => part(key, "across", e.target.value)} />
              : <span className="muted">Bằng mặt cầu</span>}</td>
          </tr>)}</tbody></table>
        <span className="muted">Dòng để trống là không có bộ phận đó. Cầu dẫn là đoạn đắp có tường chắn hai bên.</span>
      </fieldset>
      {outside && <p className="msg warning">Cầu và cầu dẫn chiếm lý trình {metres(low)} đến {metres(high)} m, vượt ra ngoài tuyến.</p>}
      <ProfileChart points={alignment.vertical} ground={form.ground_m ?? undefined} structure={structure} />
      {heights.length > 0 && (Math.min(...heights) <= 0
        ? <p className="msg warning">Có chỗ đáy kết cấu nhịp chưa cao hơn nền ({metres(Math.min(...heights), 2)} m). Kiểm tra trắc dọc, vị trí cầu hoặc cao độ nền.</p>
        : <p className="muted">Đáy kết cấu nhịp cao hơn nền từ {metres(Math.min(...heights), 2)} đến {metres(Math.max(...heights), 2)} m, chưa trừ dốc ngang.
          Chỉ là số đo hình học, chưa so với yêu cầu tĩnh không.</p>)}
    </>}
    <div className="row tools">
      {!missing && <button type="button" className="p" disabled={!!busy || outside} onClick={() => void build()}>Dựng cầu</button>}
      {!missing && <button type="button" className="s" disabled={!!busy} onClick={onStudio}>Sửa trong Xưởng 3D</button>}
      <button type="button" className="s" disabled={!!busy || !bridge} onClick={() => void ifc()}>Tải IFC 4.3</button>
    </div>
    {busy && <p role="status">{busy}</p>}
    {error && <p className="msg bad" role="alert">{error}</p>}
    {done && <p className="msg info" role="status">{done}</p>}
    {warnings.length > 0 && <ul className="msg warning" aria-label="Cảnh báo dựng mô hình">{warnings.map(w => <li key={w}>{w}</li>)}</ul>}
  </div>;
}
