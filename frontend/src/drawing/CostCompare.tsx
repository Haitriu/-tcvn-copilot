// So chi phí sơ bộ các phương án theo đơn giá người dùng nhập. Hệ thống không có và không gợi ý đơn giá nào.
import { useState } from "react";

export interface Quantities {
  label: string; cut: number | null; fill: number | null; surface: number | null; houses: number | null;
  /** Đào đắp không tính được trên toàn tuyến. */
  partial: boolean;
}
type Item = "cut" | "fill" | "surface" | "houses";
const items: { key: Item; label: string; unit: string }[] = [
  { key: "cut", label: "Đào đất", unit: "đồng/m³" }, { key: "fill", label: "Đắp đất", unit: "đồng/m³" },
  { key: "surface", label: "Mặt đường", unit: "đồng/m²" }, { key: "houses", label: "Bồi thường một nhà bị chạm", unit: "đồng/nhà" },
];
const STORE = "don-gia-so-bo";
const group = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 0 });
export type Prices = Partial<Record<Item | "source", string>>;

/** Dấu chấm và dấu cách là phân cách hàng nghìn, dấu phẩy là phần lẻ. Trả NaN khi không đọc được. */
export function price(text = "") {
  const clean = text.replace(/[\s.]/g, "").replace(",", ".");
  return clean === "" ? undefined : /^\d+(\.\d+)?$/.test(clean) ? Number(clean) : NaN;
}
export function money(v: number) {
  const size = Math.abs(v), [unit, name] = size >= 1e9 ? [1e9, "tỷ"] : [1e6, "triệu"];
  return `${new Intl.NumberFormat("vi-VN", { maximumSignificantDigits: 4 }).format(v / unit)} ${name} đồng`;
}
function load(): Prices {
  try { const v = JSON.parse(localStorage.getItem(STORE) ?? "{}"); return v && typeof v === "object" ? v : {}; } catch { return {}; }
}

/** Đơn giá người dùng nhập, nhớ trên trình duyệt này. */
export function usePrices() {
  const [prices, setPrices] = useState<Prices>(load);
  const save = (next: Prices) => { setPrices(next); try { localStorage.setItem(STORE, JSON.stringify(next)); } catch { /* chỉ mất phần nhớ lại */ } };
  return [prices, save] as const;
}

export function PriceFields({ prices, save }: { prices: Prices; save: (next: Prices) => void }) {
  return <div className="cost-fields">
    {items.map(i => <label key={i.key}>{i.label} ({i.unit})
      <input inputMode="decimal" value={prices[i.key] ?? ""} aria-invalid={Number.isNaN(price(prices[i.key]))}
        onChange={e => save({ ...prices, [i.key]: e.target.value })}
        onBlur={() => { const v = price(prices[i.key]); if (v !== undefined && !Number.isNaN(v)) save({ ...prices, [i.key]: group.format(v) }); }}/></label>)}
    <label>Nguồn đơn giá<input value={prices.source ?? ""} maxLength={200} onChange={e => save({ ...prices, source: e.target.value })}/></label>
  </div>;
}

/** `ranked`: đơn giá đã được nhập ở phần tìm phương án, ở đây chỉ hiện kết quả. */
export function CostCompare({ rows, chosen, prices, save, ranked }: {
  rows: Quantities[]; chosen: number; prices: Prices; save: (next: Prices) => void; ranked: boolean;
}) {
  const values = items.map(i => ({ ...i, value: price(prices[i.key]) }));
  const wrong = values.some(v => Number.isNaN(v.value));
  const used = values.filter(v => v.value !== undefined && !Number.isNaN(v.value));
  // Thiếu một khối lượng ở một phương án thì bỏ khoản đó ở mọi phương án, nếu không tổng sẽ không so được.
  const counted = used.filter(u => rows.every(r => r[u.key] !== null));
  const missing = used.filter(u => !counted.includes(u));
  const totals = rows.map(r => counted.reduce((sum, u) => sum + (r[u.key] as number) * u.value!, 0));
  return <details key={String(ranked)} className="cost-compare" data-testid="cost-compare" open={ranked || undefined}>
    <summary>So chi phí sơ bộ</summary>
    {!ranked && <><p className="muted">Nhập đơn giá bạn có, khoản nào chưa biết thì để trống. Hệ thống không tự điền đơn giá. Số bạn nhập chỉ lưu trên máy này.</p>
      <PriceFields prices={prices} save={save}/></>}
    {wrong && <p className="msg bad" role="alert">Đơn giá phải là số không âm, ví dụ 120.000.</p>}
    {!wrong && counted.length > 0 && <div className="clearance-table"><table>
      <caption>Chi phí các khoản đã nhập</caption>
      <thead><tr><th scope="col">Tuyến</th><th scope="col">Ước tính</th><th scope="col">So với bản đang xem</th></tr></thead>
      <tbody>{rows.map((r, i) => <tr key={r.label} aria-current={i === chosen || undefined}>
        <th scope="row">{r.label}</th><td>{money(totals[i])}</td>
        <td>{i === 0 ? "" : totals[i] === totals[0] ? "bằng nhau" : `${totals[i] > totals[0] ? "tăng" : "giảm"} ${money(Math.abs(totals[i] - totals[0]))}`}</td>
      </tr>)}</tbody>
    </table></div>}
    {!wrong && missing.length > 0 && <p className="msg warning">Chưa tính {missing.map(m => m.label.toLowerCase()).join(", ")} vì thiếu khối lượng.
      {missing.some(m => m.key === "houses") && " Muốn có số nhà, hãy bật “Ưu tiên ít chạm nhà” rồi tìm lại."}</p>}
    {!wrong && counted.some(u => u.key === "cut" || u.key === "fill") && rows.some(r => r.partial) &&
      <p className="msg warning">Đào đắp chỉ tính được trên một phần tuyến, nên các tổng này không so được trực tiếp.</p>}
    {!wrong && counted.length > 0 && <p className="muted">Gồm: {counted.map(u => u.label.toLowerCase()).join(", ")}. Nguồn đơn giá: {prices.source?.trim() || "bạn chưa ghi"}.
      Chưa gồm cầu cống, thoát nước, đất phải thu hồi, thiết kế và dự phòng. Chỉ để so các phương án, không dùng làm dự toán.</p>}
  </details>;
}
