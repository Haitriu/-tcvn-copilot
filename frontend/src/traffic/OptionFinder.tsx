// Thử cầu vượt ở từng hướng của nút (POST /traffic/options, CCR-021). Loại cầu do người dùng nhập, dùng chung cho mọi hướng.
import { useState } from "react";
import { postJson } from "../api";
import { cellLabel, humanize, translateError, type Problem } from "./errors";
import type { BridgeHandoff } from "./handoff";
import { connectionId, moveLabel, type BridgeSpec, type Form } from "./model";

interface Option {
  id: string; kind: "none" | "signal" | "one_way" | "two_way"; connections: string[];
  average_delay_s: number; max_vc: number; capacity_scale: number; capacity_limit_id: string;
}
interface Best { id: string; close: string[]; at_other_volumes: { scale: number; id: string }[] }
interface Found { label: string; existing: Option; options: Option[]; best: Partial<Record<"one_way" | "two_way", Best>>; notes: string[] }
interface Kept { userId: number; spec: Partial<BridgeSpec>; run: { data: Found; form: Form; sent: string; spec: BridgeSpec } | null }
let kept: Kept | null = null;

export function keepOptionLength(userId: number, length: string) {
  if (kept?.userId === userId) kept = { ...kept, spec: { ...kept.spec, length } };
}

const FIELDS: { key: keyof BridgeSpec; unit: string }[] = [{ key: "length", unit: "m" }, { key: "speed", unit: "km/h" }, { key: "capacity", unit: "xe/giờ, một chiều" }];
const SHOWN = 5;
const fmt = (v: number, digits = 1) => v.toLocaleString("vi-VN", { minimumFractionDigits: digits, maximumFractionDigits: digits });

function label(o: Pick<Option, "connections" | "kind">, form: Form) {
  if (o.kind === "signal") return "Không làm cầu, để hệ thống tính lại chu kỳ đèn";
  const [first] = o.connections.map((c) => moveLabel(form, form.movements.find((m) => connectionId(form, m) === c)!));
  return o.kind === "two_way" ? `${first.replace(" → ", " ↔ ")}, hai chiều` : `${first}, một chiều`;
}

function capacity(o: Option, form: Form) {
  const place = o.capacity_limit_id === form.center ? "nút giao" : (o.connections.includes(o.capacity_limit_id) ? "cầu " : "") + humanize(o.capacity_limit_id, form);
  // Làm tròn xuống để không nói quá phần còn chịu được.
  return o.capacity_scale >= 1 ? `còn chịu thêm ${Math.floor((o.capacity_scale - 1) * 100)}% lưu lượng, rồi nghẽn ở ${place}`
    : `quá tải ở ${place}: chỉ chịu được ${Math.floor(o.capacity_scale * 100)}% lưu lượng đang nhập`;
}

export function OptionFinder({ userId, form, body, disabled, bad, onProblems, onEdit, onUse, onBuild }: {
  userId: number; form: Form; body: Record<string, unknown>; disabled: boolean; bad: Map<string, string>;
  onProblems: (list: Problem[]) => void; onEdit: (cell: string) => void; onUse: (connections: string[], spec: BridgeSpec, name: string) => void; onBuild?: (bridge: BridgeHandoff) => void;
}) {
  const start = kept?.userId === userId ? kept : null;
  const [spec, setSpec] = useState<Partial<BridgeSpec>>(start?.spec ?? {});
  const [run, setRun] = useState<Kept["run"]>(start?.run ?? null);
  const [busy, setBusy] = useState(false);
  const [all, setAll] = useState(false);
  kept = { userId, spec, run };

  // Chưa nhập riêng thì lấy số của hướng đang lên cầu ở bảng 5.
  const listed = form.movements.find((m) => m.on && m.bridge);
  const value = (k: keyof BridgeSpec) => spec[k] ?? listed?.[k] ?? "";
  const now: BridgeSpec = { length: value("length"), speed: value("speed"), capacity: value("capacity") };
  const num = (s: string) => (s.trim() === "" ? undefined : Number(s));
  // Không gửi ghi chú: ghi chú đổi thì kết quả tìm vẫn còn đúng.
  const { network, demand, parameters } = body;
  const speed = num(now.speed);
  const sent = JSON.stringify({ network, demand, parameters, bridge: {
    length_m: num(now.length), free_flow_speed_mps: speed === undefined ? undefined : Math.round((speed / 3.6) * 1e6) / 1e6, capacity_veh_h: num(now.capacity) } });

  async function find() {
    setBusy(true); onProblems([]);
    try { setRun({ data: await postJson<Found>("/traffic/options", JSON.parse(sent)), form, sent, spec: now }); setAll(false); }
    catch (error) { setRun(null); onProblems(translateError((error as Error).message, form)); }
    finally { setBusy(false); }
  }

  const data = run?.data, used = run?.form ?? form;
  const byId = new Map(data?.options.map((o) => [o.id, o]));
  const best = (kind: "two_way" | "one_way") => {
    const top = data?.best[kind], o = top && byId.get(top.id);
    if (!data || !top || !o) return null;
    const changed = top.at_other_volumes.filter((r) => r.id !== top.id);
    return <li key={kind} data-testid={`best-${kind}`}><strong>{label(o, used)}</strong>: {o.average_delay_s < data.existing.average_delay_s
      ? `độ trễ trung bình ${fmt(data.existing.average_delay_s)} → ${fmt(o.average_delay_s)} giây/xe` : "không giảm được độ trễ so với hiện trạng"}.
      {top.close.length > 0 && ` Gần như ngang nhau: ${top.close.map((id) => label(byId.get(id)!, used)).join("; ")}.`}
      {changed.length === 0 ? " Lưu lượng giảm hoặc tăng 20% thì đây vẫn là hướng giảm trễ nhiều nhất."
        : changed.map((r) => ` Lưu lượng ${r.scale > 1 ? "tăng" : "giảm"} 20% thì hướng tốt nhất đổi thành ${label(byId.get(r.id)!, used)}.`).join("")}</li>;
  };
  const rows = data ? (all ? data.options : data.options.slice(0, SHOWN)) : [];

  return <section className="card traffic-options" aria-label="Tìm hướng nên làm cầu vượt" data-testid="traffic-options">
    <h2>Nên làm cầu vượt ở hướng nào?</h2>
    <p className="muted">Hệ thống thử lần lượt từng hướng, một chiều và hai chiều, với cùng một loại cầu rồi xếp theo độ trễ. Cần nhập xong bảng 1 đến 4.</p>
    <div className="traffic-options-fields">{FIELDS.map(({ key, unit }) => <label key={key}>{cellLabel(form, `opt.${key}`)} ({unit})
      <input type="number" step="any" data-cell={`opt.${key}`} aria-label={cellLabel(form, `opt.${key}`)} aria-invalid={bad.has(`opt.${key}`) || undefined} title={bad.get(`opt.${key}`)}
        disabled={disabled || busy} value={value(key)} onChange={(e) => { setSpec({ ...spec, [key]: e.target.value }); onEdit(`opt.${key}`); }} /></label>)}</div>
    <button className="p" disabled={disabled || busy} onClick={() => void find()}>{busy ? "Đang thử…" : "Tìm hướng làm cầu"}</button>
    {data && <div data-testid="options-result" className={run!.sent === sent ? "" : "traffic-options-old"}>
      {run!.sent !== sent && <p className="msg warning">Số liệu đã đổi sau khi tìm. Hãy bấm “Tìm hướng làm cầu” lại.</p>}
      <ul className="traffic-options-best">{best("two_way")}{best("one_way")}</ul>
      <p className="muted">Hiện trạng: trễ {fmt(data.existing.average_delay_s)} giây/xe, {capacity(data.existing, used)}.</p>
      <ol>{rows.map((o) => <li key={o.id} data-testid="option-row">
        <div><strong>{label(o, used)}</strong><span>trễ {fmt(o.average_delay_s)} giây/xe</span><small className={o.capacity_scale < 1 ? "traffic-worse" : "muted"}>{capacity(o, used)}</small></div>
        {o.connections.length > 0 && <span className="traffic-options-actions"><button className="s" disabled={disabled || busy || run!.sent !== sent} aria-label={`Dùng ${label(o, used)}`}
          onClick={() => onUse(o.connections, run!.spec, `Cầu vượt ${label(o, used)}`)}>Dùng</button>
          {/* Phần dựng cầu chỉ có mặt cắt hai chiều. */}
          {onBuild && o.kind === "two_way" && <button className="s" disabled={disabled || busy || run!.sent !== sent} aria-label={`Dựng 3D ${label(o, used)}`}
            onClick={() => onBuild({ userId, name: `Cầu vượt ${label({ ...o, kind: "two_way" }, used).replace(", hai chiều", "")}`, ...run!.spec })}>Dựng 3D</button>}</span>}</li>)}</ol>
      {data.options.length > SHOWN && <button className="s" onClick={() => setAll(!all)}>{all ? "Thu gọn" : `Xem cả ${data.options.length} phương án`}</button>}
      <p className="traffic-disclaimer">{data.label}</p>
      <details><summary>Chưa xét những gì</summary><ul>{data.notes.map((n) => <li key={n}>{n}</li>)}</ul></details>
    </div>}
  </section>;
}
