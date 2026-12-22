import { useMemo, useState, type ReactNode } from "react";
import { humanize, sideLabel } from "./errors";
import { JunctionDiagram, VcLegend } from "./JunctionDiagram";
import { armLabel, connectionId, moveLabel, type Form } from "./model";
import type { Estimate, Scenario } from "./types";

const fmt = (v: number | null | undefined, digits: number) => (v == null ? "–" : v.toLocaleString("vi-VN", { minimumFractionDigits: digits, maximumFractionDigits: digits }));
type Trend = "worse" | "better" | "same";
/** Mọi chỉ số ở trang này đều càng nhỏ càng tốt; so theo số đã làm tròn như hiển thị. */
function trendOf(before: number, after: number, digits: number): Trend {
  const [a, b] = [before.toFixed(digits), after.toFixed(digits)].map(Number);
  return a === b ? "same" : b > a ? "worse" : "better";
}
const MARK: Record<Trend, string> = { worse: "▲ xấu hơn", better: "▼ giảm", same: "= không đổi" };
const METHOD: Record<string, string> = { webster_toi_uu: "tối ưu Webster", webster_bi_chan: "Webster, bị chặn bởi giới hạn chu kỳ", co_dinh: "cố định theo người dùng", y_vuot_1: "tạm lấy chu kỳ tối đa vì Y ≥ 1" };

function worstVc(s: Scenario, form: Form): { vc: number; where: string } {
  const all = [...s.junctions.flatMap((j) => j.movements.map((m) => ({ vc: m.vc, where: m.connection }))),
    ...s.links.map((l) => ({ vc: l.vc, where: l.kind === "bridge" ? `Cầu vượt ${l.id}` : l.id }))];
  const top = all.reduce((a, b) => (b.vc > a.vc ? b : a), { vc: 0, where: "" });
  return { vc: top.vc, where: humanize(top.where, form) };
}

function Pair({ a, b, digits, note }: { a: number | null; b: number | null; digits: number; note?: string }) {
  const t = a !== null && b !== null ? trendOf(a, b, digits) : "same";
  return <><td className="traffic-num">{fmt(a, digits)}</td><td className={`traffic-num ${t === "worse" ? "traffic-worse" : ""}`}>{fmt(b, digits)}{t === "worse" && <span title="Xấu hơn hiện trạng"> ▲</span>}{note && <small>{note}</small>}</td></>;
}

export function Results({ data, form, origin, stale }: { data: Estimate; form: Form; origin: string | null; stale: boolean }) {
  const [active, setActive] = useState<string | null>(null);
  const { existing, project } = data.scenarios;
  const before = worstVc(existing, form), after = worstVc(project, form);
  const cards = [
    { id: "delay", label: "Độ trễ trung bình", unit: "giây/xe", digits: 1, a: existing.totals.average_delay_s, b: project.totals.average_delay_s, foot: "trễ tại nút và trên đoạn, chưa gồm quãng đường dài thêm khi đi cầu" },
    { id: "time", label: "Tổng thời gian đi lại", unit: "xe·giờ", digits: 1, a: existing.totals.total_travel_time_veh_h, b: project.totals.total_travel_time_veh_h, foot: `cho ${fmt(existing.totals.trips_veh, 0)} xe trong cả thời đoạn` },
    { id: "vc", label: "v/c lớn nhất", unit: "", digits: 2, a: before.vc, b: after.vc, foot: `trước: ${before.where}; sau: ${after.where}` },
  ].map((c) => ({ ...c, trend: trendOf(c.a, c.b, c.digits) }));

  const rows = useMemo(() => {
    const [mb, ma] = [existing, project].map((s) => new Map(s.junctions.flatMap((j) => j.movements.map((m) => [m.connection, m] as const))));
    const bridges = new Map(project.links.filter((l) => l.kind === "bridge").map((l) => [l.id, l]));
    return form.movements.filter((m) => m.on).map((m) => {
      const id = connectionId(form, m), a = mb.get(id)!, bridge = bridges.get(id), s = ma.get(id);
      const b = bridge ? { flow: bridge.flow_veh_h, vc: bridge.vc, delay: bridge.travel_time_s - bridge.free_flow_time_s } : { flow: s!.flow_veh_h, vc: s!.vc, delay: s!.delay_s };
      return { id, name: moveLabel(form, m), bridge: !!bridge, a: { flow: a.flow_veh_h, vc: a.vc, delay: a.delay_s }, b };
    });
  }, [existing, project, form]);
  const worseCards = cards.filter((c) => c.trend === "worse");
  const worseRows = rows.filter((r) => trendOf(r.a.delay, r.b.delay, 1) === "worse" || trendOf(r.a.vc, r.b.vc, 2) === "worse");
  const overloaded = rows.filter((r) => r.b.vc >= 1);
  const hovered = rows.find((r) => r.id === active);
  const edgesOf = (s: Scenario) => new Map(s.links.filter((l) => l.kind === "edge").map((l) => [l.id, l] as const));
  const [eb, ea] = [edgesOf(existing), edgesOf(project)];
  const vcOf = (m: typeof eb) => new Map([...m].map(([id, l]) => [id, l.vc]));
  const list = (items: string[]) => <ul>{items.map((w) => <li key={w}>{humanize(w, form)}</li>)}</ul>;
  const signalRow = (label: string, get: (s: Scenario) => ReactNode) => <tr><th scope="row">{label}</th>{[existing, project].map((s, i) => <td key={i}>{s.junctions.length ? get(s) : "nút không còn đèn"}</td>)}</tr>;

  return <div data-testid="traffic-results" className={stale ? "traffic-stale" : ""}>
    {stale && <div className="msg bad traffic-stale-note" data-testid="traffic-stale">Số liệu ở bảng đã đổi. Kết quả dưới đây là của lần chạy trước, hãy bấm “Chạy ước tính”.</div>}
    <section className="card" aria-label="So sánh trước và sau">
      <div className="traffic-title"><h2>{data.network_revision}: trước → sau</h2>{origin && <span className="badge warning">{origin}</span>}</div>
      <div className="traffic-cards">{cards.map((c) => <div key={c.id} className={`traffic-card ${c.trend}`} data-testid={`traffic-card-${c.id}`} title={c.foot}>
        <span className="muted">{c.label}{c.unit && ` (${c.unit})`}</span>
        <strong><span data-testid="before">{fmt(c.a, c.digits)}</span> → <span data-testid="after">{fmt(c.b, c.digits)}</span></strong>
        <span className="traffic-trend">{MARK[c.trend]}{c.trend !== "same" && c.a > 0 && ` ${fmt(Math.abs((c.b - c.a) / c.a) * 100, 0)}%`}</span>
        <small className="muted">{c.foot}</small></div>)}</div>
      {worseCards.length > 0 && <div className="msg bad" data-testid="traffic-worse"><strong>Phương án xấu hơn hiện trạng</strong> ở: {worseCards.map((c) => c.label).join(", ")}.</div>}
      {worseRows.length > 0 && <div className="msg warning" data-testid="traffic-worse-moves">Hướng xấu hơn hiện trạng về v/c hoặc độ trễ: {worseRows.map((r) => r.name).join("; ")}.</div>}
      {overloaded.length > 0 && <div className="msg bad" data-testid="traffic-overload">⚠ Sau khi có công trình vẫn còn hướng quá tải (v/c ≥ 1): {overloaded.map((r) => `${r.name} (${fmt(r.b.vc, 2)})`).join("; ")}.</div>}
      <p className="traffic-disclaimer" data-testid="traffic-label">{data.label}</p>
    </section>

    <section className="card" aria-label="Sơ đồ nút giao">
      <h2>v/c từng hướng</h2>
      <div className="traffic-maps">{([["Trước", existing, vcOf(eb)], ["Sau", project, vcOf(ea)]] as const).map(([title, , edges], i) => <figure key={title}>
        <figcaption>{title}</figcaption>
        <JunctionDiagram title={title} form={form} edges={edges} active={active} onActive={setActive} moves={new Map(rows.map((r) => [r.id, { vc: (i ? r.b : r.a).vc, bridge: !!i && r.bridge }]))} />
      </figure>)}</div>
      <p className="traffic-readout" aria-live="polite">{hovered ? <><strong>{hovered.name}</strong>: v/c {fmt(hovered.a.vc, 2)} → {fmt(hovered.b.vc, 2)}, trễ {fmt(hovered.a.delay, 1)} → {fmt(hovered.b.delay, 1)} giây/xe</>
        : <span className="muted">Đưa chuột vào một hướng để xem số. Số cạnh tên nhánh là v/c lớn nhất của các hướng đi từ nhánh đó.</span>}</p>
      <VcLegend />
      <p className="muted">Các khoảng tô chỉ để dễ nhìn, không phải ngưỡng tiêu chuẩn. Hình vẽ theo sơ đồ, không theo tỷ lệ.</p>
    </section>

    <section className="card" aria-label="Kết quả từng hướng">
      <h2>Từng hướng qua nút</h2>
      <table className="traffic-result"><thead><tr><th rowSpan={2}>Hướng</th><th rowSpan={2} className="traffic-num">Lưu lượng tính toán (xe/giờ)</th><th colSpan={2}>v/c</th><th colSpan={2}>Trễ (giây/xe)</th></tr>
        <tr><th className="traffic-num">Trước</th><th className="traffic-num">Sau</th><th className="traffic-num">Trước</th><th className="traffic-num">Sau</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.id} data-testid="traffic-move" className={active === r.id ? "traffic-active" : ""} onPointerEnter={() => setActive(r.id)} onPointerLeave={() => setActive(null)}>
          <td>{r.name}{r.bridge && <span className="badge info">lên cầu</span>}</td>
          <td className="traffic-num">{fmt(r.a.flow, 0)}{Math.round(r.a.flow) !== Math.round(r.b.flow) && ` → ${fmt(r.b.flow, 0)}`}</td>
          <Pair a={r.a.vc} b={r.b.vc} digits={2} /><Pair a={r.a.delay} b={r.b.delay} digits={1} /></tr>)}</tbody></table>
      <p className="muted">▲ là xấu hơn hiện trạng. Trễ tại nút theo HCM 2000 với thời đoạn T = {data.demand.analysis_period_h.toLocaleString("vi-VN")} giờ. Trễ trên cầu là phần tăng so với chạy tự do theo BPR.</p>

      <h3>Đoạn đường</h3>
      <table className="traffic-result"><thead><tr><th>Đoạn</th><th className="traffic-num">Năng lực (xe/giờ)</th><th className="traffic-num">v/c trước</th><th className="traffic-num">v/c sau</th><th className="traffic-num">Giây trước</th><th className="traffic-num">Giây sau</th></tr></thead>
        <tbody>{form.arms.flatMap((a) => (["in", "out"] as const).map((side) => {
          const [x, y] = [eb.get(a[side].id), ea.get(a[side].id)];
          return x && y && <tr key={a[side].id}><td>{armLabel(a.id)}, {sideLabel(side)}</td><td className="traffic-num">{fmt(x.capacity_veh_h, 0)}</td>
            <Pair a={x.vc} b={y.vc} digits={2} /><Pair a={x.travel_time_s} b={y.travel_time_s} digits={1} /></tr>;
        }))}
        {project.links.filter((l) => l.kind === "bridge").map((l) => <tr key={l.id}><td>Cầu vượt {humanize(l.id, form)}</td><td className="traffic-num">{fmt(l.capacity_veh_h, 0)}</td>
          <Pair a={null} b={l.vc} digits={2} /><Pair a={null} b={l.travel_time_s} digits={1} /></tr>)}</tbody></table>
    </section>

    <section className="card" aria-label="Chu kỳ và pha">
      <h2>Chu kỳ và pha đèn</h2>
      <table className="traffic-signal"><thead><tr><th /><th>Trước</th><th>Sau</th></tr></thead><tbody>
        {signalRow("Chu kỳ", (s) => <><strong data-testid="traffic-cycle">{fmt(s.junctions[0].cycle_s, 1)} giây</strong> <span className="muted">{METHOD[s.junctions[0].cycle_method] ?? s.junctions[0].cycle_method}</span></>)}
        {signalRow("Trễ trung bình tại nút", (s) => `${fmt(s.junctions[0].average_delay_s, 1)} giây/xe`)}
        {signalRow("Tổng thời gian tổn thất", (s) => `${fmt(s.junctions[0].lost_time_s, 1)} giây`)}
        {signalRow("Tổng tỷ số lưu lượng Y", (s) => fmt(s.junctions[0].sum_critical_y, 3))}
        {signalRow("Xanh hữu hiệu từng pha", (s) => <ul>{s.junctions[0].phases.map((p) => <li key={p.id}><strong>{p.id}: {fmt(p.green_s, 1)} giây</strong> <span className="muted">{p.connections.map((c) => humanize(c, form)).join("; ")}</span></li>)}</ul>)}
      </tbody></table>
      {project.modifications.length > 0 && <><h3>Thay đổi do công trình</h3>{list(project.modifications)}</>}
    </section>

    <section className="card" aria-label="Cảnh báo và cách tính">
      <h2>Cảnh báo ({data.warnings.length})</h2>
      <div data-testid="traffic-warnings">{data.warnings.length === 0 ? <p className="muted">Mô hình không đưa ra cảnh báo nào. Điều này không có nghĩa là phương án đã được kiểm chứng.</p> :
        ([["Trước", existing], ["Sau", project]] as const).map(([t, s]) => s.warnings.length > 0 && <div key={t}><h3>{t}</h3>{list(s.warnings)}</div>)}</div>
      <h3>Cách tính và giới hạn</h3>
      <ul data-testid="traffic-notes">{[...data.method_notes, ...data.demand.notes, existing.assignment.note].map((n) => <li key={n}>{n}</li>)}</ul>
      {existing.assignment.method === "user_equilibrium" && <p className="muted">Phân bổ: trước {existing.assignment.iterations} vòng, sau {project.assignment.iterations} vòng;
        {existing.assignment.converged && project.assignment.converged ? " cả hai đã hội tụ." : " chưa hội tụ, xem cảnh báo."}</p>}
    </section>
  </div>;
}
