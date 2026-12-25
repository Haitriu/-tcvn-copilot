// Tìm địa điểm theo tên bằng Nominatim của OpenStreetMap. Trình duyệt gọi thẳng, và chỉ gọi khi người dùng bấm Tìm:
// quy định của dịch vụ cấm gợi ý theo từng chữ và giới hạn một lượt mỗi giây.
import { useEffect, useRef, useState } from "react";
import type { XY } from "./trace";

type Found = { place_id: number; display_name: string; lat: string; lon: string; boundingbox: [string, string, string, string]; geojson?: { type: string; coordinates: unknown } };
export type Box = [west: number, south: number, east: number, north: number];

/** Khung nhìn quanh nơi tìm được, rộng ít nhất khoảng 600 m để còn thấy đường xung quanh. */
function boxOf(f: Found): Box {
  const [s, n, w, e] = f.boundingbox.map(Number), x = (w + e) / 2, y = (s + n) / 2;
  const half = (size: number) => Math.max(size * .6, .003);
  return [x - half(e - w), y - half(n - s), x + half(e - w), y + half(n - s)];
}

/** Các đoạn tim đường trong kết quả tìm. */
const segments = (list: Found[]) => list.flatMap(f => f.geojson?.type === "LineString" ? [f.geojson.coordinates as XY[]] : f.geojson?.type === "MultiLineString" ? f.geojson.coordinates as XY[][] : [])
  .flatMap(line => line.slice(1).map((q, i): [XY, XY] => [line[i], q]));

/** Chỗ hai đường cắt nhau hoặc gần nhau nhất, và khoảng cách còn lại tính bằng mét. */
export function meeting(a: [XY, XY][], b: [XY, XY][]): { at: XY; gap: number } | undefined {
  let best: { at: XY; gap: number } | undefined;
  const kx = 111320 * Math.cos((a[0]?.[0][1] ?? 0) * Math.PI / 180), ky = 110600;
  const keep = (at: XY, gap: number) => { if (!best || gap < best.gap) best = { at, gap }; };
  const near = (p: XY, [q, r]: [XY, XY]) => {
    const ux = (r[0] - q[0]) * kx, uy = (r[1] - q[1]) * ky, px = (p[0] - q[0]) * kx, py = (p[1] - q[1]) * ky;
    const t = Math.max(0, Math.min(1, (px * ux + py * uy) / (ux * ux + uy * uy || 1)));
    keep(p, Math.hypot(px - t * ux, py - t * uy));
  };
  for (const s of a) for (const t of b) {
    const [p, q] = s, [r, w] = t, ux = q[0] - p[0], uy = q[1] - p[1], vx = w[0] - r[0], vy = w[1] - r[1], cross = ux * vy - uy * vx;
    if (cross) {
      const i = ((r[0] - p[0]) * vy - (r[1] - p[1]) * vx) / cross, j = ((r[0] - p[0]) * uy - (r[1] - p[1]) * ux) / cross;
      if (i >= 0 && i <= 1 && j >= 0 && j <= 1) return { at: [p[0] + i * ux, p[1] + i * uy], gap: 0 }; // cầu vượt cũ cắt nhau mà không chung nút
    }
    near(p, t); near(q, t); near(r, s); near(w, s);
  }
  return best;
}
const MEET_M = 60; // hai chiều đường và đảo giao thông làm tim đường không chạm nhau

export function PlaceSearch({ names = [], province, center, onFound }: { names?: string[]; province: string; center: XY; onFound: (box: Box) => void }) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<Found[]>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const last = useRef(0), turn = useRef(0);
  const joined = names.join("|");
  useEffect(() => { setText(names[0] ?? ""); }, [joined]);
  useEffect(() => { turn.current++; setFound(undefined); setMessage(""); setBusy(false); }, [joined, province]);

  async function ask(name: string, extra: Record<string, string>): Promise<Found[]> {
    await new Promise(done => setTimeout(done, Math.max(0, last.current + 1100 - Date.now())));
    last.current = Date.now();
    const [x, y] = center;
    const query = new URLSearchParams({ q: name.trim(), format: "jsonv2", countrycodes: "vn", "accept-language": "vi",
      viewbox: [x - .6, y - .5, x + .6, y + .5].join(","), bounded: "1", ...extra });
    const reply = await fetch(`https://nominatim.openstreetmap.org/search?${query}`, { signal: AbortSignal.timeout(15000) });
    if (!reply.ok) throw new Error();
    return (await reply.json() as Found[]).filter(f => boxOf(f).every(Number.isFinite));
  }
  const missing = (name: string) => `Không thấy “${name.trim()}” quanh ${province}. Hãy thử tên khác, đổi khu vực, hoặc kéo bản đồ.`;
  async function run(work: (current: () => boolean) => Promise<void>) {
    if (busy) return;
    const mine = ++turn.current;
    setBusy(true); setMessage(""); setFound(undefined);
    try { await work(() => mine === turn.current); } catch { if (mine === turn.current) setMessage("Chưa tìm được lúc này. Hãy thử lại, hoặc kéo bản đồ tới nơi cần."); }
    finally { if (mine === turn.current) setBusy(false); }
  }

  const search = (name = text) => name.trim().length < 2 ? undefined : run(async current => {
    setText(name);
    const list = await ask(name, { limit: "5" });
    if (!current()) return;
    setFound(list);
    if (!list.length) setMessage(missing(name));
  });
  /** Đưa bản đồ tới chỗ hai đường gặp nhau. */
  const meet = (first: string, second: string) => run(async current => {
    const lines: [XY, XY][][] = [];
    for (const name of [first, second]) {
      if (!current()) return;
      const found = segments(await ask(name, { limit: "40", layer: "address", dedupe: "0", polygon_geojson: "1" }));
      if (!current()) return;
      if (!found.length) { setMessage(missing(name)); return; }
      lines.push(found);
    }
    const spot = meeting(lines[0], lines[1]);
    if (!spot || spot.gap > MEET_M) { setMessage(`Chưa thấy chỗ ${first} gặp ${second}. Hãy tìm từng đường.`); return; }
    onFound([spot.at[0] - .003, spot.at[1] - .003, spot.at[0] + .003, spot.at[1] + .003]);
    setMessage(`Bản đồ đang ở chỗ ${first} gặp ${second}. Hãy đối chiếu trước khi đặt cầu.`);
  });

  return <div className="place-search" data-testid="place-search">
    <form onSubmit={e => { e.preventDefault(); void search(); }}>
      <input type="search" aria-label="Tìm địa điểm trên bản đồ" placeholder="Tên đường, nút giao, phường…" maxLength={120} value={text} onChange={e => setText(e.target.value)}/>
      <button className="s" disabled={busy || text.trim().length < 2}>{busy ? "Đang tìm…" : "Tìm"}</button>
    </form>
    {names.length > 1 && <div className="brief-examples"><button type="button" className="p" disabled={busy} onClick={() => void meet(names[0], names[1])}>Tới chỗ {names[0]} gặp {names[1]}</button>
      {names.map(n => <button key={n} type="button" className="s" disabled={busy} onClick={() => void search(n)}>Tìm {n}</button>)}</div>}
    <div role="status">{message && <p className={message.startsWith("Bản đồ") ? "msg info" : "msg warning"}>{message}</p>}</div>
    {!!found?.length && <ul>{found.map(f => <li key={f.place_id}><button type="button" className="s" onClick={() => onFound(boxOf(f))}>{f.display_name}</button></li>)}</ul>}
    <p className="muted">Tên địa điểm được gửi tới <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> khi bạn bấm Tìm.</p>
  </div>;
}
