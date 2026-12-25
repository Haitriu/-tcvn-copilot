const fields = [["lanes", "Số làn bên phải", "1"], ["lane_width", "Bề rộng làn bên phải (m)", "0.01"], ["shoulder_width", "Lề bên phải (m)", "0.01"]] as const;
export type Side = Record<(typeof fields)[number][0], string>;

const number = (v: string) => Number(v.replace(",", "."));
export const parseSide = (r: Side | null) => r && { lanes: number(r.lanes), lane_width: number(r.lane_width), shoulder_width: number(r.shoulder_width) };

/** Lỗi của phần khai bên phải, hoặc chuỗi rỗng. */
export function sideError(side: Side | null): string {
  const r = parseSide(side);
  if (!r) return "";
  if (!(Number.isInteger(r.lanes) && r.lanes >= 1 && r.lanes <= 10)) return "Số làn bên phải từ 1 đến 10.";
  if (!(r.lane_width > 0 && r.lane_width <= 12)) return "Bề rộng làn bên phải lớn hơn 0 và không quá 12 m.";
  return r.shoulder_width >= 0 && r.shoulder_width <= 10 ? "" : "Lề bên phải từ 0 đến 10 m.";
}

/** Khi hai bên khác nhau, các ô chung chỉ còn là số của bên trái. */
export const leftLabel = (label: string, right: Side | null, oneWay = false) => oneWay ? label.replace("Số làn mỗi chiều", "Tổng số làn") : right ? label.replace(/mỗi (chiều|bên)/, "bên trái").replace(/^Bề rộng làn/, "Bề rộng làn bên trái") : label;

/** Đường một chiều chưa đi cùng dải phân cách, hai bên khác nhau và chỗ đổi mặt cắt, nên các phần đó được ẩn và không gửi đi. */
export function OneWay({ on, onChange }: { on: boolean; onChange: (on: boolean) => void }) {
  return <div className="right-side">
    <label className="check"><input type="checkbox" checked={on} onChange={e => onChange(e.target.checked)} /> Đường một chiều</label>
    {on && <p className="muted">Xe đi từ đầu tuyến tới cuối tuyến. Số làn là tổng số làn, dùng cho cả tuyến.</p>}
  </div>;
}

/** Bật khi hai bên khác nhau. Bật lên thì chép sẵn số của bên trái để chỉ sửa chỗ khác. `where` để phân biệt các ô cùng tên. */
export function RightSide({ left, right, where = "", onChange }: {
  left: Side; right: Side | null; where?: string; onChange: (right: Side | null) => void;
}) {
  const problem = sideError(right);
  return <div className="right-side">
    <label className="check"><input type="checkbox" checked={!!right} aria-label={`Hai bên khác nhau${where}`}
      onChange={e => onChange(e.target.checked ? { lanes: left.lanes, lane_width: left.lane_width, shoulder_width: left.shoulder_width } : null)} /> Hai bên khác nhau</label>
    {right && <>
      <p className="muted">Trái, phải nhìn theo chiều lý trình tăng.</p>
      <div className="site-dims">{fields.map(([key, label, step]) => <label key={key}>{label}
        <input type="number" min={0} step={step} value={right[key]} aria-label={label + where} placeholder={key === "shoulder_width" ? "Chưa khai" : undefined}
          onChange={e => onChange({ ...right, [key]: e.target.value })} /></label>)}</div>
      {problem && <p className="msg warning" role="alert">{problem}</p>}
    </>}
  </div>;
}
