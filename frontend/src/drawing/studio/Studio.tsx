// Xưởng 3D: xem, sửa trực tiếp, đo, cắt, ước tính uốn, trình tự dựng, lái thử và xuất tệp. Hình học luôn do máy chủ dựng.
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { Drawing } from "../api";
import type { BridgeDeclaration, BridgeState } from "../bridge";
import { BuildPanel, type Drive } from "./BuildPanel";
import { DataPanel } from "./DataPanel";
import { EditPanel, type Change } from "./EditPanel";
import { LoadPanel } from "./LoadPanel";
import { problem, studioApi, vn, type CommandResult, type Piece, type StudioModel, type XYZ } from "./model";
import { Stage, type Field, type Handle } from "./stage";
import { deckWidth, starter } from "./suggest";
import { ViewPanel, type ViewState } from "./ViewPanel";
import "./studio.css";

type History = { past: BridgeDeclaration[]; now: BridgeDeclaration | null; future: BridgeDeclaration[]; key: string; at: number };
type Action = { type: "set"; form: BridgeDeclaration; key: string } | { type: "open"; form: BridgeDeclaration } | { type: "undo" } | { type: "redo" };

function reduce(h: History, a: Action): History {
  if (a.type === "open") return { past: [], now: a.form, future: [], key: "", at: 0 };
  if (a.type === "undo") return h.past.length && h.now ? { past: h.past.slice(0, -1), now: h.past[h.past.length - 1], future: [h.now, ...h.future], key: "", at: 0 } : h;
  if (a.type === "redo") return h.future.length && h.now ? { past: [...h.past, h.now], now: h.future[0], future: h.future.slice(1), key: "", at: 0 } : h;
  // Gõ liên tiếp vào một ô hoặc kéo một tay nắm là một lần hoàn tác.
  const same = h.key === a.key && Date.now() - h.at < (a.key.startsWith("drag") ? 60_000 : 1200);
  return { past: same || !h.now ? h.past : [...h.past.slice(-99), h.now], now: a.form, future: [], key: a.key, at: Date.now() };
}

const OPENING = "Đang mở…";
const tabs = [["edit", "Sửa"], ["view", "Xem"], ["load", "Chịu tải"], ["build", "Dựng & lái"], ["data", "Khối lượng & tệp"]] as const;
type Tab = (typeof tabs)[number][0];

/** Dời một mép nhịp: hai nhịp kề bù cho nhau, hai đầu cầu thì đổi nhịp ngoài cùng. */
function moveJoint(form: BridgeDeclaration, index: number, sta: number): string {
  const ends = [form.sta_from ?? 0];
  for (const s of form.spans) ends.push(ends[ends.length - 1] + (s.length ?? 0));
  const low = index ? ends[index - 1] + 2 : -Infinity, high = index < form.spans.length ? ends[index + 1] - 2 : Infinity;
  const at = Math.min(high, Math.max(low, sta)), size = (v: number) => Math.round(v * 1000) / 1000;
  if (index) form.spans[index - 1].length = size(at - ends[index - 1]); else form.sta_from = at;
  if (index < form.spans.length) form.spans[index].length = size(ends[index + 1] - at);
  return [index && `Nhịp ${index}: ${vn(form.spans[index - 1].length!)} m`, index < form.spans.length && `Nhịp ${index + 1}: ${vn(form.spans[index].length!)} m`].filter(Boolean).join("  ·  ");
}

/** Khi chưa dựng được hình vẫn phải chọn được bộ phận để sửa số liệu sai. */
function outline(form: BridgeDeclaration): Piece[] {
  const piece = (kind: Piece["kind"], index: number, label: string): Piece =>
    ({ id: `${kind}/${index}`, kind, part: "", owner: "", index, label, material: "", volume_m3: 0, positions: "", indices: "" });
  return [...form.spans.map((_, i) => piece("deck", i, `Nhịp ${i + 1}`)), ...(form.pier ? [piece("pier", 0, "Trụ")] : []),
    ...(form.abutment ? [piece("abutment", 0, "Mố")] : []), ...(form.barrier ? [piece("barrier", 0, "Lan can")] : [])];
}

export default function Studio({ id, drawing, canWrite, onClose, onSaved }: { id: string; drawing: Drawing; canWrite: boolean; onClose: () => void; onSaved: () => void }) {
  const [h, send] = useReducer(reduce, { past: [], now: null, future: [], key: "", at: 0 });
  const [state, setState] = useState<BridgeState>();
  const [model, setModel] = useState<StudioModel | null>(null);
  const [stage, setStage] = useState<Stage | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("edit");
  const [open, setOpen] = useState(true);
  const [view, setView] = useState<ViewState>({ hidden: new Set(), xray: false, explode: 0, ground: "map", cut: null, measuring: false });
  const [points, setPoints] = useState<XYZ[]>([]);
  const [drive, setDrive] = useState<Drive | null>(null);
  const [station, setStation] = useState(0);
  const [error, setError] = useState("");      // thao tác vừa rồi hỏng: lưu, đọc câu, mở
  const [invalid, setInvalid] = useState("");  // số liệu hiện tại không dựng được hình
  const [broken, setBroken] = useState("");
  const [busy, setBusy] = useState(OPENING);
  const [note, setNote] = useState("");
  const [words, setWords] = useState("");
  const [answer, setAnswer] = useState<CommandResult | null>(null);
  const [saved, setSaved] = useState({ json: "", count: 0 });
  const host = useRef<HTMLDivElement>(null), root = useRef<HTMLDivElement>(null);
  const form = h.now, live = useRef(form);
  live.current = form;
  const readonly = !form && !!state?.bridges.length;
  const dirty = !!form && JSON.stringify(form) !== saved.json;

  // Sân khấu sống suốt thời gian mở xưởng.
  useEffect(() => {
    let made: Stage;
    try {
      made = new Stage(host.current!, {
        onPick: piece => { setSelected(piece); if (piece) { setTab("edit"); setOpen(true); } },
        onHandle: (handle, value, phase) => dragged.current(handle, value, phase),
        onMeasure: setPoints,
        onDrive: at => setStation(Math.round(at / 5) * 5),
      });
    } catch { setBroken("Trình duyệt hoặc máy này không mở được hình 3D. Bản vẽ 2D vẫn xem được."); setBusy(""); return; }
    setStage(made);
    if (import.meta.env.DEV) (window as unknown as { studio?: Stage }).studio = made;
    return () => made.dispose();
  }, []);
  useEffect(() => {
    // Trang phía sau không nhận bàn phím và trình đọc màn hình khi xưởng đang mở.
    const before = document.body.style.overflow, focus = document.activeElement as HTMLElement | null, page = document.getElementById("root");
    document.body.style.overflow = "hidden";
    page?.setAttribute("inert", "");
    root.current?.focus();
    return () => { document.body.style.overflow = before; page?.removeAttribute("inert"); focus?.focus(); };
  }, []);

  const dragged = useRef<(handle: Handle, value: number, phase: "move" | "end") => void>(() => undefined);
  const drags = useRef(0);
  dragged.current = (handle, value, phase) => {
    if (!live.current) return;
    const key = `drag-${drags.current}`;
    if (phase === "end") drags.current++; // lần kéo sau là một lần hoàn tác khác
    const next = structuredClone(live.current);
    let text = "";
    if (handle.type === "joint") text = moveJoint(next, handle.index, value);
    else { next.spans[handle.index].deck_depth = value; text = `Chiều cao dầm nhịp ${handle.index + 1}: ${vn(value)} m`; }
    setNote(phase === "end" ? "" : text);
    if (JSON.stringify(next) !== JSON.stringify(live.current)) send({ type: "set", form: next, key });
  };

  useEffect(() => {
    const abort = new AbortController();
    studioApi(id).state(abort.signal).then(s => {
      setState(s);
      if (s.declaration) { send({ type: "open", form: s.declaration.form }); setSaved(v => ({ ...v, json: JSON.stringify(s.declaration!.form) })); }
      if (!s.bridges.length) setBusy("");
    }).catch(e => { if (!abort.signal.aborted) { setBusy(""); setError(problem(e)); } });
    return () => abort.abort();
  }, [id]);

  // Dựng lại hình sau mỗi thay đổi. Số liệu sai thì giữ hình cũ và nói rõ lý do.
  useEffect(() => {
    if (!form && !readonly) return;
    const abort = new AbortController(), timer = setTimeout(() => {
      studioApi(id).preview(form, abort.signal).then(m => { setModel(m); setInvalid(""); setBusy(b => b === OPENING ? "" : b); })
        .catch(e => { if (!abort.signal.aborted) { setInvalid(problem(e)); setBusy(b => b === OPENING ? "" : b); } });
    }, model ? 160 : 0);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [id, form, readonly]);

  useEffect(() => { if (stage && model) stage.setModel(model); }, [stage, model]);
  useEffect(() => { stage?.setSelected(selected); }, [stage, selected]);
  useEffect(() => { if (!model) return; if (selected && !model.pieces.some(p => p.id === selected)) setSelected(null); }, [model]);
  useEffect(() => { if (stage && model) { stage.setHidden(view.hidden); } }, [stage, view.hidden, !model]);
  useEffect(() => { stage?.setXray(view.xray); }, [stage, view.xray]);
  useEffect(() => { stage?.setExplode(view.explode); }, [stage, view.explode, !model]);
  useEffect(() => { stage?.setGround(view.ground); }, [stage, view.ground]);
  useEffect(() => { stage?.setCut(view.cut); }, [stage, view.cut, model]);
  const cutKey = view.cut && view.cut.axis + view.cut.flip;
  useEffect(() => { if (view.cut) stage?.lookAtCut(view.cut); }, [stage, cutKey]);
  useEffect(() => { setPoints([]); stage?.setMeasuring(view.measuring); }, [stage, view.measuring]);
  useEffect(() => { if (stage && model) stage.setEditing(tab === "edit" && !!form && !drive, form?.spans.map(s => s.deck_depth) ?? []); }, [stage, model, tab, selected, drive]);
  const wasDriving = useRef(false);
  useEffect(() => { if (stage && (drive || wasDriving.current)) stage.setDrive(drive); wasDriving.current = !!drive; }, [stage, drive]);

  const onField = useCallback((field: Field | null) => stage?.setField(field), [stage]);
  const onBuilt = useCallback((ids: Set<string> | null) => stage?.setBuilt(ids), [stage]);
  const change: Change = (key, edit) => { if (!form) return; const next = structuredClone(form); edit(next); send({ type: "set", form: next, key }); };
  const go = (next: Tab) => { if (next === tab && open) { setOpen(false); return; } if (next !== "build") setDrive(null); setTab(next); setOpen(true); };
  const close = useCallback(() => { if (!dirty || confirm("Thay đổi chưa lưu sẽ mất. Đóng xưởng?")) onClose(); }, [dirty, onClose]);

  async function speak() {
    if (!form || !words.trim()) return;
    setBusy("Đang đọc câu…"); setAnswer(null); setError("");
    try {
      const reply = await studioApi(id).command(form, words);
      if (live.current !== form) { setError("Cầu đã được sửa trong lúc đọc câu nên câu này chưa áp dụng. Hãy bấm Sửa lại."); return; }
      setAnswer(reply);
      if (reply.changes.length) { send({ type: "set", form: reply.form, key: "words-" + Date.now() }); if (!reply.unread.length) setWords(""); }
    } catch (e) { setError(problem(e)); }
    finally { setBusy(""); }
  }
  async function save() {
    if (!form) return;
    setBusy("Đang lưu…"); setError("");
    try {
      await studioApi(id).save(form);
      setSaved(v => ({ json: JSON.stringify(form), count: v.count + 1 }));
      setNote("Đã lưu. Bản đồ, mặt cắt và kiểm giao cắt dùng cầu này."); setTimeout(() => setNote(""), 4000);
      onSaved();
      const now = await studioApi(id).state(new AbortController().signal).catch(() => null);
      if (now) setState(now);
    } catch (e) { setError(problem(e)); }
    finally { setBusy(""); }
  }
  function start() {
    const first = starter(drawing);
    if (!first) { setError("Tuyến chưa có trắc dọc hoặc quá ngắn (dưới 50 m) nên chưa đặt được cầu mẫu."); return; }
    setBusy(OPENING); send({ type: "open", form: first });
  }

  const pieces = useMemo(() => model?.pieces ?? (form ? outline(form) : []), [model, form]);
  const piece = pieces.find(p => p.id === selected) ?? null;
  const width = model ? model.width[0] + model.width[1] : deckWidth(drawing);
  const editor = form && <EditPanel form={form} piece={piece} pieces={pieces} width={width} onChange={change} onSelect={setSelected}/>;
  const panel = (key: Tab) => ({ role: "tabpanel", id: "studio-" + key, "aria-labelledby": "studio-tab-" + key, hidden: tab !== key || !open });
  return createPortal(<div className="studio" role="dialog" aria-modal="true" aria-label="Xưởng 3D" ref={root} tabIndex={-1} data-testid="studio" data-ready={!!model && !busy}
    onKeyDown={e => {
      if (e.key === "Escape") { e.stopPropagation(); if (drive) setDrive(null); else if (selected) setSelected(null); else close(); }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !(e.target as HTMLElement).matches("input")) { e.preventDefault(); send({ type: e.shiftKey ? "redo" : "undo" }); }
    }}>
    <header className="studio-top">
      <button type="button" onClick={close} aria-label="Đóng xưởng 3D">✕</button>
      <strong>Xưởng 3D</strong><span className="studio-name">{form?.id ?? model?.id}{dirty && " · chưa lưu"}</span>
      <button type="button" disabled={!h.past.length} onClick={() => send({ type: "undo" })} aria-label="Hoàn tác" title="Hoàn tác">↶</button>
      <button type="button" disabled={!h.future.length} onClick={() => send({ type: "redo" })} aria-label="Làm lại" title="Làm lại">↷</button>
      <button type="button" disabled={!model} onClick={() => { setDrive(null); stage?.look("iso"); }} title="Đưa cả cầu vào khung">Toàn cảnh</button>
      {form && canWrite && <button type="button" className="p" disabled={!dirty && state?.placed && !state.road_changed || !!busy || !!invalid || !model} onClick={() => void save()}>Lưu</button>}
    </header>
    <div className="studio-body">
      <div className="studio-view">
        <div ref={host} className="studio-canvas"/>
        {view.ground === "map" && <a className="studio-credit" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap</a>}
        <div className="studio-status">
          {note && <p className="studio-toast" role="status">{note}</p>}
          {busy && <p className="studio-toast" role="status">{busy}</p>}
          {invalid && <p className="msg bad" role="alert">{invalid}{model && " Hình đang hiện là bản trước đó."}</p>}
          {error && <p className="msg bad" role="alert">{error} <button type="button" onClick={() => setError("")}>Đóng</button></p>}
          {broken && <p className="msg bad" role="alert">{broken}</p>}
        </div>
        {state && !state.bridges.length && !form && !broken && <div className="studio-empty">
          <h2>Dự án chưa có cầu</h2>
          <p>Bắt đầu từ một cầu mẫu đặt trên tuyến này rồi sửa thành cầu của bạn. Mọi kích thước ban đầu là số giả định.</p>
          <button type="button" className="p" onClick={start}>Bắt đầu từ cầu mẫu</button>
        </div>}
      </div>
      {!model && editor && !busy && <aside className="studio-side"><div className="studio-panels">{editor}</div></aside>}
      {model && stage && <aside className={"studio-side" + (open ? "" : " closed")}>
        <div role="tablist" aria-label="Công cụ xưởng" className="studio-tabs">{tabs.map(([key, text]) =>
          <button key={key} type="button" role="tab" id={"studio-tab-" + key} aria-controls={"studio-" + key} aria-selected={tab === key && open} onClick={() => go(key)}>{text}</button>)}</div>
        <div className="studio-panels" hidden={!open}>
          {form?.assumed && <p className="msg warning">Cầu này còn dùng số giả định, không phải thiết kế.</p>}
          {state?.road_changed && <p className="msg warning">Tuyến đã đổi sau lần lưu trước. Hình đang hiện đã dựng trên tuyến mới. Kiểm lại số liệu rồi bấm Lưu.</p>}
          {model.warnings.length > 0 && <details className="msg warning"><summary>{model.warnings.length} lưu ý khi dựng hình</summary><ul>{model.warnings.map(w => <li key={w}>{w}</li>)}</ul></details>}
          <div {...panel("edit")}>{editor
            || <p className="msg info">Cầu này đến từ tệp JSON nên chỉ xem được. Khai báo lại bằng biểu mẫu để sửa ở đây.</p>}</div>
          <div {...panel("view")}><ViewPanel model={model} view={view} points={points} selected={selected} onView={next => setView(v => ({ ...v, ...next }))} onSelect={setSelected}/></div>
          <div {...panel("load")}><LoadPanel id={id} form={form} active={tab === "load"} onField={onField}/></div>
          <div {...panel("build")}><BuildPanel model={model} active={tab === "build"} station={station} drive={drive} onBuilt={onBuilt} onDrive={setDrive}/></div>
          <div {...panel("data")}><DataPanel id={id} form={form} model={model} stage={stage} saved={saved.count} active={tab === "data"} onRestore={f => send({ type: "set", form: f, key: "restore-" + Date.now() })}/></div>
        </div>
      </aside>}
    </div>
    {form && model && <form className="studio-words" onSubmit={e => { e.preventDefault(); void speak(); }}>
      {answer && <div className="studio-answer" role="status" data-testid="studio-answer"><button type="button" aria-label="Đóng" onClick={() => setAnswer(null)}>✕</button>
        {answer.changes.length > 0 && <ul>{answer.changes.map((c, i) => <li key={i}>{c.label}: {c.old} → <strong>{c.new}</strong></li>)}</ul>}
        {answer.by === "ai" && answer.changes.length > 0 && <p>AI đã đọc câu này. Hãy kiểm lại từng số.</p>}
        {answer.unread.length > 0 && <p>Chưa hiểu: “{answer.unread.join("”, “")}”. Thử nói rõ bộ phận và số, ví dụ: nhịp 3 dài 55 m, trụ rộng 4 m.</p>}</div>}
      <input value={words} maxLength={500} onChange={e => setWords(e.target.value)} aria-label="Sửa cầu bằng lời" placeholder="Nói điều muốn sửa: nhịp 3 dài 55 m…"/>
      <button className="p" disabled={!words.trim() || !!busy}>Sửa</button>
    </form>}
  </div>, document.body);
}
