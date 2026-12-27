import { hasRoutes, type DxfCandidate, type DxfPlacement, type DxfPlan } from "./api";
import { place, PointInput } from "./PdfPlan";
import type { XY } from "./trace";

const meters = (v: number) => v.toLocaleString("vi-VN", { maximumFractionDigits: 1 });
const units: [number, string][] = [[1, "mét"], [.1, "đêximét"], [.01, "xentimét"], [.001, "milimét"]];

export interface Placed extends DxfPlacement { line: XY[]; picked: number; drawn: number }

/** Đổi chỗ hai trục: bản vẽ trắc địa hay ghi X là hướng Bắc, hiện lên thì bị lật. */
const flip = (shape: XY[]) => shape.map(([x, y]): XY => [y, x]);

/** Đặt nét có tọa độ cục bộ theo hai điểm trên bản đồ. Chưa chọn đơn vị thì lấy đơn vị gần khoảng cách hai điểm nhất. */
export function placeShape(source: XY[], anchors: XY[], unit?: number, flipped = false): Placed | null {
  if (anchors.length !== 2) return null;
  const shape = flipped ? flip(source) : source;
  const [start, toward] = anchors, raw = place(shape, start, toward);
  if (raw.picked < 1 || !raw.drawn) return null;
  const off = (u: number) => Math.abs(Math.log(raw.picked / (raw.drawn * u)));
  const u = unit ?? units.map(([v]) => v).reduce((a, b) => off(b) < off(a) ? b : a);
  const { line, picked, drawn } = place(shape.map(([x, y]): XY => [x * u, y * u]), start, toward);
  return drawn < 1 ? null : { line, picked, drawn, start, toward, unit: u, flipped };
}

/** Hình nét để người dùng biết đầu nào là đầu tuyến, vì tệp chưa có vị trí thật. */
function Shape({ points }: { points: XY[] }) {
  const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
  const x0 = Math.min(...xs), y1 = Math.max(...ys), w = Math.max(...xs) - x0, h = y1 - Math.min(...ys);
  // Quy về khung rộng 1000: trình duyệt giới hạn cỡ chữ, bản vẽ milimét để nguyên số thì chữ bé tí.
  const span = 1000, k = span / (Math.max(w, h * 1.6) || 1), pad = span * .12, size = span * .045, left = (span - w * k) / 2;
  const at = ([x, y]: XY) => [(x - x0) * k + left + pad, (y1 - y) * k + pad];
  return <svg className="pdf-figure" data-testid="dxf-shape" viewBox={`0 0 ${span + 2 * pad} ${h * k + 2 * pad}`} role="img" aria-label="Hình nét đã chọn, đánh dấu đầu và cuối">
    <polyline className="line" points={points.map(p => at(p).join(",")).join(" ")}/>
    {([["Đầu", points[0], "start"], ["Cuối", points[points.length - 1], "end"]] as const).map(([label, p, kind]) => {
      const [x, y] = at(p);
      return <g key={kind} className={kind}><circle cx={x} cy={y} r={size * .4}/><text x={x} y={y - size * .8} fontSize={size} textAnchor="middle">{label}</text></g>;
    })}
  </svg>;
}

/** Bản vẽ không nói rõ tim tuyến (DXF không có lớp TIM_TUYEN, IFC và LandXML có nhiều tuyến) hoặc chưa có vị trí thật: để người dùng chỉ ra. */
export function DxfPick({ plan, file, chosen, anchors, placed, flipped, onAnchors, onUnit, onFlip, onChoose, onUse }: {
  plan: DxfPlan; file: File; chosen: DxfCandidate | null; anchors: XY[]; placed: Placed | null; flipped: boolean;
  onAnchors: (points: XY[]) => void; onUnit: (unit: number) => void; onFlip: (flipped: boolean) => void; onChoose: (c: DxfCandidate) => void; onUse: () => void;
}) {
  const routes = hasRoutes(file);
  const item = routes ? "tuyến" : "nét";
  const shape = chosen && !chosen.line ? chosen.shape : null;
  const gap = placed ? (placed.picked - placed.drawn) / placed.drawn * 100 : 0;
  return <section className="dxf-pick" data-testid="dxf-pick" aria-label="Chọn tim tuyến">
    <h3>{routes ? plan.default_layer ? "Tuyến này nằm ở đâu?" : "Cần kiểm tuyến nào?" : "Nét nào là tim tuyến?"}</h3>
    <p className="muted">{file.name} {routes && !plan.default_layer ? "có nhiều tuyến" : plan.default_layer ? "chưa có vị trí thật trên bản đồ" : "không có lớp TIM_TUYEN đọc được"}. Chọn một {item}{plan.candidates.some(c => c.line) && ", rồi bấm “Phóng tới tuyến” trên bản đồ để đối chiếu"}.</p>
    {plan.warnings.map(w => <p key={w} className="msg warning">{w}</p>)}
    {!plan.candidates.length && <p className="msg error">{routes ? "Không có tuyến nào dùng được."
      : "Không có nét liền nào dùng được. Tim tuyến phải là LINE, ARC hoặc POLYLINE nối liền nhau, không phân nhánh."}</p>}
    {plan.candidates.length > 0 && <div className="dxf-list"><table>
      <thead><tr><th>{routes ? "Tuyến" : "Lớp"}</th><th>Chiều dài ({!routes && plan.candidates.some(c => c.shape) ? "đơn vị bản vẽ" : "m"})</th><th>Số đoạn</th><th>Cung</th></tr></thead>
      <tbody>{plan.candidates.map(c => <tr key={c.layer + "/" + c.part}>
        <th scope="row"><label><input type="radio" name="dxf-candidate" disabled={!c.line && !c.shape} checked={c === chosen} onChange={() => onChoose(c)}/> {c.layer}{!routes && c.part > 1 && ` (nét ${c.part})`}</label>
          {!c.line && <small>{c.shape ? "Tọa độ không khớp dự án, cần tự đặt lên bản đồ" : "Tọa độ không khớp hệ của dự án"}</small>}</th>
        <td>{meters(c.length_m)}</td><td>{c.segments}</td><td>{c.arcs}</td>
      </tr>)}</tbody>
    </table></div>}
    {shape && <>
      <h3>Đặt lên bản đồ</h3>
      <Shape points={flipped ? flip(shape) : shape}/>
      {!routes && <label className="dxf-flip"><input type="checkbox" checked={flipped} onChange={e => onFlip(e.target.checked)}/> Lật hình (đánh dấu khi tuyến rẽ ngược chiều so với thực tế)</label>}
      <p className="muted">Bấm trên bản đồ chỗ đầu tuyến, rồi chỗ cuối tuyến. Bấm lần thứ ba để đặt lại từ đầu.</p>
      <div className="pdf-points">
        <PointInput label="1. Điểm đầu tuyến" value={anchors[0]} onPoint={p => onAnchors([p, ...anchors.slice(1)])}/>
        {anchors.length > 0 && <PointInput label="2. Điểm cuối tuyến" value={anchors[1]} onPoint={p => onAnchors([anchors[0], p])}/>}</div>
      {placed && <>
        {!routes && <label>Đơn vị bản vẽ
          <select data-testid="dxf-unit" value={String(placed.unit)} onChange={e => onUnit(Number(e.target.value))}>{units.map(([v, name]) => <option key={v} value={String(v)}>{name}</option>)}</select></label>}
        <p className={Math.abs(gap) > 20 ? "msg warning" : "pdf-check"} data-testid="dxf-distance">Hai điểm chọn cách nhau <strong>{meters(placed.picked)} m</strong>, hai đầu {item} theo bản vẽ cách nhau <strong>{meters(placed.drawn)} m</strong>, chênh <strong>{gap > 0 && "+"}{meters(gap)}%</strong>. Tuyến giữ đúng chiều dài bản vẽ. Nếu chênh nhiều, hãy xem lại hai điểm{!routes && " và đơn vị"}.</p>
      </>}
    </>}
    <button type="button" className="p" disabled={!chosen || !!shape && !placed} onClick={onUse}>Dùng {item} này làm tim tuyến</button>
  </section>;
}
