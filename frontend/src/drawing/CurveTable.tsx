import type { XY } from "./trace";
import { metres } from "./ProfileChart";

export type CurveRow = { radius: string; spiral: string; tilt: string; runoff: string };
const blank: CurveRow = { radius: "", spiral: "", tilt: "", runoff: "" };
type Bend = { turn: number; scale: XY; at: XY; u: XY; v: XY };
type Curve = { radius: number; spiral: number; shift: number; lead: number; tangent: number; length: number };

const rad = Math.PI / 180, a = 6378137, e2 = 0.00669438;

/** Mét trên mỗi độ kinh, vĩ quanh một điểm, theo elip WGS84. */
function metresPerDegree(lat: number): XY {
  const w = 1 - e2 * Math.sin(lat * rad) ** 2;
  return [rad * Math.cos(lat * rad) * a / Math.sqrt(w), rad * a * (1 - e2) / w ** 1.5];
}
/** Chiều dài từng đoạn nối đỉnh. Máy chủ tính lại trên lưới chiếu của dự án, lệch khoảng 0,01%. */
const legs = (points: XY[]) => points.slice(1).map(([lon, lat], i) => {
  const [lon0, lat0] = points[i], [mx, my] = metresPerDegree((lat + lat0) / 2);
  return Math.hypot((lon - lon0) * mx, (lat - lat0) * my);
});
function bends(points: XY[]): Bend[] {
  return points.slice(1, -1).map((at, i) => {
    const scale = metresPerDegree(at[1]);
    const unit = (p: XY, q: XY): XY => {
      const x = (q[0] - p[0]) * scale[0], y = (q[1] - p[1]) * scale[1], size = Math.hypot(x, y) || 1;
      return [x / size, y / size];
    };
    const u = unit(points[i], at), v = unit(at, points[i + 2]);
    return { turn: Math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]), scale, at, u, v };
  });
}
function curveOf(row: CurveRow | undefined, turn: number): Curve | null {
  const radius = Number(row?.radius), spiral = Number(row?.spiral), angle = Math.abs(turn);
  if (!row?.radius.trim() || !(radius > 0) || !(spiral >= 0)) return null;
  const shift = spiral ** 2 / (24 * radius), lead = spiral / 2 - spiral ** 3 / (240 * radius ** 2);
  return { radius, spiral, shift, lead, tangent: (radius + shift) * Math.tan(angle / 2) + lead, length: radius * angle + spiral };
}

export const parseCurves = (points: XY[], rows: CurveRow[]) => bends(points).flatMap((b, i) => {
  const c = curveOf(rows[i], b.turn);
  if (!c) return [];
  const tilt = rows[i].tilt.trim() ? Number(rows[i].tilt) : undefined;
  // Có chuyển tiếp thì đoạn nối siêu cao trùng với chuyển tiếp, không gửi chiều dài riêng.
  return [{ point: i + 1, radius: c.radius, spiral: c.spiral, superelevation: tilt, runoff: tilt && !c.spiral ? Number(rows[i].runoff) : undefined }];
});

/** Chiều dài tuyến sau khi thay các góc gãy bằng đường cong đã khai. */
export function routeLength(points: XY[], rows: CurveRow[] = []) {
  return bends(points).reduce((sum, b, i) => {
    const c = curveOf(rows[i], b.turn);
    return c ? sum - 2 * c.tangent + c.length : sum;
  }, legs(points).reduce((x, y) => x + y, 0));
}

/** Lỗi đầu tiên của bảng đường cong, hoặc chuỗi rỗng. Máy chủ vẫn kiểm lại. */
export function curveError(points: XY[], rows: CurveRow[]): string {
  const sizes = legs(points), taken = sizes.map(() => 0);
  for (const [i, b] of bends(points).entries()) {
    const row = rows[i], name = `Đỉnh ${i + 1}`;
    if (!row?.radius.trim()) { if (row?.spiral.trim()) return `${name}: nhập bán kính trước khi nhập chuyển tiếp.`; continue; }
    const c = curveOf(row, b.turn);
    if (!c) return `${name}: bán kính phải lớn hơn 0, chuyển tiếp không được âm.`;
    if (Math.abs(b.turn) < 1e-4) return `${name}: tuyến đi thẳng qua đây nên không cần bán kính.`;
    if (c.spiral >= c.radius * Math.abs(b.turn))
      return `${name}: chuyển tiếp phải ngắn hơn ${metres(c.radius * Math.abs(b.turn))} m.`;
    if (row.tilt.trim()) {
      const tilt = Number(row.tilt), runoff = Number(row.runoff), round = c.length - 2 * c.spiral;
      if (!(tilt > 0 && tilt <= 15)) return `${name}: siêu cao phải lớn hơn 0 và không quá 15 %.`;
      if (!c.spiral && !(runoff > 0)) return `${name}: nhập chiều dài đoạn nối siêu cao, vì đường cong không có chuyển tiếp.`;
      if (!c.spiral && runoff > round) return `${name}: đoạn nối siêu cao dài hơn đường cong ${metres(round)} m.`;
    }
    taken[i] += c.tangent; taken[i + 1] += c.tangent;
  }
  const short = sizes.findIndex((size, i) => taken[i] > size);
  return short < 0 ? "" : `Đoạn từ điểm ${short + 1} đến điểm ${short + 2} dài ${metres(sizes[short])} m, đường cong cần ${metres(taken[short])} m. `
    + "Hãy giảm bán kính hoặc chuyển tiếp.";
}

/** Tim tuyến có đường cong để xem trước trên bản đồ. */
export function curvedLine(points: XY[], rows: CurveRow[]): XY[] {
  if (points.length < 3 || curveError(points, rows)) return points;
  return [points[0], ...bends(points).flatMap((b, i) => {
    const c = curveOf(rows[i], b.turn);
    if (!c) return [b.at];
    const half: XY[] = [], from = c.spiral / (2 * c.radius), side = Math.sign(b.turn);
    for (let k = 0; c.spiral && k < 8; k++) {
      const s = c.spiral * k / 8;
      half.push([s - s ** 5 / (40 * (c.radius * c.spiral) ** 2), s ** 3 / (6 * c.radius * c.spiral)]);
    }
    for (let k = 0; k <= 12; k++) {
      const angle = from + (Math.abs(b.turn) / 2 - from) * k / 12;
      half.push([c.lead + c.radius * Math.sin(angle), c.shift + c.radius * (1 - Math.cos(angle))]);
    }
    // Nửa sau đối xứng với nửa trước qua phân giác tại đỉnh.
    const place = ([x, y]: XY, [dx, dy]: XY, turn: number): XY => {
      const along = x - c.tangent;
      return [b.at[0] + (dx * along - dy * y * turn) / b.scale[0], b.at[1] + (dy * along + dx * y * turn) / b.scale[1]];
    };
    return [...half.map(p => place(p, b.u, side)), ...half.reverse().slice(1).map(p => place(p, [-b.v[0], -b.v[1]], -side))];
  }), points[points.length - 1]];
}

/** Bán kính và chuyển tiếp tại từng đỉnh giữa của tuyến tự vẽ. Để trống thì tuyến gãy góc tại đỉnh đó. */
export function CurveTable({ points, rows, onChange }: { points: XY[]; rows: CurveRow[]; onChange: (rows: CurveRow[]) => void }) {
  const corners = bends(points);
  if (!corners.length) return null;
  const problem = curveError(points, rows);
  const edit = (i: number, key: keyof CurveRow, value: string) =>
    onChange(corners.map((_, k) => ({ ...(rows[k] ?? blank), ...(k === i ? { [key]: value } : {}) })));
  return <section className="profile-table" aria-label="Đường cong nằm">
    <div className="table-heading"><strong>Đường cong nằm</strong></div>
    <table><thead><tr><th>Đỉnh</th><th>Góc ngoặt</th><th>Bán kính (m)</th><th>Chuyển tiếp (m)</th></tr></thead>
      <tbody>{corners.map((b, i) => <tr key={i}><td>{i + 1}</td><td>{metres(Math.abs(b.turn) / rad)}°</td>
        {([["radius", "Bán kính"], ["spiral", "Chiều dài chuyển tiếp"]] as const).map(([key, label]) =>
          <td key={key}><input type="number" step="any" min="0" aria-label={`${label} tại đỉnh ${i + 1}`} value={rows[i]?.[key] ?? ""}
            placeholder="Không" onChange={e => edit(i, key, e.target.value)} /></td>)}
      </tr>)}</tbody></table>
    {corners.some((_, i) => rows[i]?.radius.trim()) && <table aria-label="Siêu cao"><thead><tr><th>Đỉnh</th><th>Siêu cao (%)</th><th>Đoạn nối (m)</th></tr></thead>
      <tbody>{corners.map((_, i) => rows[i]?.radius.trim() ? <tr key={i}><td>{i + 1}</td>
        <td><input type="number" step="any" min="0" max="15" aria-label={`Siêu cao tại đỉnh ${i + 1}`} value={rows[i].tilt}
          placeholder="Không" onChange={e => edit(i, "tilt", e.target.value)} /></td>
        <td>{Number(rows[i].spiral) > 0 ? "Theo chuyển tiếp" : <input type="number" step="any" min="0" aria-label={`Đoạn nối siêu cao tại đỉnh ${i + 1}`}
          value={rows[i].runoff} disabled={!rows[i].tilt.trim()} placeholder="Chiều dài" onChange={e => edit(i, "runoff", e.target.value)} />}</td>
      </tr> : null)}</tbody></table>}
    {corners.some((_, i) => rows[i]?.radius.trim()) && <p className="muted">Siêu cao là độ nghiêng mặt đường về phía bụng đường cong. Đoạn nối là chỗ mặt đường quay dần từ dốc ngang thường sang siêu cao.</p>}
    <p className="muted">Để trống bán kính thì tuyến gãy góc tại đỉnh đó, và một số luật cùng tầm nhìn trên bình đồ sẽ báo thiếu dữ liệu.</p>
    {problem && <p className="msg warning" role="alert">{problem}</p>}
  </section>;
}
