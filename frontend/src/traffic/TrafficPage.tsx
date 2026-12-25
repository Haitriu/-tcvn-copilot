import { useMemo, useRef, useState } from "react";
import { download, postJson } from "../api";
import { cellLabel, translateError, type Problem } from "./errors";
import { InputContext, InputTables } from "./InputTables";
import { blankForm, buildRequest, exampleForm, originLabel, parseRequest, withBridge, type Form } from "./model";
import type { BridgeHandoff } from "./handoff";
import { keepOptionLength, OptionFinder } from "./OptionFinder";
import { Results } from "./Results";
import type { Estimate } from "./types";
import "./traffic.css";

interface Run { data: Estimate; form: Form; origin: string | null; sent: string }
// Giữ bảng đang nhập khi người dùng chuyển sang mục khác rồi quay lại (chỉ trong bộ nhớ, theo tài khoản).
let kept: { userId: number; form: Form; run: Run | null } | null = null;

const SHOWN = 8;

/** Ghi chiều dài cầu của bản dựng 3D vào số liệu đang giữ. Gọi khi trang này không mở. */
export function keepBridgeLength(userId: number, metres: number) {
  const length = String(metres);
  if (kept?.userId === userId) kept = { ...kept, form: { ...kept.form, movements: kept.form.movements.map((m) => (m.bridge ? { ...m, length } : m)) } };
  keepOptionLength(userId, length);
}

export default function TrafficPage({ userId, onBuild }: { userId: number; onBuild?: (bridge: BridgeHandoff) => void }) {
  const start = kept?.userId === userId ? kept : null;
  const [form, setForm] = useState<Form>(() => start?.form ?? blankForm());
  const [run, setRun] = useState<Run | null>(start?.run ?? null);
  const [problems, setProblems] = useState<Problem[]>([]);
  const [busy, setBusy] = useState(false);
  const [fileError, setFileError] = useState("");
  const upload = useRef<HTMLInputElement>(null);
  const grid = useRef<HTMLDivElement>(null);
  kept = { userId, form, run };

  const origin = useMemo(() => originLabel(form), [form]);
  const sent = useMemo(() => JSON.stringify(buildRequest(form).body), [form]);
  const bad = useMemo(() => new Map(problems.flatMap((p) => (p.cell ? [[p.cell, p.text] as const] : []))), [problems]);

  function edit(next: Form, cell?: string) {
    setForm(next);
    // Thêm/bớt nhánh, pha làm đổi vị trí ô nên bỏ hết đánh dấu cũ; sửa một ô thì chỉ bỏ dấu của ô đó.
    const moved = next.arms.length !== form.arms.length || next.phases.length !== form.phases.length;
    setProblems((list) => (moved ? [] : list.filter((p) => p.cell !== null && p.cell !== cell && !(cell?.endsWith(".phases") && p.cell.startsWith("phase.")))));
  }
  function replace(next: Form) { setForm(next); setRun(null); setProblems([]); setFileError(""); }
  const touched = JSON.stringify(form) !== JSON.stringify(blankForm()) && origin !== "Ví dụ giả, chưa hiệu chỉnh";
  const mayReplace = () => !touched || window.confirm("Thay toàn bộ số liệu đang nhập? Hãy tải xuống JSON trước nếu cần giữ lại.");

  async function open(file: File) {
    try {
      if (file.size > 1_000_000) throw new Error("Tệp quá lớn, cần nhỏ hơn 1 MB.");
      let raw: unknown;
      try { raw = JSON.parse(await file.text()); } catch { throw new Error("Tệp không phải JSON hợp lệ."); }
      const next = parseRequest(raw);
      if (mayReplace()) replace(next);
    } catch (error) { setFileError((error as Error).message); }
  }
  async function calculate(form: Form) {
    const { origin, sent } = { origin: originLabel(form), sent: JSON.stringify(buildRequest(form).body) };
    setBusy(true); setProblems([]); setFileError("");
    try {
      const data = await postJson<Estimate>("/traffic/estimate", JSON.parse(sent));
      setRun({ data, form, origin, sent });
    } catch (error) {
      setRun(null); setProblems(translateError((error as Error).message, form));
    } finally { setBusy(false); }
  }
  function focusCell(cell: string) {
    const target = grid.current?.querySelector<HTMLInputElement>(cell === "ops" ? "section[aria-label='Các hướng đi']" : `[data-cell="${cell}"]`);
    target?.scrollIntoView({ block: "center" }); target?.focus({ preventScroll: true });
  }

  return <div className="traffic">
    <div className="card traffic-bar">
      <h2>Giao thông trước và sau công trình</h2>
      {origin && <span className="badge warning" data-testid="traffic-origin">{origin}</span>}
      <span className="traffic-space" />
      <button className="s" disabled={busy} onClick={() => mayReplace() && replace(exampleForm())}>Nạp ví dụ giả</button>
      <button className="s" disabled={busy} onClick={() => mayReplace() && replace(blankForm())}>Xóa để nhập mới</button>
      <button className="s" disabled={busy} onClick={() => upload.current?.click()}>Tải lên JSON</button>
      <input ref={upload} type="file" accept=".json,application/json" hidden aria-label="Tệp số liệu giao thông JSON" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void open(f); }} />
      <button className="s" disabled={busy} onClick={() => download(new Blob([JSON.stringify(buildRequest(form).body, null, 2)], { type: "application/json" }), "giao-thong.json")}>Tải xuống JSON</button>
      <button className="p" disabled={busy} onClick={() => void calculate(form)}>{busy ? "Đang tính…" : "Chạy ước tính"}</button>
    </div>
    <div className="traffic-grid" ref={grid}>
      <div><fieldset disabled={busy}><InputContext.Provider value={{ form, bad, set: edit }}><InputTables /></InputContext.Provider></fieldset></div>
      <div className="traffic-side">
        {fileError && <div className="msg bad" role="alert">{fileError}</div>}
        {problems.length > 0 && <div className="card traffic-problems" role="alert" data-testid="traffic-problems">
          <h2>Chưa tính được: {problems.length} chỗ cần sửa</h2>
          <ul>{problems.slice(0, SHOWN).map((p) => <li key={p.cell ?? p.text}>{p.cell ? <><button onClick={() => focusCell(p.cell!)}>{cellLabel(form, p.cell)}</button>: {p.text}</> : p.text}</li>)}</ul>
          {problems.length > SHOWN && <p>Và {problems.length - SHOWN} ô khác, đã viền đỏ trong bảng.</p>}</div>}
        <OptionFinder onBuild={onBuild} userId={userId} form={form} body={JSON.parse(sent)} disabled={busy} bad={bad} onProblems={(list) => { setProblems(list); setFileError(""); }}
          onEdit={(cell) => setProblems((list) => list.filter((p) => p.cell !== null && p.cell !== cell))}
          onUse={(connections, spec, name) => { const next = withBridge(form, connections, spec, name); setForm(next); void calculate(next); }} />
        {run ? <Results data={run.data} form={run.form} origin={run.origin} stale={run.sent !== sent} />
          : problems.length === 0 && <div className="card traffic-empty"><h2>Chưa có kết quả</h2>
            <p>Nhập số liệu ở các bảng bên trái rồi bấm “Chạy ước tính”. Trừ các ô ghi rõ “để trống thì…”, ô trống không có trị số mặc định; kỹ sư tự nhập và ghi nguồn.</p>
            <p>Muốn xem thử cách dùng, bấm “Nạp ví dụ giả”. Số trong ví dụ chỉ để minh họa.</p>
            <p className="muted">Kết quả là ước tính sơ bộ, chưa hiệu chỉnh với số đếm thực.</p></div>}
      </div>
    </div>
  </div>;
}
