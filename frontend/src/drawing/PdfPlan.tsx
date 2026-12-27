import { useEffect, useMemo, useRef, useState } from "react";
import { confirmPdfPlan, readPdfPlan, type PdfConfirmation, type PdfElement, type PdfPlanResult } from "./api";
import { PageTrace } from "./PageTrace";
import { ProfileRead, type ProfileMemory } from "./ProfileRead";
import { SectionRead, type SectionMemory } from "./SectionRead";
import { FlattenPhoto } from "./FlattenPhoto";
import type { Paper } from "./straighten";
import type { XY } from "./trace";
import { leftLabel, OneWay, parseSide, RightSide, sideError, type Side } from "./RightSide";
import { parseSections, SectionChanges, sectionsError, type SectionRow } from "./SectionChanges";

/** Kết quả để trang mẹ vẽ lên bản đồ và gửi đi. `body` rỗng khi còn thiếu thông tin. */
export interface PdfDraft { file: File; line: XY[]; body: Omit<PdfConfirmation, "confirmed"> | null }
export const submitPdf = (id: string, draft: PdfDraft, confirmed: boolean) =>
  confirmPdfPlan(id, draft.file, { ...draft.body!, confirmed });

type Options = Record<"page" | "scale" | "layer" | "color" | "width" | "fit_tolerance_pt" | "trace", string>;
const empty: Options = { page: "", scale: "", layer: "", color: "", width: "", fit_tolerance_pt: "", trace: "" };
const isPicture = (file?: File) => !!file && !/\.pdf$/i.test(file.name);
const traceText = (points: XY[]) => points.map(p => p.join(",")).join(";");
type Row = { sta: string; elev: string; curve: string };
const blank: Row = { sta: "", elev: "", curve: "" };

/** Chấp nhận dấu phẩy thập phân; ô trống hoặc sai trả NaN. */
const num = (text: string) => text.trim() ? Number(text.trim().replace(",", ".")) : NaN;
/** Tỉ lệ hay ghi có dấu phân nhóm: "1.000" là một nghìn, không phải 1. */
const scaleNum = (text: string) => /^\s*\d{1,3}([., ]\d{3})+\s*$/.test(text) ? Number(text.replace(/\D/g, "")) : num(text);
const fmt = (value: number, digits = 2) => value.toLocaleString("vi-VN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const signed = (value: number, digits = 2) => {
  const rounded = Number(value.toFixed(digits)) || 0;  // tránh hiện "-0,00"
  return (rounded > 0 ? "+" : "") + fmt(rounded, digits);
};

/** Mét trên một độ kinh, vĩ tại điểm đặt (ellipsoid WGS84). Chỉ để xem trước; máy chủ tính lại bằng hệ tọa độ dự án. */
function metersPerDegree(lat: number): XY {
  const s = Math.sin(lat * Math.PI / 180), e2 = 0.00669437999, w = Math.sqrt(1 - e2 * s * s);
  const normal = 6378137 / w, meridian = 6378137 * (1 - e2) / w ** 3;
  return [normal * Math.sqrt(1 - s * s) * Math.PI / 180, meridian * Math.PI / 180];
}

/** Xoay và tịnh tiến nét theo mét, không co giãn: đầu nét ở điểm 1, dây cung hướng về điểm 2. */
export function place(points: XY[], start: XY, toward: XY) {
  const [mx, my] = metersPerDegree(start[1]);
  const east = (toward[0] - start[0]) * mx, north = (toward[1] - start[1]) * my;
  const [dx, dy] = points[points.length - 1];
  const picked = Math.hypot(east, north), drawn = Math.hypot(dx, dy);
  const turn = Math.atan2(north, east) - Math.atan2(dy, dx), c = Math.cos(turn), s = Math.sin(turn);
  return { picked, drawn, line: points.map(([x, y]): XY => [start[0] + (c * x - s * y) / mx, start[1] + (s * x + c * y) / my]) };
}

function PlanFigure({ plan, selected, onSelect }: { plan: PdfPlanResult; selected: string; onSelect: (id: string) => void }) {
  const boxes = plan.candidates.map(c => c.bbox);
  const x0 = Math.min(...boxes.map(b => b[0])), x1 = Math.max(...boxes.map(b => b[2]));
  const y0 = Math.min(...boxes.map(b => b[1])), y1 = Math.max(...boxes.map(b => b[3]));
  const span = Math.max(x1 - x0, (y1 - y0) * 1.6, 1), pad = span * .09, size = span * .036;
  const height = Math.max(y1 - y0, span * .2) + 2 * pad, top = (y0 + y1 + height) / 2;
  const at = ([x, y]: XY) => `${x - x0 + pad},${top - y}`;
  const main = plan.candidates.find(c => c.id === selected)!;
  const path = (e: PdfElement) => e.type === "line" || !e.radius_pt ? `M${at(e.start_pt)}L${at(e.end_pt)}` :
    `M${at(e.start_pt)}A${e.radius_pt},${e.radius_pt} 0 ${e.length_pt / e.radius_pt > Math.PI ? 1 : 0} ${e.dir === "left" ? 0 : 1} ${at(e.end_pt)}`;
  const text = (p: XY, label: string, dy: number, key?: string) => {
    const [x, y] = at(p).split(",").map(Number);
    return <text key={key} x={x} y={y + dy} fontSize={size} textAnchor="middle">{label}</text>;
  };
  // Số thứ tự nằm phía lõm của cung để không đè lên nét.
  const beside = (e: PdfElement): XY => {
    const [dx, dy] = [e.end_pt[0] - e.start_pt[0], e.end_pt[1] - e.start_pt[1]], side = e.dir === "left" ? -1 : 1;
    const gap = side * size * 1.2 / (Math.hypot(dx, dy) || 1);
    return [(e.start_pt[0] + e.end_pt[0]) / 2 + dy * gap, (e.start_pt[1] + e.end_pt[1]) / 2 - dx * gap];
  };
  const ends: [string, XY][] = [["Đầu", main.points_pt[0]], ["Cuối", main.points_pt[main.points_pt.length - 1]]];
  return <svg className="pdf-figure" data-testid="pdf-figure" viewBox={`0 0 ${span + 2 * pad} ${height}`} role="img"
    aria-label="Nét tim tuyến đọc được trên trang PDF">
    {plan.candidates.filter(c => c.id !== selected).map(c => <polyline key={c.id} className="other" points={c.points_pt.map(at).join(" ")}
      onClick={() => onSelect(c.id)}><title>Chọn {c.id}</title></polyline>)}
    {main.elements.map((e, i) => <path key={i} className={e.type} d={path(e)}/>)}
    {/* Nét gốc mảnh nằm trên yếu tố khớp để mắt thấy chỗ lệch. */}
    <polyline className="ink" points={main.points_pt.map(at).join(" ")}/>
    {main.elements.map((e, i) => text(beside(e), String(i + 1), size * .35, `n${i}`))}
    {ends.map(([label, p]) => <g key={label} className={label === "Đầu" ? "start" : "end"}>
      <circle cx={at(p).split(",")[0]} cy={at(p).split(",")[1]} r={size * .38}/>{text(p, label, -size * .8)}</g>)}
  </svg>;
}

/** Ô nhập tọa độ đi cùng thao tác bấm bản đồ, dành cho người đã có tọa độ chính xác. */
export function PointInput({ label, value, onPoint }: { label: string; value?: XY; onPoint: (p: XY) => void }) {
  const [text, setText] = useState("");
  const [bad, setBad] = useState(false);
  useEffect(() => { setText(value ? value.map(v => v.toFixed(7)).join(", ") : ""); setBad(false); }, [value]);
  /** Lấy chữ đang nằm trong ô, không lấy từ lần vẽ trước: máy chậm thì lần vẽ đó có thể còn giữ chữ cũ. */
  function commit(text: string) {
    if (!text.trim() || text === value?.map(v => v.toFixed(7)).join(", ")) return;
    const p = text.split(/[,;\s]+/).filter(Boolean).map(Number);
    const ok = p.length === 2 && p.every(Number.isFinite) && Math.abs(p[0]) <= 180 && Math.abs(p[1]) <= 90;
    setBad(!ok);
    if (ok) onPoint([p[0], p[1]]);
  }
  return <label>{label}
    <input value={text} placeholder="Bấm bản đồ hoặc nhập kinh độ, vĩ độ" onChange={e => setText(e.target.value)} onBlur={e => commit(e.currentTarget.value)}
      onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); commit(e.currentTarget.value); } }}/>
    {bad && <small className="pdf-bad">Nhập dạng 105.9051234, 20.6001234.</small>}
  </label>;
}

/** Ảnh gốc và khổ giấy khi tệp đang dùng là ảnh đã nắn phẳng. */
export interface Flat { original: File; paper: Paper }

interface Props {
  id: string;
  file?: File;
  onFile: (file: File) => void;
  flat?: Flat;
  onFlat: (file: File, flat?: Flat) => void;
  anchors: XY[];
  onAnchors: (points: XY[]) => void;
  onDraft: (draft: PdfDraft | null) => void;
}

const extraFields = [["shoulder_width", "Lề mỗi bên (m)", 10], ["median_width", "Dải phân cách (m)", 50], ["crown_pct", "Dốc ngang ra hai mép (%)", 10]] as const;
const noExtra = { shoulder_width: "", median_width: "", crown_pct: "" };

export function PdfPlan({ id, file, onFile, flat, onFlat, anchors, onAnchors, onDraft }: Props) {
  const [form, setForm] = useState(empty);
  const [applied, setApplied] = useState(empty);
  const [plan, setPlan] = useState<PdfPlanResult>();
  const [reading, setReading] = useState(false);
  const [error, setError] = useState("");
  const [candidate, setCandidate] = useState("C1");
  const [lanes, setLanes] = useState("");
  const [laneWidth, setLaneWidth] = useState("");
  const [extra, setExtra] = useState(noExtra);
  const [rows, setRows] = useState<Row[]>([blank, blank]);
  const [taps, setTaps] = useState<XY[]>([]);
  const [wantTrace, setWantTrace] = useState(false);
  const readProfile: ProfileMemory = useRef();
  const readSection: SectionMemory = useRef();
  const [rasterOnly, setRasterOnly] = useState(false);
  const [tilted, setTilted] = useState(false);
  const [shownPage, setShownPage] = useState("");
  const [guess, setGuess] = useState<{ scale: string; from: XY[] }>(); // tỉ lệ suy từ hai điểm trên bản đồ
  const [profileFor, setProfileFor] = useState<number | null>(); // chiều dài tuyến lúc điền trắc dọc đọc từ PDF

  useEffect(() => {
    if (!file) return;
    const controller = new AbortController();
    setReading(true); setError(""); setPlan(undefined); setCandidate("C1");
    const query = Object.fromEntries(Object.entries(applied).filter(([, v]) => v.trim()).map(([k, v]) =>
      [k, k === "layer" || k === "color" || k === "trace" ? v.trim() : String(k === "scale" ? scaleNum(v) : num(v))]));
    readPdfPlan(id, file, query, controller.signal).then(result => {
      setPlan(result);
      setShownPage(String(result.page ?? ""));
      if (!applied.trace) setRasterOnly(result.status === "needs_ocr" || result.status === "no_vector");
      // Khóa số trang máy chủ đã chọn để lần xác nhận đọc đúng trang đang xem.
      setForm(f => ({ ...f, page: f.page || String(result.page ?? "") }));
    }).catch(e => {
      if (!controller.signal.aborted) setError(e instanceof Error && !(e instanceof TypeError) ? e.message : "Không kết nối được máy chủ. Hãy thử lại.");
    }).finally(() => { if (!controller.signal.aborted) setReading(false); });
    return () => controller.abort();
  }, [id, file, applied]);

  const main = plan?.candidates.find(c => c.id === candidate);
  const tracing = !!file && (isPicture(file) || rasterOnly || wantTrace || !!applied.trace);
  const size = plan?.page_size_pt;
  const tracedLine = applied.trace && main && size ? main.points_pt.map(([x, y]): XY => [x / size[0], 1 - y / size[1]]) : [];
  /** Đổi điểm chạm thì kết quả dò cũ không còn đúng. */
  function changeTaps(points: XY[]) {
    setTaps(points);
    if (applied.trace) { const next = { ...applied, trace: "" }; setForm(f => ({ ...f, trace: "" })); setApplied(next); }
  }
  function runTrace() { const next = { ...form, trace: traceText(taps) }; setForm(next); setApplied(next); }
  function guessScale() {
    const [a, b] = [main!.points_pt[0], main!.points_pt[main!.points_pt.length - 1]];
    const [mx, my] = metersPerDegree(anchors[0][1]);
    const ground = Math.hypot((anchors[1][0] - anchors[0][0]) * mx, (anchors[1][1] - anchors[0][1]) * my);
    const scale = (ground / (Math.hypot(b[0] - a[0], b[1] - a[1]) * 0.0254 / 72)).toFixed(2);
    setGuess({ scale, from: anchors });
    const next = { ...form, scale }; setForm(next); setApplied(next);
  }
  const fromPoints = !!guess && applied.scale === guess.scale;
  // Người dùng chọn lại điểm sau khi tính thì tỉ lệ vẫn theo hai điểm cũ, nên phải tính lại.
  const movedPoints = fromPoints && anchors.length === 2 && anchors.join() !== guess.from.join();
  const length = main?.length_m ?? null;
  const oldProfile = profileFor !== undefined && length !== null && (profileFor === null || Math.abs(profileFor - length) > 0.01);
  const placed = useMemo(() => main?.points_local_m && anchors.length === 2 ? place(main.points_local_m, anchors[0], anchors[1]) : null, [main, anchors]);
  const stale = !!plan && (Object.keys(empty) as (keyof Options)[]).some(k =>
    form[k].trim() !== applied[k].trim() && !(k === "page" && form.page === String(plan.page)));

  const profile = useMemo(() => rows.map((r, i) => ({
    sta: i === 0 ? 0 : i === rows.length - 1 ? length ?? NaN : num(r.sta), elev: num(r.elev),
    ...(r.curve.trim() ? { curve_length: num(r.curve) } : {}),
  })), [rows, length]);
  const [right, setRight] = useState<Side | null>(null);
  const [oneWay, setOneWay] = useState(false);
  const [sections, setSections] = useState<SectionRow[]>([]);
  const dot = (v: string) => v.trim() && Number.isFinite(num(v)) ? String(num(v)) : ""; // ô số chỉ nhận dấu chấm
  const missing = useMemo(() => {
    const items: string[] = [];
    if (!plan || !main) return items;
    if (stale) items.push("bấm Đọc lại để áp dụng tùy chọn vừa đổi");
    if (length === null) items.push("tỉ lệ bản vẽ");
    if (movedPoints) items.push("bấm Tính lại tỉ lệ, vì hai điểm trên bản đồ đã đổi");
    if (oldProfile) items.push("bấm dùng lại trắc dọc đã đọc, hoặc sửa cao độ cuối tuyến, vì chiều dài tuyến đã đổi");
    if (anchors.length < 2) items.push(anchors.length ? "điểm chỉ hướng trên bản đồ" : "hai điểm trên bản đồ");
    else if (placed && placed.picked < 1) items.push("hai điểm trên bản đồ cách xa nhau hơn");
    if (!(Number.isInteger(num(lanes)) && num(lanes) >= 1)) items.push(oneWay ? "tổng số làn" : "số làn mỗi chiều");
    if (!(num(laneWidth) > 0)) items.push("bề rộng làn");
    for (const [key, label, max] of extraFields)
      if (!(oneWay && key === "median_width") && extra[key].trim() && !(num(extra[key]) >= 0 && num(extra[key]) <= max)) items.push(`${label} từ 0 đến ${max}`);
    const wrongSide = oneWay ? "" : sideError(right);
    if (wrongSide) items.push(wrongSide.replace(/\.$/, ""));
    const wrongSection = oneWay ? "" : sectionsError(sections, length);
    if (wrongSection) items.push(wrongSection.replace(/\.$/, ""));
    if (profile.some(p => !Number.isFinite(p.elev))) items.push("cao độ ở mọi đỉnh trắc dọc");
    if (length !== null && profile.some((p, i) => i > 0 && !(p.sta > profile[i - 1].sta))) items.push("lý trình trắc dọc tăng dần");
    if (profile.some(p => p.curve_length !== undefined && !(p.curve_length > 0))) items.push("chiều dài cong đứng là số dương");
    return items;
  }, [plan, main, stale, length, movedPoints, oldProfile, anchors, placed, lanes, laneWidth, extra, right, oneWay, sections, profile]);

  const draft = useMemo((): PdfDraft | null => {
    if (!file || !plan || !main) return null;
    const optional = (v: string, read = num) => v.trim() ? read(v) : null;
    return {
      file, line: placed?.line ?? [],
      body: missing.length ? null : {
        page: plan.page, scale: optional(applied.scale, scaleNum), layer: applied.layer.trim() || null, color: applied.color.trim() || null,
        width: optional(applied.width), ...(applied.trace ? { trace: taps, scale_from_points: fromPoints, ...(flat ? { straightened: { paper_mm: flat.paper } } : {}) } : {}), ...(applied.fit_tolerance_pt.trim() ? { fit_tolerance_pt: num(applied.fit_tolerance_pt) } : {}),
        candidate: main.id, start: anchors[0], toward: anchors[1], lanes: num(lanes), lane_width: num(laneWidth),
        shoulder_width: extra.shoulder_width.trim() ? num(extra.shoulder_width) : 0, median_width: !oneWay && extra.median_width.trim() ? num(extra.median_width) : 0,
        crown_pct: extra.crown_pct.trim() ? num(extra.crown_pct) : 0, one_way: oneWay,
        right: oneWay ? null : parseSide(right), section_changes: oneWay ? [] : parseSections(sections), profile,
      },
    };
  }, [file, flat, plan, main, placed, missing, applied, taps, fromPoints, anchors, lanes, laneWidth, extra, right, oneWay, sections, profile]);
  useEffect(() => { onDraft(draft); }, [draft, onDraft]);
  useEffect(() => () => onDraft(null), [onDraft]);

  const setRow = (i: number, change: Partial<Row>) => {
    if (i === rows.length - 1) setProfileFor(undefined); // người dùng tự nhập cao độ cuối
    setRows(all => all.map((r, k) => k === i ? { ...r, ...change } : r));
  };
  const field = (key: keyof Options, label: string, placeholder = "") => <label key={key}>{label}
    <input value={form[key]} placeholder={placeholder} list={key === "layer" ? "pdf-layers" : undefined} onChange={e => setForm({ ...form, [key]: e.target.value })}
      onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); setApplied({ ...form }); } }}/></label>;
  const stations = (plan?.labels ?? []).filter(l => l.kind === "station");
  const scaleNote = plan?.scale_denominator ? `1:${plan.scale_denominator.toLocaleString("vi-VN")} (${plan.scale_source === "parameter" ? fromPoints ? "suy từ hai điểm trên bản đồ" : "bạn nhập" : "đọc từ chữ trên bản vẽ"})` : "chưa có";

  return <div className="pdf-plan">
    <label className={file ? "pdf-file" : "drawing-drop"} onDragOver={e => e.preventDefault()}
      onDrop={e => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) onFile(f); }}>
      <strong>{file ? file.name : "Kéo thả hoặc chọn bình đồ PDF, ảnh chụp, bản quét"}</strong>
      <input type="file" accept=".pdf,application/pdf,image/*" data-testid="pdf-upload" onChange={e => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onFile(f); }}/>
      {file ? <span className="pdf-change">Chọn tệp khác</span> : "PDF xuất từ phần mềm CAD thì đọc thẳng nét vẽ. Bản quét, ảnh chụp thì bạn chạm hai đầu nét tim tuyến."}
    </label>
    {file && <>
      <div className="pdf-options">{!isPicture(file) && field("page", "Trang")}{field("scale", "Tỉ lệ 1:", plan?.scale_denominator ? String(plan.scale_denominator) : "ví dụ 1000")}{!tracing && field("layer", "Lớp tim tuyến", "tự tìm")}
        <button type="button" className={stale ? "p" : "s"} disabled={reading} onClick={() => setApplied({ ...form })}>Đọc lại</button></div>
      {!tracing && <button type="button" className="s" onClick={() => setWantTrace(true)}>Chạm lên hình để chọn nét</button>}
      {wantTrace && !isPicture(file) && !rasterOnly && <button type="button" className="s" onClick={() => { setWantTrace(false); changeTaps([]); }}>Quay lại đọc nét vẽ</button>}
      {!tracing && <details><summary>Lọc theo nét</summary><div className="pdf-options">
        {field("color", "Màu nét", "#ff0000")}{field("width", "Bề rộng (pt)")}{field("fit_tolerance_pt", "Dung sai khớp (pt)", "0.5")}</div></details>}
      <datalist id="pdf-layers">{[...new Set(plan?.candidates.map(c => c.layer).filter(Boolean))].map(l => <option key={l} value={l!}/>)}</datalist>
    </>}
    <div role="status">{reading && "Đang đọc PDF…"}</div>
    {error && <p className="msg bad" role="alert">{error}</p>}
    {rasterOnly && !isPicture(file) && <p className="msg warning" role="status" data-testid="pdf-no-vector">
      <strong>Trang này là bản quét hoặc chỉ có hình, không có nét vẽ đọc được.</strong> Hãy chỉ nét tim tuyến trên hình bên dưới{(plan?.page_count ?? 1) > 1 && ", hoặc chọn trang khác"}.</p>}
    {isPicture(file) && !tilted && (flat ? <p className="pdf-check" data-testid="straightened">Đang dùng ảnh đã nắn phẳng{flat.paper ? ` theo khổ ${flat.paper.map(v => fmt(v, 0)).join(" × ")} mm. Nhập tỉ lệ ghi trên bản vẽ là dùng được` : ", chưa rõ cỡ giấy nên tỉ lệ phải tính từ hai điểm trên bản đồ"}. <button type="button" className="s" onClick={() => onFlat(flat.original)}>Quay lại ảnh gốc</button></p> :
      <div className="row tools"><button type="button" className="s" onClick={() => setTilted(true)}>Ảnh chụp nghiêng? Nắn phẳng</button></div>)}
    {tilted && <FlattenPhoto file={file!} onCancel={() => setTilted(false)} onDone={(next, paper) => onFlat(next, { original: file!, paper })}/>}
    {tracing && !tilted && <PageTrace id={id} file={file!} page={isPicture(file) ? "" : shownPage} points={taps} line={tracedLine} busy={reading} onPoints={changeTaps} onTrace={runTrace}/>}
    {plan?.status === "no_candidate" && <p className="msg warning" role="alert">Không có nét nào khớp lựa chọn. Sửa lớp, màu hoặc bề rộng nét rồi bấm Đọc lại.</p>}
    {plan && main && <>
      <PlanFigure plan={plan} selected={candidate} onSelect={setCandidate}/>
      {plan.candidates.length > 1 && <div className="row tools" role="group" aria-label="Chọn nét tim tuyến">{plan.candidates.map(c =>
        <button type="button" key={c.id} className={c.id === candidate ? "p" : "s"} aria-pressed={c.id === candidate} onClick={() => setCandidate(c.id)}>
          {c.id} · {c.length_m !== null ? fmt(c.length_m, 0) + " m" : fmt(c.length_pt, 0) + " pt"}</button>)}</div>}
      <p className="pdf-facts">Dài <strong>{length !== null ? fmt(length) + " m" : "chưa tính được"}</strong> · tỉ lệ {scaleNote} · trang {plan.page}/{plan.page_count}{main.layer && ` · lớp ${main.layer}`}</p>
      {length === null && <p className="msg warning" role="alert">Chưa xác định được tỉ lệ. Nhập mẫu số tỉ lệ ghi trên bản vẽ vào ô "Tỉ lệ 1:" rồi bấm Đọc lại.{applied.trace && !flat?.paper && " Ảnh chụp thường không còn đúng tỉ lệ ghi trên bản vẽ: hãy chọn hai điểm trên bản đồ ở dưới rồi tính tỉ lệ từ đó."}</p>}
      {length !== null && !fromPoints && plan.unsized_image && <p className="msg warning" role="alert" data-testid="unsized">Ảnh không ghi khổ giấy thật nên tỉ lệ in trên bản vẽ thường ra chiều dài sai. Hãy chọn hai điểm trên bản đồ ở dưới rồi bấm Tính tỉ lệ từ hai điểm này.</p>}
      <div className="pdf-table"><table data-testid="pdf-elements"><thead><tr><th>#</th><th>Yếu tố</th><th>Dài (m)</th><th>R đo (m)</th><th>R ghi (m)</th><th>Lệch R</th></tr></thead>
        <tbody>{main.elements.map((e, i) => <tr key={i}><td>{i + 1}</td>
          <td><i className={"pdf-key " + e.type}/>{e.type === "line" ? "Thẳng" : e.dir === "left" ? "Cung trái" : "Cung phải"}</td>
          <td>{e.length_m !== null ? fmt(e.length_m) : "–"}</td><td>{e.radius_m !== null ? fmt(e.radius_m, 1) : "–"}</td>
          <td>{e.label_radius_m !== null ? fmt(e.label_radius_m, 1) : "–"}</td>
          <td className={Math.abs(e.radius_deviation_pct ?? 0) > 1 ? "pdf-bad" : ""}>{e.radius_deviation_pct !== null ? signed(e.radius_deviation_pct) + "%" : "–"}</td></tr>)}</tbody></table></div>
      {!!stations.length && <p className="muted">Nhãn lý trình trên bản vẽ: {stations.map(l => l.text + (candidate === plan.candidates[0].id && l.along_m !== null ? ` (cách đầu nét ${fmt(l.along_m, 0)} m)` : "")).join(", ")}. Kết quả tính lý trình từ 0 tại đầu nét.</p>}
      {!!plan.warnings.length && <details className="msg warning"><summary>Lưu ý khi đọc bản vẽ ({plan.warnings.length})</summary><ul>{plan.warnings.map(w => <li key={w}>{w}</li>)}</ul></details>}

      <h3>Đặt lên bản đồ</h3>
      <p className="muted">Bấm điểm đầu tuyến, rồi bấm vị trí cuối tuyến để lấy hướng. Bấm lần thứ ba để đặt lại từ đầu.</p>
      <div className="pdf-points">
        <PointInput label="1. Điểm đầu tuyến" value={anchors[0]} onPoint={p => onAnchors([p, ...anchors.slice(1)])}/>
        {anchors.length > 0 && <PointInput label="2. Hướng về cuối tuyến" value={anchors[1]} onPoint={p => onAnchors([anchors[0], p])}/>}</div>
      {applied.trace && anchors.length === 2 && (length === null || fromPoints || plan.unsized_image) && <button type="button" className={!fromPoints || movedPoints ? "p" : "s"} disabled={reading} onClick={guessScale}>
        {!fromPoints ? "Tính tỉ lệ từ hai điểm này" : "Tính lại tỉ lệ từ hai điểm này"}</button>}
      {placed && movedPoints ? <p className="msg warning" role="alert" data-testid="pdf-distance">Hai điểm trên bản đồ đã đổi nhưng tỉ lệ vẫn tính từ hai điểm cũ. Hãy bấm Tính lại tỉ lệ.</p> : placed && fromPoints ? <p className="pdf-check" data-testid="pdf-distance">Tỉ lệ đang tính từ hai điểm trên bản đồ, nên không có gì để đối chiếu. Chọn lệch bao nhiêu thì chiều dài và bán kính sai bấy nhiêu.</p> : placed && <p className="pdf-check" data-testid="pdf-distance">Hai điểm chọn cách nhau <strong>{fmt(placed.picked, 1)} m</strong>, đầu và cuối tuyến theo bản vẽ cách nhau <strong>{fmt(placed.drawn, 1)} m</strong>.
        Chênh <strong>{signed(placed.picked - placed.drawn, 1)} m ({signed((placed.picked - placed.drawn) / placed.drawn * 100, 1)}%)</strong>. Tuyến giữ đúng chiều dài bản vẽ. Nếu đã bấm đúng hai đầu tuyến mà vẫn chênh nhiều, hãy xem lại tỉ lệ.</p>}

      <h3>Mặt cắt và trắc dọc</h3>
      <SectionRead id={id} source={isPicture(file) ? undefined : file} memory={readSection} oneWay={oneWay} onUse={s => {
        const typed = (v: string) => v.replace(".", ",");
        setLanes(s.lanes); setLaneWidth(typed(s.lane_width)); setRight(s.right);
        setExtra(e => ({ ...e, shoulder_width: typed(s.shoulder_width), median_width: typed(s.median_width) }));
      }}/>
      <OneWay on={oneWay} onChange={setOneWay}/>
      <div className="site-dims">
        <label>{leftLabel("Số làn mỗi chiều", right, oneWay)}<input inputMode="numeric" value={lanes} onChange={e => setLanes(e.target.value)}/></label>
        <label>{leftLabel("Bề rộng làn (m)", right, oneWay)}<input inputMode="decimal" value={laneWidth} onChange={e => setLaneWidth(e.target.value)}/></label>
        {extraFields.filter(([key]) => !(oneWay && key === "median_width")).map(([key, label]) => <label key={key}>{leftLabel(label, right, oneWay)}<input inputMode="decimal" placeholder="Chưa khai" value={extra[key]}
          onChange={e => setExtra({ ...extra, [key]: e.target.value })}/></label>)}</div>
      {!oneWay && <><RightSide left={{ lanes: dot(lanes), lane_width: dot(laneWidth), shoulder_width: dot(extra.shoulder_width) }} right={right} onChange={setRight}/>
      <SectionChanges first={{ lanes: dot(lanes), lane_width: dot(laneWidth), shoulder_width: dot(extra.shoulder_width), median_width: dot(extra.median_width), right }}
        length={length} rows={sections} onChange={setSections}/></>}
      <ProfileRead id={id} length={length} planStart={candidate === plan.candidates[0].id ? plan.start : null} source={isPicture(file) ? undefined : file} memory={readProfile} onUse={p => {
        const typed = (v: string) => v.replace(".", ",");
        setProfileFor(length);
        setRows([{ ...blank, elev: typed(p.zStart) }, ...p.rows.map(r => ({ sta: typed(r.sta), elev: typed(r.elev), curve: typed(r.curve_length) })), { ...blank, elev: typed(p.zEnd) }]);
      }}/>
      <div className="pdf-table"><table className="pdf-profile" data-testid="pdf-profile"><thead><tr><th>Lý trình (m)</th><th>Cao độ (m)</th><th>Cong đứng, dài (m)</th><th/></tr></thead>
        <tbody>{rows.map((r, i) => { const edge = i === 0 || i === rows.length - 1; return <tr key={i}>
          <td>{edge ? <span>{i === 0 ? "0 (đầu)" : length !== null ? fmt(length) + " (cuối)" : "cuối tuyến"}</span> :
            <input aria-label={`Lý trình đỉnh ${i + 1}`} inputMode="decimal" value={r.sta} onChange={e => setRow(i, { sta: e.target.value })}/>}</td>
          <td><input aria-label={`Cao độ đỉnh ${i + 1}`} inputMode="decimal" value={r.elev} onChange={e => setRow(i, { elev: e.target.value })}/></td>
          <td>{!edge && <input aria-label={`Chiều dài cong đứng đỉnh ${i + 1}`} inputMode="decimal" placeholder="không có" value={r.curve} onChange={e => setRow(i, { curve: e.target.value })}/>}</td>
          <td>{!edge && <button type="button" className="s" aria-label={`Xóa đỉnh ${i + 1}`} onClick={() => setRows(all => all.filter((_, k) => k !== i))}>Xóa</button>}</td></tr>; })}</tbody></table></div>
      <button type="button" className="s" onClick={() => setRows(all => [...all.slice(0, -1), blank, all[all.length - 1]])}>Thêm đỉnh trắc dọc</button>
      <p className="muted">Bản vẽ PDF không cho biết đường cong chuyển tiếp và siêu cao. Lề, dải phân cách để trống thì luật tương ứng báo thiếu dữ liệu; dốc ngang để trống thì mặt đường phẳng. Mái taluy đào 1:1 và đắp 1:1,5 là giả định.</p>
      {!!missing.length && <p className="pdf-missing" data-testid="pdf-missing">Còn thiếu: {missing.join("; ")}.</p>}
    </>}
  </div>;
}
