// Bảng nhập của trang Giao thông: mọi ô là chuỗi, ô trống được giữ nguyên là trống (không tự điền trị số kỹ thuật).
// Thân yêu cầu POST /traffic/estimate chỉ dựng từ bảng này; tệp JSON tải xuống cũng chính là thân yêu cầu đó.
import example from "./example.json";

export interface Segment { id: string; lanes: string; length: string; speed: string; capacity: string }
export interface Arm { key: number; id: string; x: number | null; y: number | null; in: Segment; out: Segment }
export interface Movement {
  from: number; to: number; connId: string; on: boolean; volume: string; saturation: string; phases: number[];
  bridge: boolean; length: string; speed: string; capacity: string;
}
export interface Phase { key: number; id: string }
export type ScalarKey = "revision" | "name" | "lost" | "min" | "max" | "cycle" | "phf" | "period" | "alpha" | "beta" | "maxIter" | "gap" | "signalIter";
export interface Form extends Record<ScalarKey, string> {
  note: string; center: string; arms: Arm[]; movements: Movement[]; phases: Phase[];
  method: "fixed" | "user_equilibrium"; fromExample: boolean;
}
export type Side = "in" | "out";
export interface Built { body: Record<string, unknown>; edges: { arm: number; side: Side }[]; moves: number[]; bridges: number[] }

const EXAMPLE_NOTE = "Mẫu G4-03A";
const EDITED_NOTE = "Sửa từ ví dụ giả, trị số chưa hiệu chỉnh. ";
export const MAX_ARMS = 6, MAX_PHASES = 12;
export const DIRECTIONS: [string, number, number][] = [
  ["Bắc", 0, 100], ["Đông Bắc", 71, 71], ["Đông", 100, 0], ["Đông Nam", 71, -71],
  ["Nam", 0, -100], ["Tây Nam", -71, -71], ["Tây", -100, 0], ["Tây Bắc", -71, 71],
];

const segment = (id: string): Segment => ({ id, lanes: "", length: "", speed: "", capacity: "" });
const movement = (from: number, to: number): Movement =>
  ({ from, to, connId: "", on: true, volume: "", saturation: "", phases: [], bridge: false, length: "", speed: "", capacity: "" });

function freeId(arms: Arm[], prefix: string, key: number): string {
  const used = new Set(arms.flatMap((a) => [a.in.id, a.out.id]));
  while (used.has(`${prefix}_${key}`)) key += 1;
  return `${prefix}_${key}`;
}

function newArm(arms: Arm[], direction: number): Arm {
  const key = Math.max(0, ...arms.map((a) => a.key)) + 1;
  const [name, x, y] = DIRECTIONS[direction];
  let id = `Nhánh ${name}`;
  for (let i = 2; arms.some((a) => a.id === id); i += 1) id = `Nhánh ${name} ${i}`;
  return { key, id, x, y, in: segment(freeId(arms, "vao", key)), out: segment(freeId(arms, "ra", key)) };
}

export function addArm(form: Form): Form {
  const taken = new Set(form.arms.map(directionOf));
  const free = [0, 2, 4, 6, 1, 3, 5, 7].find((d) => !taken.has(d)) ?? 0;
  const arm = newArm(form.arms, free);
  const extra = form.arms.flatMap((a) => [movement(a.key, arm.key), movement(arm.key, a.key)]);
  return sorted({ ...form, arms: [...form.arms, arm], movements: [...form.movements, ...extra] });
}

export type BridgeSpec = Pick<Movement, "length" | "speed" | "capacity">;

/** Đưa đúng các hướng này lên cầu, bỏ các hướng đang chọn trước đó. */
export function withBridge(form: Form, connections: string[], spec: BridgeSpec, name: string): Form {
  return { ...form, name, movements: form.movements.map((m) => (connections.includes(connectionId(form, m)) ? { ...m, bridge: true, ...spec } : { ...m, bridge: false })) };
}

export function removeArm(form: Form, key: number): Form {
  return { ...form, arms: form.arms.filter((a) => a.key !== key), movements: form.movements.filter((m) => m.from !== key && m.to !== key) };
}

function sorted(form: Form): Form {
  const order = new Map(form.arms.map((a, i) => [a.key, i]));
  const rank = (m: Movement) => order.get(m.from)! * 100 + order.get(m.to)!;
  return { ...form, movements: [...form.movements].sort((a, b) => rank(a) - rank(b)) };
}

/** Mẫu trống 4 nhánh: chỉ có hình dạng nút, không có trị số kỹ thuật nào. */
export function blankForm(): Form {
  const arms: Arm[] = [];
  for (const d of [0, 2, 4, 6]) arms.push(newArm(arms, d));
  return {
    revision: "Nút mới", name: "Phương án cầu vượt", note: "", center: "nut_giao", arms,
    movements: arms.flatMap((a) => arms.filter((b) => b !== a).map((b) => movement(a.key, b.key))),
    phases: [{ key: 1, id: "Pha 1" }, { key: 2, id: "Pha 2" }],
    lost: "", min: "", max: "", cycle: "", phf: "", period: "", alpha: "", beta: "",
    method: "fixed", maxIter: "", gap: "", signalIter: "", fromExample: false,
  };
}

export function directionOf(arm: Arm): number {
  if (arm.x === null || arm.y === null || (!arm.x && !arm.y)) return -1;
  const turns = Math.round(Math.atan2(arm.x, arm.y) / (Math.PI / 4));
  return (turns + 8) % 8;
}

export const armLabel = (id: string) => id.replace(/^arm_([a-z])$/, (_, c: string) => `Nhánh ${c.toUpperCase()}`);
export const armOf = (form: Form, key: number) => form.arms.find((a) => a.key === key)!;
export const moveLabel = (form: Form, m: Movement) => `${armLabel(armOf(form, m.from).id)} → ${armLabel(armOf(form, m.to).id)}`;
export const connectionId = (form: Form, m: Movement) => m.connId || `${armOf(form, m.from).in.id}->${armOf(form, m.to).out.id}`;

const num = (s: string) => (s.trim() === "" ? undefined : Number(s));
// Bảng nhập km/h, API nhận m/s.
const toMps = (s: string) => { const v = num(s); return v === undefined ? undefined : Math.round((v / 3.6) * 1e6) / 1e6; };
const toKmh = (v: unknown) => (typeof v === "number" ? String(Math.round(v * 3.6 * 1e4) / 1e4) : "");
const str = (v: unknown) => (typeof v === "number" ? String(v) : "");

export function buildRequest(form: Form): Built {
  const moves = form.movements.flatMap((m, i) => (m.on ? [i] : []));
  const bridges = moves.filter((i) => form.movements[i].bridge);
  const edges = form.arms.flatMap((a, arm) => (["in", "out"] as const).filter((side) => {
    // Đường một chiều: bỏ đoạn không hướng nào dùng và chưa nhập gì.
    const s = a[side];
    return moves.some((i) => form.movements[i][side === "in" ? "from" : "to"] === a.key) || [s.lanes, s.length, s.speed, s.capacity].some(Boolean);
  }).map((side) => ({ arm, side })));
  const body: Record<string, unknown> = {
    note: form.note.trim() || undefined,
    network: {
      revision: form.revision.trim(),
      nodes: [{ id: form.center, x: 0, y: 0 }, ...form.arms.map((a) => ({ id: a.id, x: a.x ?? undefined, y: a.y ?? undefined }))],
      edges: edges.map(({ arm, side }) => {
        const a = form.arms[arm], s = a[side];
        return {
          id: s.id, from: side === "in" ? a.id : form.center, to: side === "in" ? form.center : a.id,
          num_lanes: num(s.lanes), length_m: num(s.length), free_flow_speed_mps: toMps(s.speed), capacity_veh_h: num(s.capacity),
        };
      }),
      connections: moves.map((i) => {
        const m = form.movements[i];
        return { id: m.connId || undefined, from: armOf(form, m.from).in.id, to: armOf(form, m.to).out.id, saturation_flow_veh_h: num(m.saturation) };
      }),
      junctions: [{
        id: form.center, control: "signal",
        signal: {
          phases: form.phases.map((p) => ({ id: p.id.trim(), connections: moves.filter((i) => form.movements[i].phases.includes(p.key)).map((i) => connectionId(form, form.movements[i])) })),
          lost_time_per_phase_s: num(form.lost), min_cycle_s: num(form.min), max_cycle_s: num(form.max), cycle_s: num(form.cycle),
        },
      }],
    },
    demand: {
      peak_hour_factor: num(form.phf), analysis_period_h: num(form.period),
      volumes: moves.map((i) => ({ entry: armOf(form, form.movements[i].from).id, exit: armOf(form, form.movements[i].to).id, volume_veh_h: num(form.movements[i].volume) })),
    },
    parameters: { bpr_alpha: num(form.alpha), bpr_beta: num(form.beta) },
    assignment: { method: form.method, max_iterations: num(form.maxIter), relative_gap: num(form.gap), signal_iterations: num(form.signalIter) },
    project: {
      name: form.name.trim(),
      operations: bridges.map((i) => {
        const m = form.movements[i];
        return { op: "grade_separate", connection: connectionId(form, m), bridge: { length_m: num(m.length), free_flow_speed_mps: toMps(m.speed), capacity_veh_h: num(m.capacity) } };
      }),
    },
  };
  if (form.fromExample && firstDifference(body, example)) body.note = EDITED_NOTE + form.note.trim();
  return { body, edges, moves, bridges };
}

/** Nhãn nguồn số liệu; null khi bảng do người dùng tự nhập. */
export function originLabel(form: Form): string | null {
  if (!form.fromExample) return null;
  return firstDifference(buildRequest(form).body, example) ? "Sửa từ ví dụ giả, chưa hiệu chỉnh" : "Ví dụ giả, chưa hiệu chỉnh";
}

type Json = null | undefined | boolean | number | string | Json[] | { [k: string]: Json };
const sortKey = (v: Json) => (v && typeof v === "object" && !Array.isArray(v) ? JSON.stringify([v.id, v.from, v.to, v.entry, v.exit, v.connection]) : JSON.stringify(v));

/** Đường dẫn chỗ khác nhau đầu tiên của hai thân yêu cầu, null khi tương đương (không xét thứ tự danh sách). */
export function firstDifference(a: unknown, b: unknown, path = ""): string | null {
  const p = a as Json, q = b as Json;
  if (p == null && q == null) return null;
  if (typeof p === "number" && typeof q === "number") return Math.abs(p - q) <= 1e-6 * Math.max(1, Math.abs(q)) ? null : path;
  if (Array.isArray(p) && Array.isArray(q)) {
    // Lưu lượng 0 và không khai báo lưu lượng có cùng nghĩa.
    const clean = (list: Json[]) => list.filter((v) => !(v && typeof v === "object" && !Array.isArray(v) && v.volume_veh_h === 0)).sort((x, y) => (sortKey(x)! < sortKey(y)! ? -1 : 1));
    const [x, y] = [clean([...p]), clean([...q])];
    for (let i = 0; i < Math.max(x.length, y.length); i += 1) {
      const d = i < x.length && i < y.length ? firstDifference(x[i], y[i], `${path}[${i + 1}]`) : path;
      if (d !== null) return d;
    }
    return null;
  }
  if (p && q && typeof p === "object" && typeof q === "object" && !Array.isArray(p) && !Array.isArray(q)) {
    for (const k of new Set([...Object.keys(p), ...Object.keys(q)])) {
      const d = firstDifference(p[k], q[k], path ? `${path}.${k}` : k);
      if (d !== null) return d;
    }
    return null;
  }
  return p === q ? null : path || "(gốc)";
}

/** Đọc thân yêu cầu thành bảng. Ném lỗi khi tệp chứa phần mà bảng không biểu diễn được, thay vì âm thầm bỏ đi. */
export function parseRequest(raw: unknown): Form {
  const refuse = (where: string) => new Error(
    `Tệp có phần mà bảng này chưa sửa được (tại ${where}). Bảng chỉ nhận một nút giao có đèn với các nhánh nối thẳng vào nút, lưu lượng xe/giờ theo hướng và công trình là cầu vượt.`);
  let form: Form;
  try {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const r = raw as any, net = r.network, signal = net.junctions[0].signal, center: string = net.junctions[0].id;
    const read = (id: string, e: any): Segment => // eslint-disable-line @typescript-eslint/no-explicit-any
      ({ id: e?.id ?? id, lanes: str(e?.num_lanes), length: str(e?.length_m), speed: toKmh(e?.free_flow_speed_mps), capacity: str(e?.capacity_veh_h) });
    const arms: Arm[] = net.nodes.filter((n: { id: string }) => n.id !== center).map((n: { id: string; x?: number; y?: number }, i: number) => ({
      key: i + 1, id: n.id, x: n.x ?? null, y: n.y ?? null,
      in: read(`vao_moi_${i + 1}`, net.edges.find((e: { from: string; to: string }) => e.from === n.id && e.to === center)),
      out: read(`ra_moi_${i + 1}`, net.edges.find((e: { from: string; to: string }) => e.from === center && e.to === n.id)),
    }));
    const phases: Phase[] = signal.phases.map((p: { id: string }, i: number) => ({ key: i + 1, id: p.id }));
    const movements = arms.flatMap((a) => arms.filter((b) => b !== a).map((b): Movement => {
      const c = net.connections.find((x: { from: string; to: string }) => x.from === a.in.id && x.to === b.out.id);
      if (!c) return { ...movement(a.key, b.key), on: false };
      const id = c.id ?? `${c.from}->${c.to}`;
      const volume = r.demand.volumes.find((v: { entry: string; exit: string }) => v.entry === a.id && v.exit === b.id);
      const op = r.project.operations.find((o: { op: string; connection: string }) => o.op === "grade_separate" && o.connection === id);
      return {
        from: a.key, to: b.key, connId: c.id ?? "", on: true, volume: volume ? str(volume.volume_veh_h) : "0", saturation: str(c.saturation_flow_veh_h),
        phases: phases.filter((_, i) => signal.phases[i].connections.includes(id)).map((p) => p.key),
        bridge: !!op, length: str(op?.bridge.length_m), speed: toKmh(op?.bridge.free_flow_speed_mps), capacity: str(op?.bridge.capacity_veh_h),
      };
    }));
    const note: string = typeof r.note === "string" ? r.note : "";
    form = {
      revision: net.revision, name: r.project.name, center, arms, movements, phases,
      note: note.startsWith(EDITED_NOTE) ? note.slice(EDITED_NOTE.length) : note,
      fromExample: note.startsWith(EDITED_NOTE) || note.startsWith(EXAMPLE_NOTE),
      lost: str(signal.lost_time_per_phase_s), min: str(signal.min_cycle_s), max: str(signal.max_cycle_s), cycle: str(signal.cycle_s),
      phf: str(r.demand.peak_hour_factor), period: str(r.demand.analysis_period_h), alpha: str(r.parameters.bpr_alpha), beta: str(r.parameters.bpr_beta),
      method: r.assignment.method, maxIter: str(r.assignment.max_iterations), gap: str(r.assignment.relative_gap), signalIter: str(r.assignment.signal_iterations),
    };
    const lost = firstDifference({ ...buildRequest(form).body, note: null }, { ...r, note: null });
    if (lost !== null) throw refuse(lost);
  } catch (error) {
    throw error instanceof TypeError ? refuse("cấu trúc chung") : error;
  }
  return form;
}

export const exampleForm = (): Form => parseRequest(example);
