import type { XY } from "./trace";
import { metres, ProfileChart, type Vertex } from "./ProfileChart";

export type ProfileRow = { sta: string; elev: string; curve_length: string };

/** Chiều dài tuyến theo elip WGS84. Máy chủ tính lại trên lưới chiếu của dự án, lệch khoảng 0,01%. */
export function routeLength(points: XY[]) {
  const rad = Math.PI / 180, a = 6378137, e2 = 0.00669438;
  return points.slice(1).reduce((sum, [lon, lat], i) => {
    const [lon0, lat0] = points[i], phi = (lat + lat0) / 2 * rad, w = 1 - e2 * Math.sin(phi) ** 2;
    return sum + Math.hypot((lon - lon0) * rad * Math.cos(phi) * a / Math.sqrt(w), (lat - lat0) * rad * a * (1 - e2) / w ** 1.5);
  }, 0);
}

export const parseProfile = (rows: ProfileRow[]) => rows.map(r => ({
  sta: Number(r.sta), elev: Number(r.elev), curve_length: r.curve_length.trim() ? Number(r.curve_length) : null,
}));

/** Lỗi đầu tiên của bảng đỉnh, hoặc chuỗi rỗng. Máy chủ vẫn kiểm lại với chiều dài chính xác. */
export function profileError(rows: ProfileRow[], length: number): string {
  if (rows.some(r => !r.sta.trim() || !r.elev.trim())) return "Nhập đủ lý trình và cao độ cho mọi đỉnh, hoặc xóa dòng trống.";
  const points = parseProfile(rows);
  let sta = 0, half = 0;
  for (const [i, p] of [...points, { sta: length, elev: 0, curve_length: null }].entries()) {
    const name = i < points.length ? `Đỉnh ${i + 1}` : "Cuối tuyến";
    if (p.sta <= sta) return i < points.length ? `${name}: lý trình phải lớn hơn ${metres(sta, 2)} m.`
      : `Đỉnh cuối nằm ngoài tuyến dài ${metres(length)} m.`;
    if (p.curve_length !== null && p.curve_length <= 0) return `${name}: chiều dài cong đứng phải lớn hơn 0, hoặc để trống.`;
    const next = (p.curve_length ?? 0) / 2;
    if (half + next > p.sta - sta) return `${name}: đường cong đứng chồng lên đỉnh trước hoặc vượt đầu, cuối tuyến.`;
    sta = p.sta; half = next;
  }
  return "";
}

/** Bảng đỉnh trắc dọc trung gian của tuyến tự vẽ. Không có dòng nào thì trắc dọc nối thẳng hai đầu. */
export function ProfileTable({ points, zStart, zEnd, rows, onChange }: {
  points: XY[]; zStart: string; zEnd: string; rows: ProfileRow[]; onChange: (rows: ProfileRow[]) => void;
}) {
  const length = routeLength(points);
  const problem = rows.length ? profileError(rows, length) : "";
  const ends = zStart.trim() && zEnd.trim() && length > 0;
  const vertices: Vertex[] | null = ends && !problem
    ? [{ sta: 0, elev: Number(zStart) }, ...parseProfile(rows), { sta: length, elev: Number(zEnd) }] : null;
  const edit = (i: number, key: keyof ProfileRow, value: string) => onChange(rows.map((r, k) => k === i ? { ...r, [key]: value } : r));
  return <section className="profile-table" aria-label="Trắc dọc">
    <div className="table-heading"><strong>Đỉnh trắc dọc</strong>
      <span className="muted">{length > 0 ? <>Tuyến dài khoảng <b data-testid="route-length">{metres(length)}</b> m</> : "Vẽ tuyến để biết chiều dài"}</span></div>
    {rows.length > 0 && <table><thead><tr><th>Lý trình (m)</th><th>Cao độ (m)</th><th>Cong đứng (m)</th><th /></tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i}>
        {([["sta", "Lý trình"], ["elev", "Cao độ"], ["curve_length", "Chiều dài cong đứng"]] as const).map(([key, label]) =>
          <td key={key}><input type="number" step="any" aria-label={`${label} đỉnh ${i + 1}`} value={r[key]}
            placeholder={key === "curve_length" ? "Không" : ""} onChange={e => edit(i, key, e.target.value)} /></td>)}
        <td><button type="button" className="s" aria-label={`Xóa đỉnh ${i + 1}`} onClick={() => onChange(rows.filter((_, k) => k !== i))}>✕</button></td>
      </tr>)}</tbody></table>}
    <button type="button" className="s" disabled={length <= 0} onClick={() => onChange([...rows, { sta: "", elev: "", curve_length: "" }])}>Thêm đỉnh</button>
    {!rows.length && <p className="muted">Thêm đỉnh để làm dốc lên, dốc xuống, ví dụ cầu vượt. Không có đỉnh thì nối thẳng cao độ đầu và cuối.</p>}
    {problem && <p className="msg warning" role="alert">{problem}</p>}
    {vertices && <ProfileChart points={vertices} />}
  </section>;
}
