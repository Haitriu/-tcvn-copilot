// Số gợi ý để có hình nhanh. Đây là tỉ lệ thường thấy do hệ thống chọn, KHÔNG phải thiết kế và không lấy từ tiêu chuẩn.
import type { Barrier, BeamShape, BoxShape, BridgeDeclaration, Foundation, GirderShape } from "../bridge";
import { bridge as sample } from "../samples";
import type { Drawing } from "../api";
import { profileAt } from "../ProfileChart";

const round = (v: number, step = .1) => Math.round(Math.round(v / step) * step * 1000) / 1000;

export const box = (width: number): BoxShape => ({
  kind: "box", top_width: round(width * .57), bottom_width: round(width * .43), top_slab: .25, edge_slab: .2, bottom_slab: .22,
  web: .4, cells: width > 12 ? 2 : 1,
});
export function beams(width: number, depth: number): BeamShape {
  const count = Math.max(2, Math.round(width / 2.4)), spacing = round(width / count, .05);
  const flange = Math.min(.8, round(spacing * .4, .05));
  return { kind: "beams", count, spacing, slab: .2, top_flange: flange, top_thick: .15, web: .2, bottom_flange: Math.min(.65, flange),
    bottom_thick: Math.min(.25, round(depth * .15, .05)) };
}
export function foundation(along: number, across: number): Foundation {
  const size = round(Math.max(along + 1, 4.6), .2), wide = round(Math.max(across + .6, 4.6), .2);
  return { along: size, across: wide, depth: 1.8, cover: .8,
    piles: { rows: 2, columns: Math.max(2, Math.floor((wide - 1.6) / 3) + 1), spacing: 3, diameter: 1, length: 25 } };
}
export const barrier = (): Barrier => ({ height: .8, width: .4, rail: { height: .3, diameter: .1, post_spacing: 2 } });
export const shapeFor = (kind: string, width: number, depth: number): GirderShape | null =>
  kind === "box" ? box(width) : kind === "beams" ? beams(width, depth) : null;

/** Điền chi tiết còn thiếu, không đổi số người dùng đã khai. */
export function detail(form: BridgeDeclaration, width: number): BridgeDeclaration {
  const next = structuredClone(form), b = box(width);
  for (const s of next.spans) if (!s.shape && (s.deck_depth ?? 0) >= .9) s.shape = b;
  const p = next.pier;
  if (p?.along && p.across) {
    const group = p.across + ((p.columns ?? 1) - 1) * (p.spacing ?? 0), wide = Math.max(group, b.bottom_width + 1);
    p.cap ??= { along: round(p.along + .4), across: round(Math.min(wide, width)), depth: 1.2 };
    p.foundation ??= foundation(p.along, group + 1);
  }
  if (next.abutment?.length) next.abutment.foundation ??= foundation(next.abutment.length, width - 2);
  next.barrier ??= barrier();
  return next;
}

/** Bề rộng mặt cầu hẹp nhất dọc tuyến, cộng như máy chủ. */
export function deckWidth(drawing: Drawing): number {
  type Section = { elements: { name: string; side: string; width: number; width_end?: number | null; count?: number | null }[] };
  const used = ["lan_xe", "lan_dung_khan_cap", "dai_phan_cach"];
  return Math.min(...(drawing.model.typical_sections as Section[])
    .filter(s => s.elements.every(e => e.width_end == null)) // vuốt nối không hẹp hơn hai mặt cắt ở hai đầu
    .map(s => s.elements.filter(e => used.includes(e.name))
    .reduce((t, e) => t + e.width * (e.count || 1) * (e.side === "both" ? 2 : 1), 0)));
}

/** Cầu mẫu đặt vừa vào tuyến, đỉnh cầu ở chỗ cao nhất. */
export function starter(drawing: Drawing): BridgeDeclaration | null {
  const { alignment } = drawing.model, last = alignment.horizontal[alignment.horizontal.length - 1];
  if (!last || alignment.vertical.length < 2) return null;
  const points = alignment.vertical, width = deckWidth(drawing);
  if (!Number.isFinite(width) || width < 3) return null;
  const start = Math.max(alignment.start_station, points[0].sta), end = Math.min(last.sta_start + last.length, points[points.length - 1].sta), form = structuredClone(sample);
  while (form.spans.length > 1 && form.spans.reduce((t, s) => t + s.length!, 0) + 100 > end - start) form.spans.pop();
  const total = form.spans.reduce((t, s) => t + s.length!, 0);
  if (total + 20 > end - start) return null;
  const level = (s: number) => profileAt(alignment.vertical, s).elev;
  let best = (start + end) / 2;
  for (let s = start; s <= end; s += 5) if (level(s) > level(best) + .01) best = s;
  form.sta_from = Math.round(Math.min(end - total - 5, Math.max(start + 5, best - total / 2)));
  const room = Math.min(form.sta_from - start, end - form.sta_from - total) - 1;
  if (room < 45) for (const key of ["approach_start", "approach_end"] as const) form[key] = room > 5 ? { ...form[key]!, length: Math.floor(room) } : null;
  const low = Math.min(...[0, .5, 1].map(t => level(form.sta_from! + t * total))), ends = Math.min(level(start), level(end));
  // Mặt đường đầu tuyến coi là sát nền; tuyến gần bằng phẳng thì giả định cầu cao 8 m.
  form.ground_m = Math.round((low - ends > 3.2 ? ends - .5 : low - 8) * 10) / 10;
  form.assumed = true;
  for (const s of form.spans) s.shape = box(width);
  form.pier = { type: form.pier!.type, along: 1.8, across: Math.max(1.5, round(width * .36)) };
  form.abutment = { type: form.abutment!.type, length: 3 };
  return detail(form, width);
}
