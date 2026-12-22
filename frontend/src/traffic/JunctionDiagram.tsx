import { armLabel, connectionId, type Form } from "./model";

// Khoảng tô chỉ để phân biệt trên hình, không phải ngưỡng tiêu chuẩn; riêng mốc 1 là lưu lượng bằng năng lực.
const BINS = [
  { below: 0.5, label: "dưới 0,5", color: "#84b9f3", width: 2.5 },
  { below: 0.75, label: "0,5 đến dưới 0,75", color: "#257de0", width: 4 },
  { below: 1, label: "0,75 đến dưới 1", color: "#0e3d7e", width: 5.5 },
  { below: Infinity, label: "từ 1 trở lên: quá tải ⚠", color: "#dc3c3d", width: 7.5 },
];
const binOf = (vc: number) => BINS.find((b) => vc < b.below)!;
const vcText = (vc: number) => vc.toLocaleString("vi-VN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

type Point = [number, number];
const at = (u: Point, along: number, side: number): Point => [u[0] * along - u[1] * side, u[1] * along + u[0] * side];
const path = (...p: Point[]) => p.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join(" ");
const R0 = 56, R1 = 122;

interface Props { form: Form; moves: Map<string, { vc: number; bridge: boolean }>; edges: Map<string, number>; title: string; active: string | null; onActive: (id: string | null) => void }

export function JunctionDiagram({ form, moves, edges, title, active, onActive }: Props) {
  // Hướng nhánh lấy từ tọa độ sơ đồ; hai nhánh trùng hướng thì chia đều vòng tròn cho khỏi đè nhau.
  let angles = form.arms.map((a) => Math.atan2(-(a.y ?? 0), a.x ?? 0));
  if (new Set(angles.map((a) => a.toFixed(2))).size < angles.length) angles = angles.map((_, i) => (2 * Math.PI * i) / angles.length - Math.PI / 2);
  const arms = form.arms.map((a, i) => ({ ...a, u: [Math.cos(angles[i]), Math.sin(angles[i])] as Point, angle: angles[i] }));
  const byKey = new Map(arms.map((a) => [a.key, a]));
  const list = form.movements.filter((m) => m.on).map((m) => {
    const from = byKey.get(m.from)!, to = byKey.get(m.to)!;
    const id = connectionId(form, m);
    // Góc quay trên hình: rẽ phải lớn nhất, nằm ngoài cùng như làn thật.
    const turn = (to.angle - from.angle + 4 * Math.PI) % (2 * Math.PI);
    return { id, from, to, turn, ...(moves.get(id) ?? { vc: 0, bridge: false }) };
  });
  const slot = (group: typeof list, item: (typeof list)[number]) => 6 + Math.min(8, 24 / group.length) * [...group].sort((a, b) => a.turn - b.turn).indexOf(item);
  const curves = list.map((m) => {
    const p = at(m.from.u, R0, -slot(list.filter((x) => x.from === m.from), m));
    const q = at(m.to.u, R0, slot(list.filter((x) => x.to === m.to), m));
    const [a, b] = [m.from.u, m.to.u], cross = a[0] * b[1] - a[1] * b[0];
    const t = Math.abs(cross) < 0.2 ? null : ((q[0] - p[0]) * b[1] - (q[1] - p[1]) * b[0]) / cross;
    const c: Point = t === null ? [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2] : [p[0] + a[0] * t, p[1] + a[1] * t];
    return { ...m, d: `M ${path(p)} Q ${path(c)} ${path(q)}`, mid: [(p[0] + 2 * c[0] + q[0]) / 4, (p[1] + 2 * c[1] + q[1]) / 4] as Point };
  }).sort((a, b) => +a.bridge - +b.bridge || +(a.id === active) - +(b.id === active));

  // Cắt bớt khoảng trống ở phía không có nhánh (nút giao ba nhánh).
  const top = arms.some((a) => a.u[1] < -0.5) ? -150 : -78, bottom = arms.some((a) => a.u[1] > 0.5) ? 150 : 60;

  return (
    <svg viewBox={`-172 ${top} 344 ${bottom - top}`} role="img" aria-label={`${title}: v/c từng hướng, số liệu đầy đủ ở bảng bên dưới`} onPointerLeave={() => onActive(null)}>
      {arms.map((a) => (["in", "out"] as const).map((side) => {
        const vc = edges.get(a[side].id);
        if (vc === undefined) return null;
        const bin = binOf(vc), s = side === "in" ? -14 : 14, [tail, head] = side === "in" ? [R1, R0 + 12] : [R0 + 4, R1 - 8];
        const step = side === "in" ? -8 : 8, half = bin.width / 2 + 3;
        return <g key={side + a.key} className="traffic-road">
          <path d={`M ${path(at(a.u, tail, s))} L ${path(at(a.u, head, s))}`} stroke={bin.color} strokeWidth={bin.width} />
          <polygon points={path(at(a.u, head, s - half), at(a.u, head, s + half), at(a.u, head + step, s))} fill={bin.color} />
        </g>;
      }))}
      {curves.map((m) => {
        const bin = binOf(m.vc), dim = active !== null && active !== m.id;
        return <g key={m.id} opacity={dim ? 0.18 : 1} data-move={m.id} data-vc={m.vc}>
          {m.bridge && <path d={m.d} stroke="var(--ink)" strokeWidth={bin.width + 7} />}
          <path d={m.d} stroke="#fff" strokeWidth={bin.width + 4} />
          <path d={m.d} stroke={bin.color} strokeWidth={bin.width} />
          <path d={m.d} stroke="transparent" strokeWidth={12} onPointerEnter={() => onActive(m.id)} />
        </g>;
      })}
      {curves.filter((m) => m.bridge).map((m) => <g key={m.id} transform={`translate(${path(m.mid)})`} pointerEvents="none">
        <rect x={-15} y={-9} width={30} height={18} rx={4} fill="#fff" stroke="var(--ink)" /><text y={4} textAnchor="middle" className="traffic-strong">Cầu</text></g>)}
      {arms.map((a) => {
        const [x, y] = a.u, flat = Math.abs(x) > 0.5;
        const worst = Math.max(...list.filter((m) => m.from.key === a.key).map((m) => m.vc));
        const name = armLabel(a.id), end = flat && x > 0;
        return <text key={a.key} x={flat ? Math.sign(x) * 168 : x * R1 + 30} y={flat ? y * R1 - 42 : y * R1 + (y < 0 ? -10 : 0)} textAnchor={end ? "end" : "start"}>
          <title>{name}</title>{name.length > 16 ? `${name.slice(0, 15)}…` : name}
          {Number.isFinite(worst) && <tspan x={flat ? Math.sign(x) * 168 : x * R1 + 30} dy={15} className="traffic-strong">v/c {vcText(worst)}{worst >= 1 ? " ⚠" : ""}</tspan>}
        </text>;
      })}
    </svg>
  );
}

export function VcLegend() {
  return <div className="traffic-legend" data-testid="traffic-legend">
    <span className="muted">Nét theo v/c:</span>
    {BINS.map((b) => <span key={b.label}><svg width="26" height="12" aria-hidden><line x1="1" x2="25" y1="6" y2="6" stroke={b.color} strokeWidth={b.width} /></svg>{b.label}</span>)}
    <span><svg width="26" height="12" aria-hidden><line x1="1" x2="25" y1="6" y2="6" stroke="var(--ink)" strokeWidth="10" /><line x1="1" x2="25" y1="6" y2="6" stroke="#fff" strokeWidth="7" /></svg>cầu vượt</span>
  </div>;
}
