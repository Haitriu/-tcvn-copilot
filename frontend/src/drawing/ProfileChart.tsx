import { useEffect, useRef, useState } from "react";

export type Vertex = { sta: number; elev: number; curve_length?: number | null };
export type Structure = {
  spans: { from: number; to: number; depth: number }[];
  piers: { sta: number; along: number }[];
  approaches: { from: number; to: number }[];
};

/** Cao độ và độ dốc (%) tại lý trình, đường cong đứng parabol như phần tính trên máy chủ. */
export function profileAt(points: Vertex[], sta: number): { elev: number; grade: number } {
  const last = points.length - 2;
  let i = 0;
  while (i < last && sta > points[i + 1].sta) i++;
  const slope = (k: number) => (points[k + 1].elev - points[k].elev) / (points[k + 1].sta - points[k].sta);
  for (const k of [i, i + 1]) {
    const length = points[k]?.curve_length;
    if (!length || k < 1 || k > last || Math.abs(sta - points[k].sta) > length / 2) continue;
    const x = sta - points[k].sta + length / 2, change = (slope(k) - slope(k - 1)) / length;
    return { elev: points[k].elev + slope(k - 1) * (sta - points[k].sta) + change * x * x / 2, grade: (slope(k - 1) + change * x) * 100 };
  }
  return { elev: points[i].elev + slope(i) * (sta - points[i].sta), grade: slope(i) * 100 };
}

export const metres = (value: number, digits = 1) => value.toLocaleString("vi-VN", { maximumFractionDigits: digits });
const percent = (value: number) => (value > 0.005 ? "+" : "") + value.toLocaleString("vi-VN", { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + "%";

/** Trắc dọc nhỏ: đường đỏ, độ dốc từng đoạn, và hình cầu nếu đã khai báo. */
export function ProfileChart({ points, ground, structure }: { points: Vertex[]; ground?: number; structure?: Structure }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(340);
  const [hover, setHover] = useState<number>();
  useEffect(() => {
    if (!box.current) return;
    const watch = new ResizeObserver(([entry]) => { if (entry.contentRect.width > 0) setWidth(entry.contentRect.width); });
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);

  const height = structure ? 190 : 150, left = 40, right = 12, top = 22, bottom = 24;
  const start = points[0].sta, end = points[points.length - 1].sta;
  const samples = [...new Set([...Array.from({ length: 121 }, (_, i) => start + (end - start) * i / 120), ...points.map(p => p.sta)])].sort((a, b) => a - b);
  const line = samples.map(sta => ({ sta, elev: profileAt(points, sta).elev }));
  const under = structure?.spans.flatMap(s => [s.from, s.to].map(sta => profileAt(points, sta).elev - s.depth)) ?? [];
  const values = [...line.map(p => p.elev), ...(structure ? [] : points.map(p => p.elev)), ...under, ...(ground === undefined ? [] : [ground])];
  const pad = Math.max(0.5, (Math.max(...values) - Math.min(...values)) * 0.12);
  const low = Math.min(...values) - pad, high = Math.max(...values) + pad;
  const x = (sta: number) => left + (sta - start) / (end - start) * (width - left - right);
  const y = (elev: number) => top + (high - elev) / (high - low) * (height - top - bottom);
  const path = (list: { sta: number; elev: number }[]) => list.map((p, i) => (i ? "L" : "M") + x(p.sta).toFixed(1) + " " + y(p.elev).toFixed(1)).join("");
  const between = (from: number, to: number) => [from, ...samples.filter(s => s > from && s < to), to].map(sta => ({ sta, elev: profileAt(points, sta).elev }));
  const scale = (height - top - bottom) / (high - low) / ((width - left - right) / (end - start));
  const span = high - low, unit = [0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].find(u => span / u <= 5) ?? 2000;
  const ticks = Array.from({ length: 7 }, (_, i) => (Math.ceil(low / unit) + i) * unit).filter(v => v <= high);
  const base = y(ground ?? low);
  const now = hover === undefined ? undefined : { sta: hover, ...profileAt(points, hover) };
  const summary = `Trắc dọc dài ${metres(end - start)} m, dốc ` + points.slice(1).map((p, i) => percent((p.elev - points[i].elev) / (p.sta - points[i].sta) * 100)).join(", ");

  return <div className="profile-chart" ref={box}>
    <div className="profile-readout">{now
      ? <>Lý trình <b>{metres(now.sta, 0)} m</b> · cao độ <b>{metres(now.elev, 2)} m</b> · dốc <b>{percent(now.grade)}</b></>
      : <>Trắc dọc · đứng phóng đại {Math.max(1, Math.round(scale))} lần</>}</div>
    <svg width={width} height={height} role="img" aria-label={summary}
      onPointerLeave={() => setHover(undefined)}
      onPointerMove={e => {
        const at = start + (e.clientX - e.currentTarget.getBoundingClientRect().left - left) / (width - left - right) * (end - start);
        setHover(Math.min(end, Math.max(start, at)));
      }}>
      {ticks.map(v => <g key={v}><line x1={left} x2={width - right} y1={y(v)} y2={y(v)} className="grid" />
        <text x={left - 6} y={y(v) + 4} textAnchor="end">{metres(v)}</text></g>)}
      <text x={left} y={height - 6}>{metres(start, 0)}</text>
      <text x={width - right} y={height - 6} textAnchor="end">{metres(end, 0)} m</text>
      {structure?.approaches.map((a, i) => <path key={i} className="approach"
        d={path(between(a.from, a.to)) + `L${x(a.to)} ${base}L${x(a.from)} ${base}Z`} />)}
      {ground !== undefined && structure?.piers.map((p, i) => {
        const w = Math.max(3, x(p.sta + p.along / 2) - x(p.sta - p.along / 2)), roof = y(profileAt(points, p.sta).elev);
        return <rect key={i} className="pier" x={x(p.sta) - w / 2} y={roof} width={w} height={Math.max(0, base - roof)} />;
      })}
      {structure?.spans.map((s, i) => {
        const deck = between(s.from, s.to);
        return <path key={i} className="deck" d={path(deck) + deck.reverse().map(p => `L${x(p.sta)} ${y(p.elev - s.depth)}`).join("") + "Z"} />;
      })}
      {ground !== undefined && <g><line x1={left} x2={width - right} y1={base} y2={base} className="ground" />
        <text x={width - right} y={base + 13} textAnchor="end">Nền {metres(ground, 2)}</text></g>}
      <path d={path(line)} className="grade" />
      {points.slice(1).map((p, i) => {
        // Nhãn nằm phía ngoài dốc để không đè lên đường.
        const a = points[i], wide = x(p.sta) - x(a.sta), rise = y(a.elev) - y(p.elev), side = Math.abs(rise) < 14 ? 0 : Math.sign(rise);
        return wide < 38 ? null : <text key={i} className="slope" x={(x(a.sta) + x(p.sta)) / 2 - side * 9} y={(y(a.elev) + y(p.elev)) / 2 - (side ? 2 : 9)}
          textAnchor={side > 0 ? "end" : side < 0 ? "start" : "middle"}>{percent((p.elev - a.elev) / (p.sta - a.sta) * 100)}</text>;
      })}
      {!structure && points.map((p, i) => <circle key={i} cx={x(p.sta)} cy={y(p.elev)} r={4} className="vertex" />)}
      {now && <><line x1={x(now.sta)} x2={x(now.sta)} y1={top} y2={height - bottom} className="cursor" />
        <circle cx={x(now.sta)} cy={y(now.elev)} r={4} className="vertex" /></>}
    </svg>
  </div>;
}
