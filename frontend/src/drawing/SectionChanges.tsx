import { metres } from "./ProfileChart";
import { leftLabel, parseSide, RightSide, sideError, type Side } from "./RightSide";

const fields = [
  ["sta", "Từ lý trình (m)", "any"], ["lanes", "Số làn mỗi chiều", "1"], ["lane_width", "Bề rộng làn (m)", "0.01"],
  ["shoulder_width", "Lề mỗi bên (m)", "0.01"], ["median_width", "Dải phân cách (m)", "0.01"],
  ["taper", "Dài vuốt nối (m)", "any"],
] as const;
export type SectionRow = Record<(typeof fields)[number][0], string> & { right: Side | null };
type Widths = Omit<SectionRow, "sta" | "taper">;

export const parseSections = (rows: SectionRow[]) => rows.map(r => ({
  sta: Number(r.sta), lanes: Number(r.lanes), lane_width: Number(r.lane_width),
  shoulder_width: Number(r.shoulder_width), median_width: Number(r.median_width), taper: Number(r.taper), right: parseSide(r.right),
}));

/** Lỗi đầu tiên của các chỗ đổi mặt cắt, hoặc chuỗi rỗng. Máy chủ vẫn kiểm lại với chiều dài chính xác. */
export function sectionsError(rows: SectionRow[], length: number | null): string {
  let last = 0;
  for (const [i, r] of parseSections(rows).entries()) {
    const name = `Chỗ đổi mặt cắt ${i + 1}`;
    if (!rows[i].sta.trim()) return `${name}: nhập lý trình.`;
    if (!(r.sta >= last + 1)) return `${name}: lý trình phải sau ${metres(last, 2)} m ít nhất 1 m.`;
    if (length !== null && r.sta >= length) return `${name}: nằm ngoài tuyến dài ${metres(length)} m.`;
    if (!(Number.isInteger(r.lanes) && r.lanes >= 1 && r.lanes <= 10)) return `${name}: số làn mỗi chiều từ 1 đến 10.`;
    if (!(r.lane_width > 0 && r.lane_width <= 12)) return `${name}: bề rộng làn lớn hơn 0 và không quá 12 m.`;
    if (!(r.shoulder_width >= 0 && r.shoulder_width <= 10)) return `${name}: lề từ 0 đến 10 m.`;
    const right = sideError(rows[i].right);
    if (right) return `${name}: ${right}`;
    if (!(r.median_width >= 0 && r.median_width <= 50)) return `${name}: dải phân cách từ 0 đến 50 m.`;
    if (!(r.taper >= 0 && r.taper <= 1000)) return `${name}: vuốt nối từ 0 đến 1.000 m.`;
    last = r.sta + r.taper;
    if (length !== null && last > length - 1) return `${name}: vuốt nối phải xong trước cuối tuyến ${metres(length)} m ít nhất 1 m.`;
  }
  return "";
}

/** Các chỗ mặt cắt đổi dọc tuyến. Không có chỗ nào thì mặt cắt đầu tuyến dùng cho cả tuyến. */
export function SectionChanges({ first, length, rows, onChange }: {
  first: Widths; length: number | null; rows: SectionRow[]; onChange: (rows: SectionRow[]) => void;
}) {
  const problem = sectionsError(rows, length);
  const { lanes, lane_width, shoulder_width, median_width, right } = rows[rows.length - 1] ?? first;
  return <section className="section-changes" aria-label="Mặt cắt đổi theo đoạn">
    {rows.map((r, i) => <fieldset key={i}>
      <legend>Chỗ đổi mặt cắt {i + 1}</legend>
      <div className="site-dims">{fields.map(([key, label, step]) => <label key={key}>{leftLabel(label, r.right)}
        <input type="number" min={0} step={step} value={r[key]} aria-label={`${label}, chỗ đổi ${i + 1}`}
          placeholder={key === "shoulder_width" || key === "median_width" ? "Chưa khai" : key === "taper" ? "Đổi ngay" : undefined}
          onChange={e => onChange(rows.map((x, k) => k === i ? { ...x, [key]: e.target.value } : x))} /></label>)}</div>
      <RightSide left={r} right={r.right} where={`, chỗ đổi ${i + 1}`} onChange={next => onChange(rows.map((x, k) => k === i ? { ...x, right: next } : x))} />
      <button type="button" className="s" aria-label={`Xóa chỗ đổi ${i + 1}`} onClick={() => onChange(rows.filter((_, k) => k !== i))}>Xóa</button>
    </fieldset>)}
    <button type="button" className="s" disabled={!length || rows.length >= 50}
      onClick={() => onChange([...rows, { sta: "", lanes, lane_width, shoulder_width, median_width, right, taper: "" }])}>Thêm chỗ đổi mặt cắt</button>
    <p className="muted">{rows.length ? "Vuốt nối bắt đầu từ lý trình này, bề rộng đổi đều tới khi đủ. Hệ thống chưa kiểm chiều dài vuốt nối theo tiêu chuẩn. Dốc ngang dùng chung cả tuyến."
      : "Dùng khi số làn, bề rộng làn, lề hoặc dải phân cách thay đổi dọc tuyến."}</p>
    {problem && <p className="msg warning" role="alert">{problem}</p>}
  </section>;
}
