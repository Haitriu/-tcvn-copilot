// Mặt cắt ngang do máy chủ tính từ mô hình, vẽ đúng tỉ lệ hai chiều.
import { useEffect, useState } from "react";
import { download, request, requestResponse } from "../api";
import { projectPath, type BridgeFile } from "./bridge";
import { metres } from "./ProfileChart";

type Pair = [number, number];
export type CrossSectionData = {
  sta: number; axis_elev: number; ground_m: number | null; warnings: string[];
  surface: { name: string; side: string; start: Pair; end: Pair; slope_pct: number }[];
  bodies: { kind: "deck" | "pier" | "abutment" | "approach" | "barrier" | "footing" | "pile"; label: string; outline: Pair[]; holes: Pair[][]; area_m2: number }[];
};
export type SectionState = { data?: CrossSectionData; error?: string };

function sectionPath(id: string, station: number, bridge: BridgeFile | null, kind = "") {
  const query = new URLSearchParams({ sta: String(station) });
  if (bridge) query.set("structure", bridge.id);
  if (bridge?.ground !== undefined) query.set("ground_m", String(bridge.ground));
  return `${projectPath(id)}/cross-section${kind}?${query}`;
}

/** `source` đổi khi bản vẽ được xử lý lại, để không giữ mặt cắt của bản cũ. */
export function useCrossSection(id: string, station: number, bridge: BridgeFile | null, source: unknown, enabled: boolean): SectionState {
  const [state, setState] = useState<SectionState & { key?: string }>({});
  const key = sectionPath(id, station, bridge);
  useEffect(() => {
    if (!enabled) return;
    const abort = new AbortController();
    setState(old => old.key === key ? {} : old);
    const timer = setTimeout(() => {
      request<CrossSectionData>(key, { cache: "no-store", signal: abort.signal })
        .then(data => setState({ data, key }))
        .catch(e => { if (!abort.signal.aborted) setState({ error: e instanceof Error ? e.message : String(e), key }); });
    }, 150);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [key, source, bridge, enabled]);
  return state.key === key ? state : {};
}

export async function downloadSection(id: string, station: number, bridge: BridgeFile | null) {
  const response = await requestResponse(sectionPath(id, station, bridge, ".dxf"), { cache: "no-store" });
  download(await response.blob(), `mat-cat-${station.toFixed(2)}.dxf`);
}

const box = { left: 90, right: 730, top: 172, bottom: 395 };

export function CrossSectionDrawing({ data, reverse, fill }: { data: CrossSectionData; reverse: boolean; fill: string }) {
  const points = [...data.surface.flatMap(s => [s.start, s.end]), ...data.bodies.flatMap(b => b.outline)]
    .map(([u, z]) => [reverse ? -u : u, z] as Pair);
  if (!points.length) return <text x="55" y="162">Mặt cắt điển hình không có phần đường nào.</text>;
  const us = points.map(p => p[0]), zs = points.map(p => p[1]);
  if (data.ground_m !== null) zs.push(data.ground_m);
  const [l, r, lo, hi] = [Math.min(...us), Math.max(...us), Math.min(...zs), Math.max(...zs)];
  const k = Math.min((box.right - box.left) / Math.max(r - l, 1), (box.bottom - box.top) / Math.max(hi - lo, 1));
  const middle = (box.left + box.right) / 2;
  const top = box.top + (box.bottom - box.top - (hi - lo) * k) / 2;
  const x = (u: number) => middle + ((reverse ? -u : u) - (l + r) / 2) * k, y = (z: number) => top + (hi - z) * k;
  const path = (rings: Pair[][]) => rings.map(ring => "M" + ring.map(([u, z]) => `${x(u)} ${y(z)}`).join("L") + "Z").join("");
  const width = (a: number, b: number, at: number, value: number, key?: string) => {
    const [from, to] = a < b ? [a, b] : [b, a];
    return <g className="dim" key={key}>
      <path d={`M${from} ${at}H${to} M${from} ${at - 7}v14 M${to} ${at - 7}v14`}/>
      <text x={(from + to) / 2} y={at - 7} textAnchor="middle">{metres(value, 3)} m</text>
    </g>;
  };
  const deck = data.bodies.find(b => b.kind === "deck");
  const level = (z: number, text: string, bold = false) => <g key={text}>
    <path className="guide" d={`M${x(reverse ? l * -1 : r)} ${y(z)}H768`}/>
    <text x="776" y={y(z) + 4} className={bold ? undefined : "caption"}>{text} {metres(z, 2)}</text>
  </g>;
  return <g data-testid="exact-section">
    {data.ground_m !== null && <path className="hidden-edge" d={`M50 ${y(data.ground_m)}H768`}/>}
    {[...data.bodies].reverse().map((b, i) => <path key={i} d={path([b.outline, ...b.holes])} fillRule="evenodd" data-kind={b.kind}
      className={b.kind === "deck" ? "span" : "support"} fill={b.kind === "deck" ? undefined : fill} stroke="#172e46">
      <title>{b.label} · {metres(b.area_m2, 2)} m²</title></path>)}
    {data.surface.map((s, i) => <g key={i}>
      <path className="bold" d={`M${x(s.start[0])} ${y(s.start[1])}L${x(s.end[0])} ${y(s.end[1])}`}/>
      <path className="witness" d={`M${x(s.end[0])} ${y(s.end[1]) - 4}V${top - 14}`}/>
    </g>)}
    <path className="axis" d={`M${x(0)} ${top - 24}V${Math.min(box.bottom + 14, y(lo) + 14)}`}/>
    {width(x(l * (reverse ? -1 : 1)), x(r * (reverse ? -1 : 1)), top - 24, r - l)}
    {data.bodies.filter(b => b.kind === "pier").map((b, i) => {
      const u = b.outline.map(p => p[0]);
      return width(x(Math.min(...u)), x(Math.max(...u)), y(Math.min(...b.outline.map(p => p[1]))) + 22, Math.max(...u) - Math.min(...u), "p" + i);
    })}
    {level(data.axis_elev, "Tim", true)}
    {data.ground_m !== null && level(data.ground_m, "Nền")}
    <text x="50" y="98">{data.bodies.length ? [...new Set(data.bodies.map(b => b.label))].join("  ·  ").slice(0, 105) : "Mặt đường theo mặt cắt điển hình"}</text>
    {deck && <text x="50" y="118" className="caption">{deck.outline.length > 4 ? "Diện tích tiết diện dầm" : `Dày bản ${metres(Math.abs(deck.outline[1][1] - deck.outline[2][1]), 3)} m · Diện tích đặc`} {metres(deck.area_m2, 2)} m²</text>}
    <text x="50" y="442" className="caption">Tỉ lệ ngang và đứng bằng nhau · Dốc ngang trái {slope(data, "left")} · phải {slope(data, "right")}</text>
  </g>;
}

function slope(data: CrossSectionData, side: string) {
  const values = [...new Set(data.surface.filter(s => s.side === side).map(s => metres(s.slope_pct, 2)))];
  return values.length ? values.join(" / ") + "%" : "không có";
}
