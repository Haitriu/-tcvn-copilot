// Chi phí sơ bộ của cầu theo đơn giá người dùng nhập, đổi theo từng lần sửa. Hệ thống không có và không gợi ý đơn giá nào.
import { useEffect, useRef, useState } from "react";
import { money, price } from "../CostCompare";
import type { BridgeDeclaration } from "../bridge";
import { Group, Num } from "./Fields";
import { problem, studioApi, vn, type SpanLayout, type SpanOptions, type StudioModel } from "./model";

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

/** 30, 30, 50 thành "2 × 30 + 50". */
function spell(spans: number[]) {
  const groups: [number, number][] = [];
  for (const s of spans) { const last = groups[groups.length - 1]; if (last && Math.abs(last[1] - s) < .03) last[0]++; else groups.push([1, s]); }
  return groups.map(([n, s]) => n > 1 ? `${n} × ${vn(s)}` : vn(s)).join(" + ") + " m";
}

/** Bản nháp mới theo một cách chia nhịp; hình dầm và loại dầm lấy theo nhịp dài nhất như máy chủ. */
function apply(form: BridgeDeclaration, layout: SpanLayout) {
  const next = structuredClone(form), like = form.spans.reduce((a, b) => (b.length ?? 0) > (a.length ?? 0) ? b : a);
  next.sta_from = layout.sta_from;
  if (next.approach_start && layout.approach_start_m !== null) next.approach_start.length = layout.approach_start_m;
  if (next.approach_end && layout.approach_end_m !== null) next.approach_end.length = layout.approach_end_m;
  next.spans = layout.spans.map((length, i) => ({ ...structuredClone(like), length, deck_depth: layout.depths[i] }));
  if (next.pier?.foundation?.piles && layout.pier_pile_m) next.pier.foundation.piles.length = layout.pier_pile_m;
  if (next.abutment?.foundation?.piles && layout.abutment_pile_m) next.abutment.foundation.piles.length = layout.abutment_pile_m;
  return next;
}

function SpanFinder({ id, form, rates, onUse }: { id: string; form: BridgeDeclaration; rates: Partial<Record<Key, number>>; onUse: (form: BridgeDeclaration) => void }) {
  const lengths = form.spans.map(s => s.length ?? 0), main = lengths.indexOf(Math.max(...lengths)), thick = Math.max(form.pier?.along ?? 0, form.pier?.cap?.along ?? 0);
  // Mặc định: giữ thoáng nhịp dài nhất và không cho dầm cao hơn bản đang có.
  const [given, setGiven] = useState(() => ({
    clear_sta: Math.round(((form.sta_from ?? 0) + lengths.slice(0, main).reduce((t, v) => t + v, 0) + lengths[main] / 2) * 100) / 100,
    clear_width: Math.max(0, Math.floor(lengths[main] - thick)), depth_max: Math.max(...form.spans.map(s => s.deck_depth ?? 0)), wall_max: 0,
  }));
  const [found, setFound] = useState<{ data: SpanOptions; key: string; form: BridgeDeclaration }>(), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const job = useRef<AbortController>();
  useEffect(() => () => job.current?.abort(), []);
  const missing = (["deck", "body", ...(form.pier?.foundation?.piles || form.abutment?.foundation?.piles ? ["pile"] as const : []),
    ...(given.wall_max ? ["approach"] as const : [])] as const).filter(k => rates[k] === undefined);
  // Dùng một cách rồi thì danh sách vẫn đúng: hai đầu cầu và quy luật dầm lấy từ bản lúc tìm.
  const [used, setUsed] = useState("");
  const now = JSON.stringify(form), stale = !!found && (found.key !== JSON.stringify(given) || now !== JSON.stringify(found.form) && now !== used);
  const find = async () => {
    job.current?.abort();
    const { signal } = job.current = new AbortController();
    setBusy(true); setError("");
    try { const data = await studioApi(id).spans(form, { ...given, wall_max: given.wall_max || undefined }, signal); setFound({ data, key: JSON.stringify(given), form }); setUsed(""); }
    catch (e) { if (!signal.aborted) { setFound(undefined); setError(problem(e)); } }
    finally { if (!signal.aborted) setBusy(false); }
  };
  const cost = (l: SpanLayout) => items.reduce((t, i) => t + l.volumes[i.key] * (rates[i.key] ?? 0), 0);
  const before = found && cost(found.data.current), ranked = found ? [...found.data.options].sort((a, b) => cost(a) - cost(b)) : [];
  const length = (l: SpanLayout) => l.spans.reduce((t, v) => t + v, 0);
  // Cách rẻ nhất của từng chiều dài cầu đứng trước, còn chỗ thì thêm các cách rẻ kế tiếp.
  const best = ranked.filter((l, i) => ranked.findIndex(o => Math.abs(length(o) - length(l)) < .05) === i);
  const shown = [...best, ...ranked.filter(l => !best.includes(l))].slice(0, 5).sort((a, b) => cost(a) - cost(b));
  const difference = (v: number) => Math.abs(v) < 1 ? "bằng bản đang có" : `${v < 0 ? "rẻ hơn" : "đắt hơn"} ${money(Math.abs(v))}`;
  const use = (next: BridgeDeclaration) => { setUsed(JSON.stringify(next)); onUse(next); };
  return <Group title="Tìm cách chia nhịp rẻ hơn" open={!!found}>
    <p className="studio-hint">Hệ thống giữ nguyên mặt đường, thử nhiều cách chia nhịp rồi xếp theo đơn giá ở trên. Nhập đúng bề rộng đường bên dưới để có thêm lựa chọn.</p>
    <Num label="Tim đường bên dưới" step={1} value={given.clear_sta} signed onChange={clear_sta => setGiven({ ...given, clear_sta })}/>
    <Num label="Bề rộng không đặt trụ" step={1} min={0} value={given.clear_width} onChange={clear_width => setGiven({ ...given, clear_width })}/>
    <Num label="Dầm cao tối đa" step={.1} value={given.depth_max} onChange={depth_max => setGiven({ ...given, depth_max })}/>
    <p className="studio-hint">Dầm cao hơn thì được nhịp dài hơn, nhưng tĩnh không giảm đúng phần tăng thêm.</p>
    {(form.approach_start || form.approach_end) && <><Num label="Đắp cao tối đa ở đầu cầu" step={.5} min={0} value={given.wall_max} onChange={wall_max => setGiven({ ...given, wall_max })}/>
      <p className="studio-hint">Để 0 thì giữ nguyên chiều dài cầu. Nhập số mét thì hệ thống thử đổi chiều dài cầu: ngắn lại nếu còn được đắp cao thêm, dài ra nếu khối đắp đang cao quá mức này.
        {found && ` Hiện khối đắp cao ${vn(found.data.current.wall_m)} m ở đầu cầu.`}</p></>}
    <button type="button" className="p" disabled={busy || !!missing.length || !form.pier} onClick={() => void find()}>{busy ? "Đang thử…" : "Tìm cách chia nhịp"}</button>
    {!form.pier ? <p className="msg info">Cần khai báo trụ trước.</p> : missing.length > 0 &&
      <p className="msg info">Cần đơn giá của {missing.map(k => items.find(i => i.key === k)!.label.toLowerCase()).join("; ")} để xếp hạng.</p>}
    {error && <p className="msg bad" role="alert">{error}</p>}
    {found && !missing.length && <div data-testid="span-options" aria-live="polite">
      {stale && <p className="msg warning">Cầu hoặc số liệu đã đổi sau khi tìm. Hãy tìm lại.</p>}
      <p>{!ranked.length ? "Không có cách chia nào khác hợp với số liệu này." : cost(ranked[0]) < before! - 1 ? `Đã thử ${ranked.length} cách. Bản lúc tìm: ${money(before!)}.`
        : `Đã thử ${ranked.length} cách, không cách nào rẻ hơn bản lúc tìm (${money(before!)}).`}</p>
      <ul className="studio-versions">{shown.map(l => <li key={l.sta_from + ":" + l.spans.join()} data-testid="span-option">
        <span>{spell(l.spans)}<small>{money(cost(l))}, {difference(cost(l) - before!)}{Math.abs(length(l) - length(found.data.current)) > .05 && ` · cầu dài ${vn(length(l))} m, đắp cao ${vn(l.wall_m)} m`} · dầm cao {[...new Set(l.depths)].map(d => vn(d)).join(" và ")} m
          {l.pier_pile_m !== null && l.pier_pile_m !== found.data.current.pier_pile_m && ` · cọc trụ ${vn(l.pier_pile_m)} m`}
          {l.abutment_pile_m !== null && l.abutment_pile_m !== found.data.current.abutment_pile_m && ` · cọc mố ${vn(l.abutment_pile_m)} m`}</small></span>
        <button type="button" disabled={stale} aria-label={"Dùng " + spell(l.spans)} onClick={() => use(apply(found.form, l))}>Dùng</button></li>)}</ul>
      <ul className="studio-hint">{found.data.notes.map(n => <li key={n}>{n}</li>)}</ul>
    </div>}
  </Group>;
}

export function BridgeCost({ id, form, model, onUse }: { id: string; form: BridgeDeclaration | null; model: StudioModel; onUse: (form: BridgeDeclaration) => void }) {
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
  return <><Group title="Chi phí sơ bộ" open={values.some(v => v.value !== undefined)}>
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
  </Group>
  {form && !wrong && <SpanFinder key={form.id} id={id} form={form} onUse={onUse} rates={Object.fromEntries(values.filter(v => v.value !== undefined).map(v => [v.key, v.value]))}/>}</>;
}
