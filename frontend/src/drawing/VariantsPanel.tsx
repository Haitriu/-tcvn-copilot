import { useEffect, useRef, useState } from "react";
import { postJson, request } from "../api";
import type { Position, RuleMode } from "./api";
import type { Obstacle } from "./ClearancePanel";
import { CostCompare, price, PriceFields, usePrices } from "./CostCompare";
import { ProfileCompare, type Pvi } from "./ProfileCompare";
import { askMap, RouteHouses, type Known } from "./RouteHouses";

interface Ref { rule_id: string; title: string; sta_from: number; sta_to: number }
interface Variant {
  rank: number; fail_count_before: number; fail_count_after: number;
  houses_before?: number | null; houses_after?: number | null;
  length_before_m: number; length_after_m: number; explanation: string;
  changes: { variable: string; target: string; parameter: string; before: number; after: number; unit: string }[];
  resolved: Ref[]; remaining: Ref[]; new: Ref[];
  model: { alignment: { vertical: Pvi[] } };
}
interface Earthwork { cut_m3: number; fill_m3: number; covered_m: number; length_m: number }
interface Found {
  revision: string; found: boolean; message: string; label: string; runs: number; fail_count: number;
  variants: Variant[]; notes: string[]; centerlines: { coordinates: Position[] }[];
  earthwork: Earthwork | null; variant_earthworks: (Earthwork | null)[];
  surface_m2: number | null; variant_surfaces: (number | null)[];
  search_lines: { coordinates: Position[] }[]; search_reach_m: number;
  bridge_revision: string | null; digest: string; variant_bridge_warnings: string[][];
}
interface Revision { id: string; filename: string; created_at: string; current: boolean }

const parameterLabel: Record<string, string> = {
  radius: "Bán kính cung", spiral: "Chuyển tiếp hai đầu", spiral_in: "Chuyển tiếp đầu vào",
  spiral_out: "Chuyển tiếp đầu ra", pvi_elev: "Cao độ đỉnh trắc dọc", vertical_curve: "Chiều dài cong đứng",
  ip_shift: "Dời đỉnh tuyến",
};
const number = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });
const message = (e: unknown) => e instanceof Error && !(e instanceof TypeError) ? e.message : "Không kết nối được máy chủ.";

/** Chỉ vẽ lên bản đồ khi bình đồ thực sự đổi, vì đổi trắc dọc thì hai tim tuyến trùng nhau. */
function planLine(data: Found, i: number) {
  const moved = data.variants[i]?.changes.some(c => c.parameter === "radius" || c.parameter === "ip_shift" || c.parameter.startsWith("spiral"));
  return moved ? data.centerlines[i].coordinates : null;
}

/** Con số trên địa hình 30 m không đáng tin tới từng mét khối, nên làm tròn tới trăm. */
const volume = (v: number) => `${number.format(Math.round(v / 100) * 100)} m³`;

function Volumes({ before, after }: { before: Earthwork | null; after: Earthwork | null }) {
  if (!before || !after) return <p className="muted">Không ước tính được đào đắp vì thiếu địa hình, trắc dọc hoặc mặt cắt.</p>;
  const partial = Math.min(before.covered_m / before.length_m, after.covered_m / after.length_m) < 0.999;
  return <div className="clearance-table" data-testid="variant-earthwork"><table>
    <caption>Đào đắp ước tính sơ bộ</caption>
    <thead><tr><th scope="col"></th><th scope="col">Trước</th><th scope="col">Sau</th></tr></thead>
    <tbody>
      <tr><th scope="row">Đào</th><td>{volume(before.cut_m3)}</td><td>{volume(after.cut_m3)}</td></tr>
      <tr><th scope="row">Đắp</th><td>{volume(before.fill_m3)}</td><td>{volume(after.fill_m3)}</td></tr>
    </tbody>
  </table>
  {partial && <p className="msg warning">Chỉ tính được {number.format(before.covered_m)} m (bản đang xem) và {number.format(after.covered_m)} m (phương án)
    trong {number.format(before.length_m)} m, nên hai cột không so được trực tiếp.</p>}
  <p className="muted">Địa hình là mô hình bề mặt 30 m. Chỉ để so các phương án, không dùng lập dự toán.</p></div>;
}

/** Khối lượng để tính tiền, làm tròn giống bảng đào đắp. */
function quantities(data: Found) {
  const row = (label: string, e: Earthwork | null, surface: number | null, houses?: number | null) => ({
    label, surface, houses: houses ?? null, cut: e && Math.round(e.cut_m3 / 100) * 100, fill: e && Math.round(e.fill_m3 / 100) * 100,
    partial: !!e && e.covered_m / e.length_m < 0.999,
  });
  return [row("Bản đang xem", data.earthwork, data.surface_m2, data.variants[0]?.houses_before),
    ...data.variants.map((v, i) => row(`Phương án ${v.rank}`, data.variant_earthworks[i], data.variant_surfaces[i], v.houses_after))];
}

function Rules({ label, items }: { label: string; items: Ref[] }) {
  return <p><strong>{label}:</strong> {items.length ? items.map(r => `${r.rule_id} (${r.title})`).join("; ") : "không có"}</p>;
}

export function VariantsPanel({ id, active, mode, profile, busy, onPreview, onHouses, onChanged }: {
  id: string; active: boolean; mode: RuleMode; profile: Pvi[]; busy: boolean;
  onPreview: (line: Position[] | null) => void;
  /** Nhà mà phương án đang chọn chạm vào, để vẽ lên bản đồ. */
  onHouses: (items: Obstacle[]) => void;
  /** Bản hiện hành đã đổi. `ready`: kết quả của bản đó đã có sẵn, không cần chạy lại. */
  onChanged: (ready: boolean) => Promise<void>;
}) {
  const base = "/drawing/projects/" + encodeURIComponent(id);
  const [keep, setKeep] = useState({ horizontal: true, vertical: true });
  const [shift, setShift] = useState({ on: false, limit: "100", avoid: true });
  const [cheap, setCheap] = useState({ on: false, limit: "5" });
  const [prices, savePrices] = usePrices();
  const [found, setFound] = useState<{ data: Found; request: { prices?: { cut?: number; fill?: number; surface: number } }; known?: Known }>();
  const [chosen, setChosen] = useState(1);
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const load = useRef(0);
  // Rời dự án giữa lúc chờ thì bỏ phản hồi, để không ghi kết quả dự án này lên dự án khác.
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  async function refresh() {
    const turn = ++load.current;
    const items = await request<Revision[]>(base + "/revisions").catch(() => []);
    if (turn === load.current) setRevisions(items);
  }
  useEffect(() => {
    // Bản vẽ hiện hành đổi thì phương án cũ không còn đúng.
    setFound(undefined); setChosen(1); onPreview(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base, profile]);
  useEffect(() => {
    if (active) void refresh();
    return () => { load.current++; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, base, profile]);

  async function run(text: string, action: () => Promise<void>) {
    setStatus(text); setError("");
    try { await action(); } catch (e) { setError(message(e)); } finally { setStatus(""); }
  }

  function search() {
    const limit = shift.on && keep.horizontal ? Number(shift.limit.trim().replace(",", ".") || NaN) : 0;
    if (!(limit >= 0 && limit <= 500) || (shift.on && keep.horizontal && !limit)) { setError("Khoảng dời đỉnh tuyến phải là số từ trên 0 đến 500 m."); return; }
    const [cut, fill, surface] = [price(prices.cut), price(prices.fill), price(prices.surface) ?? 0];
    if (cheap.on && !(cut! >= 0 && fill! >= 0 && surface >= 0 && cut! + fill! > 0)) {
      setError("Muốn ưu tiên rẻ hơn, hãy nhập đơn giá cả đào đất và đắp đất. Đơn giá mặt đường để trống cũng được."); return;
    }
    const height = Number(cheap.limit.trim().replace(",", ".") || NaN);
    if (cheap.on && keep.vertical && !(height > 0 && height <= 15)) { setError("Mức đổi cao độ phải là số từ trên 0 đến 15 m."); return; }
    return run(cheap.on ? "Đang tìm phương án, có thể mất đến một phút…" : "Đang tìm phương án…", async () => {
      setFound(undefined); onPreview(null);
      let known: Known | undefined, houses;
      if (limit && shift.avoid) {
        const area = await request<{ line: { coordinates: Position[] }; reach_m: number }>(`${base}/variants/area?shift=${limit}`);
        known = await askMap([area.line.coordinates], area.reach_m);
        houses = { reach_m: area.reach_m, buildings: known.list };
      }
      if (!alive.current) return;
      const body = { budget: limit ? 800 : 400, mode, houses,
        bounds: { ...keep, ip_shift_max_m: limit, ...(cheap.on && keep.vertical && { pvi_elev_delta_max_m: height }) },
        prices: cheap.on ? { cut, fill, surface } : undefined };
      const data = await postJson<Found>(base + "/variants", body);
      if (!alive.current) return;
      setFound({ data, request: body, known }); setChosen(1);
      onPreview(planLine(data, 0));
    });
  }

  function apply(rank: number) {
    if (!found) return;
    return run("Đang tạo phiên bản mới…", async () => {
      await postJson(base + "/variants/apply", { revision: found.data.revision, rank, request: found.request, bridge_revision: found.data.bridge_revision, digest: found.data.digest });
      if (!alive.current) return;
      onPreview(null);
      await onChanged(false);
    });
  }

  function restore(revision: string) {
    return run("Đang quay lại phiên bản cũ…", async () => {
      await request(`${base}/revisions/${revision}/restore`, { method: "POST" });
      if (!alive.current) return;
      onPreview(null);
      await onChanged(true);
    });
  }

  const variant = found?.data.variants.find(v => v.rank === chosen);
  const disabled = !!status || busy;
  const used = found?.request.prices;
  const stale = !!found && (cheap.on !== !!used || (!!used && (used.cut !== price(prices.cut) || used.fill !== price(prices.fill) || used.surface !== (price(prices.surface) ?? 0))));
  return <div className="variants-panel">
    <h3>Phương án giảm vi phạm</h3>
    <p>Hệ thống thử đổi bán kính, chuyển tiếp, cao độ đỉnh trắc dọc và cong đứng rồi chạy lại bộ luật.
      Điểm đầu, điểm cuối, số làn và tốc độ giữ nguyên. Hướng các đoạn thẳng cũng giữ nguyên, trừ khi bạn cho dời đỉnh tuyến.</p>
    <fieldset className="row" disabled={disabled}>
      <label><input type="checkbox" checked={keep.horizontal} onChange={e => setKeep({ ...keep, horizontal: e.target.checked })}/> Cho đổi bình đồ</label>
      <label><input type="checkbox" checked={keep.vertical} onChange={e => setKeep({ ...keep, vertical: e.target.checked })}/> Cho đổi trắc dọc</label>
      <label><input type="checkbox" checked={shift.on} disabled={!keep.horizontal} onChange={e => setShift({ ...shift, on: e.target.checked })}/> Cho dời đỉnh tuyến</label>
      {shift.on && keep.horizontal && <label>Dời tối đa (m) <input className="shift-limit" inputMode="decimal" value={shift.limit} onChange={e => setShift({ ...shift, limit: e.target.value })}/></label>}
      {shift.on && keep.horizontal && <label><input type="checkbox" checked={shift.avoid} onChange={e => setShift({ ...shift, avoid: e.target.checked })}/> Ưu tiên ít chạm nhà</label>}
      <label><input type="checkbox" checked={cheap.on} onChange={e => setCheap({ ...cheap, on: e.target.checked })}/> Ưu tiên rẻ hơn</label>
      {cheap.on && keep.vertical && <label>Đổi cao độ tối đa (m) <input className="shift-limit" inputMode="decimal" value={cheap.limit} onChange={e => setCheap({ ...cheap, limit: e.target.value })}/></label>}
      <button type="button" className="p" data-testid="variants-search" onClick={() => void search()}>Tìm phương án</button>
    </fieldset>
    {shift.on && keep.horizontal && <p className="msg warning">Dời đỉnh là đổi vị trí đường. {shift.avoid
      ? "Hệ thống lấy nhà từ OpenStreetMap để chọn phương án chạm ít nhà hơn khi số vi phạm như nhau. Khi bấm tìm, vị trí tuyến được gửi tới máy chủ bản đồ đó. Dữ liệu còn thiếu nhiều nhà, và chưa xét đất đai."
      : "Hệ thống chưa tránh nhà cửa và đất đai. Tìm xong, bạn có thể bấm “Đếm nhà trên tuyến” để xem sơ bộ."}</p>}
    {cheap.on && <>
      <PriceFields prices={prices} save={savePrices}/>
      <p className="msg warning">Khi số vi phạm như nhau, hệ thống chọn phương án rẻ hơn theo đơn giá đào, đắp và mặt đường bạn nhập. Đơn giá được gửi tới máy chủ để tính, không lưu lại ở đó.
        Hệ thống chưa biết mực nước lũ và nền đất yếu, nên hãy đặt mức đổi cao độ mà bạn chấp nhận được. Mức nhỏ quá có thể không sửa hết lỗi độ dốc.
        Nếu dự án có cầu, vị trí và cao độ cầu được giữ nguyên, hệ thống chỉ tìm chỗ rẻ hơn ở phần đường còn lại.</p>
    </>}
    {status && <p role="status">{status}</p>}
    {error && <p className="msg bad" role="alert">{error}</p>}
    {found && <div data-testid="variants-result">
      <p className={"msg " + (found.data.found ? "info" : "warning")}>{found.data.message}</p>
      {found.data.variants.length > 1 && <div className="row tools" role="group" aria-label="Chọn phương án">
        {found.data.variants.map((v, i) => <button key={v.rank} type="button" className={v.rank === chosen ? "p" : "s"}
          aria-pressed={v.rank === chosen}
          onClick={() => { setChosen(v.rank); onPreview(planLine(found.data, i)); }}>
          Phương án {v.rank}: {v.fail_count_before} → {v.fail_count_after} vi phạm{v.houses_after != null && `, chạm ${v.houses_after} nhà`}</button>)}
      </div>}
      {variant && <>
        <p data-testid="variant-count"><strong>{variant.fail_count_before} → {variant.fail_count_after} vi phạm</strong>
          {" "}· dài {number.format(variant.length_before_m)} m → {number.format(variant.length_after_m)} m</p>
        <div className="clearance-table"><table>
          <caption>Thay đổi so với bản đang xem</caption>
          <thead><tr><th scope="col">Yếu tố</th><th scope="col">Trước</th><th scope="col">Sau</th></tr></thead>
          <tbody>{variant.changes.map(c => <tr key={c.variable}>
            <th scope="row">{parameterLabel[c.parameter] ?? c.parameter}<small>{c.target}</small></th>
            <td>{c.before === 0 && c.parameter.startsWith("spiral") ? "không có" : `${number.format(c.before)} ${c.unit}`}</td>
            <td>{number.format(c.after)} {c.unit}</td>
          </tr>)}</tbody>
        </table></div>
        {variant.changes.some(c => c.parameter === "pvi_elev" || c.parameter === "vertical_curve") &&
          <ProfileCompare before={profile} after={variant.model.alignment.vertical}/>}
        {found!.data.variant_bridge_warnings[found!.data.variants.indexOf(variant)]?.map(w => <p key={w} className="msg warning">{w}</p>)}
        <Volumes before={found!.data.earthwork} after={found!.data.variant_earthworks[found!.data.variants.indexOf(variant)]}/>
        <RouteHouses url={base + "/variants/buildings"} revision={found!.data.revision} rank={variant.rank} variants={found!.data.variants}
          lines={found!.data.search_lines.map(l => l.coordinates)} reach={found!.data.search_reach_m} known={found!.known} disabled={disabled} onHouses={onHouses}/>
        {variant.houses_after != null && variant.houses_before != null && variant.houses_after > variant.houses_before &&
          <p className="msg warning">Phương án này ít vi phạm hơn nhưng chạm nhiều nhà hơn bản đang xem ({variant.houses_before} → {variant.houses_after}). Hãy so với các phương án khác.</p>}
        <CostCompare rows={quantities(found!.data)} chosen={found!.data.variants.indexOf(variant) + 1}
          prices={prices} save={savePrices} ranked={cheap.on}/>
        {stale && <p className="msg warning">Bạn đã đổi lựa chọn hoặc đơn giá sau khi tìm. Hãy bấm “Tìm phương án” lại để xếp hạng theo số mới.</p>}
        <Rules label="Hết vi phạm" items={variant.resolved}/>
        <Rules label="Còn lại" items={variant.remaining}/>
        <Rules label="Mới phát sinh" items={variant.new}/>
        <p className="msg warning">{found.data.label}</p>
        <button type="button" className="p" data-testid="variant-apply" disabled={disabled} onClick={() => void apply(variant.rank)}>
          Áp dụng phương án {variant.rank} và kiểm lại</button>
        <p className="muted">Áp dụng tạo phiên bản mới. Bản hiện tại vẫn được giữ và quay lại được.</p>
      </>}
      <details><summary>Phạm vi chưa xét ({found.data.notes.length})</summary><ul>{found.data.notes.map(n => <li key={n}>{n}</li>)}</ul></details>
    </div>}
    <h3>Các phiên bản</h3>
    <ol className="revision-list" data-testid="revision-list">{revisions.map(r => <li key={r.id}>
      <span>{r.filename} <small className="muted">{new Date(r.created_at).toLocaleString("vi-VN")}</small></span>
      {r.current ? <span className="badge info">đang dùng</span>
        : <button type="button" className="s" disabled={disabled} onClick={() => void restore(r.id)}>Quay lại bản này</button>}
    </li>)}</ol>
  </div>;
}
