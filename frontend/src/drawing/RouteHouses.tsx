// Đếm nhà trên tuyến: trình duyệt hỏi OpenStreetMap (Overpass) khi người dùng bấm, máy chủ của hệ thống đo hình học.
import { useEffect, useRef, useState } from "react";
import { postJson } from "../api";
import type { Position } from "./api";
import type { Obstacle } from "./ClearancePanel";

export interface Building { id: string; name: string; ring: [number, number][] }
export interface Known { list: Building[]; skipped: number }
interface Hit { id: string; name: string; station: number; distance_m: number }
interface Route { touched: Hit[]; near: Hit[]; width_missing_m: number }
interface Result { current: Route; variants: Route[]; note: string }
type Point = { lat: number; lon: number };
type Element = { type: string; id: number; tags?: Record<string, string>; geometry?: Point[];
  members?: { type: string; ref: number; role: string; geometry?: Point[] }[] };

const LIMIT = 5000; // cùng giới hạn với máy chủ
const km = (m: number) => `Km${Math.floor(m / 1000)}+${String(Math.floor(m % 1000)).padStart(3, "0")}`;
const ringOf = (points: Point[]) => points.map((p): [number, number] => [p.lon, p.lat]);
const closed = (points: Point[]) => points.length > 3 && points.every(Boolean) && points[0].lat === points[points.length - 1].lat && points[0].lon === points[points.length - 1].lon;

function outlines(elements: Element[]) {
  const list: Building[] = [], used = new Set<number>();
  let skipped = 0;
  for (const e of elements) if (e.type === "relation") for (const m of e.members ?? []) {
    if (m.type !== "way" || m.role === "inner" || !m.geometry) continue;
    used.add(m.ref);
    if (closed(m.geometry)) list.push({ id: `r${e.id}/${m.ref}`, name: (e.tags?.name ?? "").slice(0, 200), ring: ringOf(m.geometry) });
    else skipped++;
  }
  for (const e of elements) if (e.type === "way" && e.geometry && !used.has(e.id)) {
    if (closed(e.geometry)) list.push({ id: `w${e.id}`, name: (e.tags?.name ?? "").slice(0, 200), ring: ringOf(e.geometry) });
    else skipped++;
  }
  return { list, skipped };
}

export async function askMap(lines: Position[][], reach: number): Promise<Known> {
  const around = [...new Set(lines.map(l => l.map(([lon, lat]) => `${lat.toFixed(6)},${lon.toFixed(6)}`).join(",")))];
  const parts = around.flatMap(a => ["way", "relation"].map(t => `${t}["building"](around:${Math.ceil(reach)},${a});`)).join("");
  const query = `[out:json][timeout:25];(${parts});out geom ${LIMIT + 1};`;
  const reply = await fetch("https://overpass-api.de/api/interpreter", {
    method: "POST", body: new URLSearchParams({ data: query }), signal: AbortSignal.timeout(40000),
  }).catch(() => undefined);
  const data = reply?.ok ? await reply.json().catch(() => undefined) as { elements?: Element[]; remark?: string } | undefined : undefined;
  // Hết giờ giữa chừng thì dịch vụ vẫn trả 200 kèm `remark` và danh sách thiếu: không được đếm.
  if (!data?.elements || data.remark) throw new Error("Chưa lấy được nhà từ OpenStreetMap lúc này. Hãy thử lại sau ít phút.");
  if (data.elements.length > LIMIT) throw new Error(`Quanh tuyến có hơn ${LIMIT} nhà, nhiều hơn mức đếm được một lần. Hãy giảm khoảng dời hoặc chia tuyến ngắn hơn.`);
  return outlines(data.elements);
}

export function RouteHouses({ url, revision, lines, reach, variants, rank, disabled, known, onHouses }: {
  url: string; revision: string; lines: Position[][]; reach: number; variants: { rank: number; model: unknown }[];
  rank: number; disabled: boolean; known?: Known; onHouses: (items: Obstacle[]) => void;
}) {
  const [found, setFound] = useState<Known & { result: Result }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; onHouses([]); }; }, [onHouses]);
  // Đã lấy nhà lúc tìm phương án thì đếm luôn, không hỏi bản đồ lần nữa.
  useEffect(() => { if (known) void count(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [known]);
  const index = variants.findIndex(v => v.rank === rank);
  const chosen = found?.result.variants[index];
  useEffect(() => {
    const touched = new Set(chosen?.touched.map(h => h.id));
    onHouses((found?.list ?? []).filter(b => touched.has(b.id)).map(b => ({ id: b.id, footprint: b.ring, z_min: null, z_max: null })));
  }, [found, chosen, onHouses]);

  async function count() {
    setBusy(true); setError("");
    try {
      const { list, skipped } = known ?? await askMap(lines, reach);
      const result = await postJson<Result>(url, { revision, variants: variants.map(v => v.model), buildings: list });
      if (alive.current) setFound({ list, skipped, result });
    } catch (e) {
      if (alive.current) setError(e instanceof Error && !(e instanceof TypeError) ? e.message : "Không kết nối được máy chủ.");
    } finally { if (alive.current) setBusy(false); }
  }

  const row = (label: string, r: Route) => <tr><th scope="row">{label}</th><td>{r.touched.length}</td><td>{r.near.length}</td></tr>;
  return <section className="route-houses" data-testid="route-houses">
    <h4>Nhà trên tuyến</h4>
    {!found && <p className="muted">Đếm nhà nằm trong mặt đường, theo OpenStreetMap. Khi bấm, vị trí tuyến được gửi tới máy chủ bản đồ đó.</p>}
    {!found && <button type="button" className="s" disabled={disabled || busy} onClick={() => void count()}>{busy ? "Đang đếm…" : "Đếm nhà trên tuyến"}</button>}
    {error && <p className="msg bad" role="alert">{error}</p>}
    {found && chosen && <>
      <div className="clearance-table"><table>
        <caption>Số nhà theo OpenStreetMap</caption>
        <thead><tr><th scope="col">Tuyến</th><th scope="col">Chạm mặt đường</th><th scope="col">Cách mép dưới 10 m</th></tr></thead>
        <tbody>{row("Bản đang xem", found.result.current)}{row(`Phương án ${rank}`, chosen)}</tbody>
      </table></div>
      {!found.list.length && <p className="msg warning">OpenStreetMap chưa vẽ nhà nào quanh tuyến. Có thể do thiếu dữ liệu, không có nghĩa là đất trống.</p>}
      {chosen.touched.length > 0 && <details><summary>Chỗ phương án {rank} chạm nhà</summary><ul>
        {chosen.touched.slice(0, 50).map(h => <li key={h.id}>{km(h.station)}{h.name && ` · ${h.name}`}</li>)}
        {chosen.touched.length > 50 && <li>và {chosen.touched.length - 50} nhà khác</li>}
      </ul></details>}
      {chosen.touched.length > 0 && <p className="muted">Viền vàng trên bản đồ là nhà phương án này chạm.</p>}
      {chosen.width_missing_m > 0 && <p className="msg warning">{Math.round(chosen.width_missing_m)} m chưa khai mặt cắt, chỉ xét tim tuyến.</p>}
      {found.skipped > 0 && <p className="msg warning">Bỏ qua {found.skipped} đường bao nhà vẽ chưa khép kín.</p>}
      <p className="muted">{found.result.note} Dữ liệu © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">người đóng góp OpenStreetMap</a>.</p>
    </>}
  </section>;
}
