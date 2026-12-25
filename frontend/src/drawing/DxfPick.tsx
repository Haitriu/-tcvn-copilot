import { hasRoutes, type DxfCandidate, type DxfPlan } from "./api";

const meters = (v: number) => v.toLocaleString("vi-VN", { maximumFractionDigits: 1 });

/** Bản vẽ không nói rõ tim tuyến (DXF không có lớp TIM_TUYEN, IFC và LandXML có nhiều tuyến): để người dùng chỉ ra. */
export function DxfPick({ plan, file, chosen, onChoose, onUse }: {
  plan: DxfPlan; file: File; chosen: DxfCandidate | null; onChoose: (c: DxfCandidate) => void; onUse: () => void;
}) {
  const routes = hasRoutes(file);
  const item = routes ? "tuyến" : "nét";
  return <section className="dxf-pick" data-testid="dxf-pick" aria-label="Chọn tim tuyến">
    <h3>{routes ? "Cần kiểm tuyến nào?" : "Nét nào là tim tuyến?"}</h3>
    <p className="muted">{file.name} {routes ? "có nhiều tuyến" : "không có lớp TIM_TUYEN đọc được"}. Chọn một {item}, rồi bấm “Phóng tới tuyến” trên bản đồ để đối chiếu.</p>
    {plan.warnings.map(w => <p key={w} className="msg warning">{w}</p>)}
    {!plan.candidates.length && <p className="msg error">{routes ? "Không có tuyến nào dùng được."
      : "Không có nét liền nào dùng được. Tim tuyến phải là LINE, ARC hoặc POLYLINE nối liền nhau, không phân nhánh."}</p>}
    {plan.candidates.length > 0 && <div className="dxf-list"><table>
      <thead><tr><th>{routes ? "Tuyến" : "Lớp"}</th><th>Chiều dài (m)</th><th>Số đoạn</th><th>Cung</th></tr></thead>
      <tbody>{plan.candidates.map(c => <tr key={c.layer + "/" + c.part}>
        <th scope="row"><label><input type="radio" name="dxf-candidate" disabled={!c.line} checked={c === chosen} onChange={() => onChoose(c)}/> {c.layer}{!routes && c.part > 1 && ` (nét ${c.part})`}</label>
          {!c.line && <small>Tọa độ không khớp hệ của dự án</small>}</th>
        <td>{meters(c.length_m)}</td><td>{c.segments}</td><td>{c.arcs}</td>
      </tr>)}</tbody>
    </table></div>}
    <button type="button" className="p" disabled={!chosen} onClick={onUse}>Dùng {item} này làm tim tuyến</button>
  </section>;
}
