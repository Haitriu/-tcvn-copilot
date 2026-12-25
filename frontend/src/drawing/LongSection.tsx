// Mặt cắt dọc cầu do máy chủ tính từ mô hình, trải phẳng theo lý trình, vẽ đúng tỉ lệ hai chiều.
import { useEffect, useId, useState } from "react";
import { download, request, requestResponse } from "../api";
import { projectPath, type BridgeFile } from "./bridge";
import { metres } from "./ProfileChart";

type Pair = [number, number];
type LongSpan = { index: number; sta_from: number; sta_to: number; depth_m: number | null; soffit_m: number | null; soffit_sta: number | null; clear_m: number | null };
export type LongSectionData = {
  structure: string; offset_m: number; sta_from: number; sta_to: number; surface: Pair[]; ground_m: number | null; warnings: string[];
  spans: LongSpan[];
  bodies: { kind: string; label: string; cut: boolean; outline: Pair[]; area_m2: number | null }[];
};

function longPath(id: string, bridge: BridgeFile, offset: number, kind = "") {
  const query = new URLSearchParams({ structure: bridge.id, offset: String(offset) });
  if (bridge.ground !== undefined) query.set("ground_m", String(bridge.ground));
  return `${projectPath(id)}/bridge-section${kind}?${query}`;
}

export function useLongSection(id: string, bridge: BridgeFile | null, offset: number, source: unknown, enabled: boolean): { data?: LongSectionData; error?: string } {
  const [state, setState] = useState<{ data?: LongSectionData; error?: string; key?: string }>({});
  const key = bridge && Number.isFinite(offset) ? longPath(id, bridge, offset) : "";
  useEffect(() => {
    if (!enabled || !key) return;
    const abort = new AbortController();
    setState(old => old.key === key ? {} : old);
    const timer = setTimeout(() => {
      request<LongSectionData>(key, { cache: "no-store", signal: abort.signal })
        .then(data => setState({ data, key }))
        .catch(e => { if (!abort.signal.aborted) setState({ error: e instanceof Error ? e.message : String(e), key }); });
    }, 250);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [key, source, bridge, enabled]);
  return !key ? { error: "Khoảng cách tới tim phải là một số." } : state.key === key ? state : {};
}

export async function downloadLongSection(id: string, bridge: BridgeFile, offset: number) {
  const response = await requestResponse(longPath(id, bridge, offset, ".dxf"), { cache: "no-store" });
  download(await response.blob(), "cat-doc-cau.dxf");
}

const box = { left: 80, right: 860, top: 135, bottom: 372 };
const BURIED_M = 4; // xem gần một nhịp thì không vẽ hết cọc, để phần trên đủ lớn

/** `span`: số thứ tự nhịp cần xem gần, 0 là cả cầu. */
export function LongSectionDrawing({ data, span, station, fill }: { data: LongSectionData; span: number; station: number; fill: string }) {
  const clip = useId().replace(/:/g, "");
  const one = data.spans.find(s => s.index === span);
  const inside = ([s]: Pair) => !one || (s >= from && s <= to);
  const from = one ? one.sta_from - 3 : data.sta_from, to = one ? one.sta_to + 3 : data.sta_to;
  const shown = data.bodies.filter(b => b.outline.some(p => p[0] <= to) && b.outline.some(p => p[0] >= from));
  const zs = [...data.surface.filter(inside).map(p => p[1]), ...shown.flatMap(b => b.kind === "approach" || b.kind === "deck" ? b.outline.filter(inside) : b.outline).map(p => p[1])];
  if (data.ground_m !== null) zs.push(data.ground_m);
  if (!zs.length) return <text x="55" y="162">Không có gì để vẽ ở đoạn này.</text>;
  const deepest = Math.min(...zs), hi = Math.max(...zs);
  const lo = one && data.ground_m !== null ? Math.max(deepest, data.ground_m - BURIED_M) : deepest;
  const k = Math.min((box.right - box.left) / Math.max(to - from, 1), (box.bottom - box.top) / Math.max(hi - lo, 1));
  const left = (box.left + box.right - (to - from) * k) / 2, top = box.top + (box.bottom - box.top - (hi - lo) * k) / 2;
  const x = (s: number) => left + (s - from) * k, y = (z: number) => top + (hi - z) * k;
  const path = (ring: Pair[], close = true) => "M" + ring.map(([s, z]) => `${x(s).toFixed(2)} ${y(z).toFixed(2)}`).join("L") + (close ? "Z" : "");
  const spans = one ? [one] : data.spans, base = y(lo) + 26;
  return <g data-testid="long-section">
    <defs><clipPath id={clip}><rect x={x(from)} y={box.top - 30} width={(to - from) * k} height={y(lo) - box.top + 30}/></clipPath></defs>
    <g clipPath={`url(#${clip})`}>
      {/* Phần phía sau vẽ trước để phần bị cắt nằm trên. */}
      {[...shown].sort((a, b) => Number(a.cut) - Number(b.cut)).map((b, i) => <path key={i} d={path(b.outline)} data-kind={b.kind} data-cut={b.cut}
        className={!b.cut ? "hidden-edge" : b.kind === "deck" ? "span" : "support"} fill={!b.cut ? "none" : b.kind === "deck" ? undefined : fill} stroke="#172e46">
        <title>{b.label}{b.area_m2 === null ? " · nhìn thấy phía sau" : ` · ${metres(b.area_m2, 2)} m²`}</title></path>)}
      <path className="bold" d={path(data.surface, false)}/>
      {data.ground_m !== null && <path className="hidden-edge" d={`M${x(from)} ${y(data.ground_m)}H${x(to)}`}/>}
    </g>
    {spans.map(s => {
      const a = x(s.sta_from), b = x(s.sta_to), at = s.soffit_sta === null ? 0 : Math.min(b - 14, Math.max(a + 14, x(s.soffit_sta) + (s.soffit_sta < (s.sta_from + s.sta_to) / 2 ? 1 : -1) * Math.min(40, (b - a) / 4)));
      return <g key={s.index} className="dim">
        <path d={`M${a} ${base}H${b} M${a} ${base - 7}v14 M${b} ${base - 7}v14`}/>
        {b - a > 44 && <text x={(a + b) / 2} y={base + 18} textAnchor="middle">{metres(s.sta_to - s.sta_from, 2)} m</text>}
        {one && s.clear_m !== null && s.soffit_m !== null && <>
          <path d={`M${at} ${y(s.soffit_m)}V${y(data.ground_m!)} M${at - 7} ${y(s.soffit_m)}h14 M${at - 7} ${y(data.ground_m!)}h14`}/>
          <text x={at + 10} y={(y(s.soffit_m) + y(data.ground_m!)) / 2 + 5}>{metres(s.clear_m, 2)} m</text></>}
      </g>;
    })}
    {station >= from && station <= to && <path className="axis" d={`M${x(station)} ${box.top - 26}V${base - 10}`}/>}
    <text x="55" y="97">{one ? `Nhịp ${one.index} · Lý trình ${metres(one.sta_from, 2)} đến ${metres(one.sta_to, 2)} m` : `Cả cầu · ${data.spans.length} nhịp · Lý trình ${metres(data.sta_from, 2)} đến ${metres(data.sta_to, 2)} m`}</text>
    <text x="55" y="440" className="caption">Tỉ lệ ngang và đứng bằng nhau · {data.offset_m ? `Cách tim ${metres(Math.abs(data.offset_m), 2)} m bên ${data.offset_m > 0 ? "phải" : "trái"}` : "Cắt tại tim"}{lo > deepest && ` · Phần sâu hơn ${BURIED_M} m xem ở Cả cầu`}</text>
  </g>;
}
