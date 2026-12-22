import { useState } from "react";

export interface Pvi { sta: number; elev: number; curve_length?: number | null }

/** Cao độ trên trắc dọc: đoạn dốc đều và parabol đối xứng quanh đỉnh, như máy chủ tính. */
export function elevationAt(points: Pvi[], sta: number): number | null {
  if (points.length < 2 || sta < points[0].sta || sta > points[points.length - 1].sta) return null;
  const grade = (i: number) => (points[i + 1].elev - points[i].elev) / (points[i + 1].sta - points[i].sta);
  for (let i = 1; i < points.length - 1; i++) {
    const p = points[i], length = p.curve_length ?? 0, x = sta - (p.sta - length / 2);
    if (length > 0 && x >= 0 && x <= length) {
      const g1 = grade(i - 1), g2 = grade(i);
      return p.elev - g1 * length / 2 + g1 * x + (g2 - g1) * x * x / (2 * length);
    }
  }
  let i = 0;
  while (i < points.length - 2 && sta > points[i + 1].sta) i++;
  return points[i].elev + grade(i) * (sta - points[i].sta);
}

const W = 520, H = 210, left = 46, right = 12, top = 14, bottom = 30;
const series = [["before", "Bản đang xem"], ["after", "Phương án"]] as const;
const one = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 1 });
const two = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function ticks(lo: number, hi: number, count: number): number[] {
  const raw = (hi - lo) / count, power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map(k => k * power).find(s => s >= raw) ?? raw;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(v);
  return out;
}

export function ProfileCompare({ before, after }: { before: Pvi[]; after: Pvi[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const start = Math.min(before[0].sta, after[0].sta);
  const end = Math.max(before[before.length - 1].sta, after[after.length - 1].sta);
  const stations = Array.from({ length: 201 }, (_, i) => start + (end - start) * i / 200);
  const lines = { before: stations.map(s => elevationAt(before, s)), after: stations.map(s => elevationAt(after, s)) };
  const all = [...lines.before, ...lines.after].filter((v): v is number => v !== null);
  const pad = Math.max(1, (Math.max(...all) - Math.min(...all)) * .08);
  const lo = Math.min(...all) - pad, hi = Math.max(...all) + pad;
  const x = (s: number) => left + (s - start) / (end - start) * (W - left - right);
  const y = (z: number) => top + (hi - z) / (hi - lo) * (H - top - bottom);
  const path = (values: (number | null)[]) => values.map((v, i) => v === null ? "" :
    `${i && values[i - 1] !== null ? "L" : "M"}${x(stations[i]).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const at = hover === null ? null : { sta: stations[hover], before: lines.before[hover], after: lines.after[hover] };
  return <figure className="profile-compare">
    <figcaption><strong>Trắc dọc (m)</strong>
      {series.map(([key, label]) => <span key={key}><i className={key}/>{label}</span>)}
    </figcaption>
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="So sánh trắc dọc bản đang xem và phương án"
      onPointerLeave={() => setHover(null)}
      onPointerMove={e => {
        const box = e.currentTarget.getBoundingClientRect();
        const ratio = ((e.clientX - box.left) / box.width * W - left) / (W - left - right);
        setHover(Math.round(Math.min(1, Math.max(0, ratio)) * 200));
      }}>
      {ticks(lo, hi, 4).map(v => <g key={v}><line className="grid" x1={left} x2={W - right} y1={y(v)} y2={y(v)}/>
        <text x={left - 6} y={y(v) + 4} textAnchor="end">{one.format(v)}</text></g>)}
      {ticks(start, end, 5).map(v => <text key={v} x={x(v)} y={H - 10} textAnchor={x(v) > W - 34 ? "end" : "middle"}>Km{Math.floor(v / 1000)}+{String(Math.round(v % 1000)).padStart(3, "0")}</text>)}
      {series.map(([key]) => <path key={key} className={key} d={path(lines[key])}/>)}
      {at && <><line className="cross" x1={x(at.sta)} x2={x(at.sta)} y1={top} y2={H - bottom}/>
        {series.map(([key]) => at[key] !== null && <circle key={key} className={key} cx={x(at.sta)} cy={y(at[key] as number)} r={4}/>)}</>}
    </svg>
    <p className="muted" aria-live="off">{at ? <>Lý trình {one.format(at.sta)} m: {at.before === null ? "—" : two.format(at.before)} m → {at.after === null ? "—" : two.format(at.after)} m</>
      : "Di chuột trên hình để xem cao độ. Trục đứng được phóng đại."}</p>
  </figure>;
}
