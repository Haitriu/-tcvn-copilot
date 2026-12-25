// Chi phí sơ bộ của cầu theo đơn giá người dùng nhập, đổi theo từng lần sửa. Hệ thống không có và không gợi ý đơn giá nào.
import { useState } from "react";
import { money, price } from "../CostCompare";
import { Group } from "./Fields";
import { vn, type StudioModel } from "./model";

const items = [
  { key: "deck", label: "Kết cấu nhịp", of: ["deck"] }, { key: "body", label: "Trụ, mố, bệ móng", of: ["stem", "cap", "abutment", "footing"] },
  { key: "pile", label: "Cọc", of: ["pile"] }, { key: "barrier", label: "Lan can", of: ["barrier"] }, { key: "approach", label: "Khối đắp cầu dẫn", of: ["approach"] },
] as const;
type Key = (typeof items)[number]["key"];
type Prices = Partial<Record<Key | "source", string>>;
type Amounts = Record<Key, number>;
const STORE = "don-gia-cau";
const group = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });

function load(): Prices {
  try { const v = JSON.parse(localStorage.getItem(STORE) ?? "{}"); return v && typeof v === "object" ? v : {}; } catch { return {}; }
}
function amounts(model: StudioModel) {
  const out = Object.fromEntries(items.map(i => [i.key, 0])) as Amounts;
  for (const p of model.pieces) {
    const item = items.find(i => (i.of as readonly string[]).includes(p.kind === "pier" ? p.part || "stem" : p.kind));
    if (item) out[item.key] += p.volume_m3;
  }
  return out;
}

export function BridgeCost({ model }: { model: StudioModel }) {
  const [prices, setPrices] = useState<Prices>(load);
  const save = (next: Prices) => { setPrices(next); try { localStorage.setItem(STORE, JSON.stringify(next)); } catch { /* chỉ mất phần nhớ lại */ } };
  const now = amounts(model);
  // Mốc đầu tiên là cầu lúc mở xưởng, tức bản đang lưu.
  const [base, setBase] = useState({ name: "lúc mở xưởng", amounts: now });
  const values = items.map(i => ({ ...i, value: price(prices[i.key]) }));
  const wrong = values.some(v => Number.isNaN(v.value));
  const counted = values.filter(v => v.value !== undefined && (now[v.key] > 0 || base.amounts[v.key] > 0));
  const left = values.filter(v => v.value === undefined && now[v.key] > 0);
  const total = (of: Amounts) => counted.reduce((sum, v) => sum + of[v.key] * v.value!, 0);
  const cost = total(now), change = cost - total(base.amounts);
  const area = (model.joints[model.joints.length - 1].sta - model.joints[0].sta) * (model.width[0] + model.width[1]);
  return <Group title="Chi phí sơ bộ" open={values.some(v => v.value !== undefined)}>
    <p className="studio-hint">Nhập đơn giá bạn có, đã gồm vật liệu, cốt thép và thi công. Khoản chưa biết thì để trống. Hệ thống không tự điền đơn giá. Số bạn nhập chỉ lưu trên máy này.</p>
    <div className="studio-prices">{items.map(i => <label key={i.key}>{i.label} (đồng/m³)
      <input inputMode="decimal" value={prices[i.key] ?? ""} aria-invalid={Number.isNaN(price(prices[i.key]))} onChange={e => save({ ...prices, [i.key]: e.target.value })}
        onBlur={() => { const v = price(prices[i.key]); if (v !== undefined && !Number.isNaN(v)) save({ ...prices, [i.key]: group.format(v) }); }}/></label>)}
      <label>Nguồn đơn giá<input value={prices.source ?? ""} maxLength={200} onChange={e => save({ ...prices, source: e.target.value })}/></label></div>
    {wrong ? <p className="msg bad" role="alert">Đơn giá phải là số không âm, ví dụ 5.000.000.</p> : counted.length > 0 && <div data-testid="studio-cost" aria-live="polite">
      <table><thead><tr><th>Khoản</th><th>Thể tích (m³)</th><th>Thành tiền</th></tr></thead>
        <tbody>{counted.map(v => <tr key={v.key}><td>{v.label}</td><td>{vn(now[v.key], 1)}</td><td>{money(now[v.key] * v.value!)}</td></tr>)}
          <tr><th colSpan={2}>Cộng các khoản đã nhập</th><th data-testid="studio-cost-total">{money(cost)}</th></tr></tbody></table>
      {area > 0 && <p>Các khoản này khoảng {money(cost / area)} cho mỗi m² mặt cầu.</p>}
      <p data-testid="studio-cost-change">So với bản {base.name}: {Math.abs(change) < 1 ? "không đổi" : `${change > 0 ? "tăng" : "giảm"} ${money(Math.abs(change))}`}.</p>
      <button type="button" onClick={() => setBase({ name: "vừa đặt làm mốc", amounts: now })}>Lấy bản này làm mốc so sánh</button>
      {left.length > 0 && <p className="msg warning">Chưa tính {left.map(v => v.label.toLowerCase()).join("; ")} vì chưa có đơn giá.</p>}
      <p className="studio-hint">Nguồn đơn giá: {prices.source?.trim() || "bạn chưa ghi"}. Chưa gồm gối cầu, khe co giãn, mặt đường, thoát nước, đất phải thu hồi, thiết kế và dự phòng. Chỉ để so các phương án, không dùng làm dự toán.</p>
    </div>}
  </Group>;
}
