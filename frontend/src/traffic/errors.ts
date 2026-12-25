// Đổi lỗi 422 (loc của pydantic hoặc câu báo của mô hình) thành tên ô trên bảng nhập.
import { armLabel, buildRequest, connectionId, moveLabel, type Built, type Form, type ScalarKey, type Side } from "./model";

export interface Problem { cell: string | null; text: string }

export const SCALARS: Record<ScalarKey, string> = {
  revision: "Tên nút giao, đợt số liệu", name: "Tên phương án", lost: "Thời gian tổn thất mỗi pha", min: "Chu kỳ tối thiểu", max: "Chu kỳ tối đa",
  cycle: "Chu kỳ cố định", phf: "Hệ số giờ cao điểm PHF", period: "Thời đoạn phân tích", alpha: "Hệ số α", beta: "Hệ số β",
  maxIter: "Số vòng phân bổ tối đa", gap: "Sai số cân bằng tương đối", signalIter: "Số lần tính lại đèn",
};
const SEGMENT: Record<string, string> = { lanes: "số làn", length: "chiều dài", speed: "tốc độ tự do", capacity: "năng lực" };
const MOVE: Record<string, string> = { volume: "lưu lượng", saturation: "dòng bão hòa", phases: "pha đèn" };
export const sideLabel = (side: Side) => (side === "in" ? "chiều vào nút" : "chiều ra khỏi nút");

/** Tên ô, dùng chung cho aria-label của ô nhập và cho câu báo lỗi. */
export function cellLabel(form: Form, cell: string): string {
  const [kind, i, a, b] = cell.split(".");
  if (kind in SCALARS) return SCALARS[kind as ScalarKey];
  if (kind === "note") return "Ghi chú, nguồn số liệu";
  if (kind === "ops") return "Hướng đưa lên cầu vượt";
  if (kind === "phase") return `Pha đèn ${+i + 1}`;
  if (kind === "arm") return `Tên nhánh ${+i + 1}`;
  if (kind === "seg") return `${armLabel(form.arms[+i].id) || `Nhánh ${+i + 1}`}, ${sideLabel(a as Side)}: ${SEGMENT[b]}`;
  if (kind === "mv") return `${moveLabel(form, form.movements[+i])}: ${MOVE[a]}`;
  if (kind === "opt") return `Cầu để thử: ${SEGMENT[i]}`;
  if (kind === "bridge") return `Cầu vượt ${moveLabel(form, form.movements[+i])}: ${SEGMENT[a]}`;
  return cell;
}

const FIELD: Record<string, string> = {
  num_lanes: "lanes", length_m: "length", free_flow_speed_mps: "speed", capacity_veh_h: "capacity", saturation_flow_veh_h: "saturation", volume_veh_h: "volume",
  lost_time_per_phase_s: "lost", min_cycle_s: "min", max_cycle_s: "max", cycle_s: "cycle", peak_hour_factor: "phf", analysis_period_h: "period",
  bpr_alpha: "alpha", bpr_beta: "beta", max_iterations: "maxIter", relative_gap: "gap", signal_iterations: "signalIter",
};

function cellOf(loc: (string | number)[], form: Form, built: Built): string | null {
  const [top, group, i, field] = loc;
  const last = FIELD[String(loc[loc.length - 1])];
  if (top === "network") {
    if (group === "revision") return "revision";
    if (group === "nodes" && +i > 0) return `arm.${+i - 1}.id`;
    if (group === "edges") {
      const e = built.edges[+i];
      return e && (last ? `seg.${e.arm}.${e.side}.${last}` : `arm.${e.arm}.id`);
    }
    if (group === "connections") return `mv.${built.moves[+i]}.saturation`;
    if (group === "junctions" && field === "signal") {
      if (loc[4] === "phases" && loc.length > 5) return `phase.${loc[5]}`;
      return last ?? null;
    }
  }
  if (top === "demand" && group === "volumes" && i !== undefined) {
    const m = built.moves[+i];
    if (field === "volume_veh_h") return `mv.${m}.volume`;
    const key = form.movements[m][field === "entry" ? "from" : "to"];
    return `arm.${form.arms.findIndex((a) => a.key === key)}.id`;
  }
  if (top === "bridge" && last) return `opt.${last}`;
  if (top === "project") {
    if (group === "name") return "name";
    if (group === "operations") return i === undefined ? "ops" : last ? `bridge.${built.bridges[+i]}.${last}` : null;
  }
  return last ?? null;
}

function reason(type: string, msg: string, cell: string | null): string {
  const limit = msg.match(/-?\d[\d.e+-]*/)?.[0].replace(".", ",");
  if (type === "missing" || type === "string_too_short") return "chưa nhập";
  if (type === "too_short") return cell === "ops" ? "chưa chọn hướng nào" : cell?.startsWith("phase") ? "chưa có hướng đi nào" : "chưa có dòng nào";
  if (type === "greater_than") return `phải lớn hơn ${limit}`;
  if (type === "greater_than_equal") return `phải từ ${limit} trở lên`;
  if (type === "less_than") return `phải nhỏ hơn ${limit}`;
  if (type === "less_than_equal") return `không được lớn hơn ${limit}`;
  if (type.startsWith("int_")) return "phải là số nguyên";
  if (type === "string_too_long") return `dài quá ${limit} ký tự`;
  if (type.startsWith("float_") || type === "finite_number") return "phải là một số";
  return "giá trị không hợp lệ";
}

/** Thay mã trong câu của API (cạnh, hướng rẽ, nút) bằng tên người dùng đặt trên bảng. */
export function humanize(text: string, form: Form): string {
  const names = new Map<string, string>();
  for (const a of form.arms) {
    names.set(a.id, armLabel(a.id));
    names.set(a.in.id, `${armLabel(a.id)}, chiều vào`); names.set(a.out.id, `${armLabel(a.id)}, chiều ra`);
  }
  for (const m of form.movements) names.set(connectionId(form, m), moveLabel(form, m));
  names.set(`Nút ${form.center}`, "Nút giao"); names.set(`nút ${form.center}`, "nút giao"); names.set(`nút có đèn ${form.center}`, "nút giao");
  const ids = [...names.keys()].filter(Boolean).sort((a, b) => b.length - a.length).map((s) => s.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&"));
  return text.replace(new RegExp(`(?<![\\p{L}\\p{N}_])(?:${ids.join("|")})(?![\\p{L}\\p{N}_])`, "gu"), (id) => names.get(id)!);
}

/** Các ô mà API chỉ báo từng ô một (dòng bão hòa, pha đèn): liệt kê đủ ngay trong một lần. */
function signalGaps(form: Form, built: Built): Problem[] {
  return built.moves.flatMap((i) => {
    const m = form.movements[i], gaps: Problem[] = [];
    if (!m.saturation.trim()) gaps.push({ cell: `mv.${i}.saturation`, text: "chưa nhập" });
    if (!m.phases.length) gaps.push({ cell: `mv.${i}.phases`, text: "chưa chọn pha nào" });
    return gaps;
  });
}

export function translateError(message: string, form: Form): Problem[] {
  const built = buildRequest(form);
  let detail: unknown = message;
  // api.ts đưa danh sách lỗi của pydantic vào Error.message dưới dạng JSON.
  if (message.startsWith("[")) { try { detail = JSON.parse(message); } catch { /* giữ nguyên câu báo */ } }
  if (!Array.isArray(detail)) {
    const gaps = signalGaps(form, built);
    // Câu báo về một hướng rẽ thiếu số đã nằm trong danh sách đầy đủ này.
    if (gaps.length && /^Thiếu dòng bão hòa|không thuộc pha nào/.test(message)) return gaps;
    return [{ cell: null, text: humanize(message, form) }];
  }
  const found = (detail as { loc: (string | number)[]; msg: string; type: string }[]).map(({ loc, msg, type }): Problem => {
    const path = loc.filter((v, i) => !(i === 0 && v === "body") && v !== "grade_separate");
    const cell = cellOf(path, form, built);
    if (type === "value_error") {
      const text = msg.replace(/^Value error, /, "");
      return text.startsWith("max_cycle_s") ? { cell: "max", text: "phải lớn hơn hoặc bằng chu kỳ tối thiểu" } : { cell, text: humanize(text, form) };
    }
    return { cell, text: cell ? reason(type, msg, cell) : `${path.join(" › ")}: ${reason(type, msg, null)}` };
  });
  const seen = new Set<string>();
  return [...found, ...signalGaps(form, built)].filter((p) => {
    const key = p.cell ?? p.text;
    return !seen.has(key) && !!seen.add(key);
  });
}
