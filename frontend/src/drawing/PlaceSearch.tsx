// Tìm địa điểm theo tên bằng Nominatim của OpenStreetMap. Trình duyệt gọi thẳng, và chỉ gọi khi người dùng bấm Tìm:
// quy định của dịch vụ cấm gợi ý theo từng chữ và giới hạn một lượt mỗi giây.
import { useEffect, useRef, useState } from "react";
import type { XY } from "./trace";

type Found = { place_id: number; display_name: string; lat: string; lon: string; boundingbox: [string, string, string, string] };
export type Box = [west: number, south: number, east: number, north: number];

/** Khung nhìn quanh nơi tìm được, rộng ít nhất khoảng 600 m để còn thấy đường xung quanh. */
function boxOf(f: Found): Box {
  const [s, n, w, e] = f.boundingbox.map(Number), x = (w + e) / 2, y = (s + n) / 2;
  const half = (size: number) => Math.max(size * .6, .003);
  return [x - half(e - w), y - half(n - s), x + half(e - w), y + half(n - s)];
}

export function PlaceSearch({ names = [], province, center, onFound }: { names?: string[]; province: string; center: XY; onFound: (box: Box) => void }) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<Found[]>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const last = useRef(0), turn = useRef(0);
  const joined = names.join("|");
  useEffect(() => { setText(names[0] ?? ""); }, [joined]);
  useEffect(() => { turn.current++; setFound(undefined); setMessage(""); setBusy(false); }, [joined, province]);

  async function search(name = text) {
    if (busy || name.trim().length < 2) return;
    const mine = ++turn.current;
    setText(name); setBusy(true); setMessage(""); setFound(undefined);
    try {
      await new Promise(done => setTimeout(done, Math.max(0, last.current + 1100 - Date.now())));
      if (mine !== turn.current) return;
      last.current = Date.now();
      const [x, y] = center;
      const query = new URLSearchParams({ q: name.trim(), format: "jsonv2", countrycodes: "vn", limit: "5", "accept-language": "vi",
        viewbox: [x - .6, y - .5, x + .6, y + .5].join(","), bounded: "1" });
      const reply = await fetch(`https://nominatim.openstreetmap.org/search?${query}`, { signal: AbortSignal.timeout(15000) });
      if (!reply.ok) throw new Error();
      const list = (await reply.json() as Found[]).filter(f => boxOf(f).every(Number.isFinite));
      if (mine !== turn.current) return;
      setFound(list);
      if (!list.length) setMessage(`Không thấy “${name.trim()}” quanh ${province}. Hãy thử tên khác, đổi khu vực, hoặc kéo bản đồ.`);
    } catch { if (mine === turn.current) setMessage("Chưa tìm được lúc này. Hãy thử lại, hoặc kéo bản đồ tới nơi cần."); }
    finally { if (mine === turn.current) setBusy(false); }
  }

  return <div className="place-search" data-testid="place-search">
    <form onSubmit={e => { e.preventDefault(); void search(); }}>
      <input type="search" aria-label="Tìm địa điểm trên bản đồ" placeholder="Tên đường, nút giao, phường…" maxLength={120} value={text} onChange={e => setText(e.target.value)}/>
      <button className="s" disabled={busy || text.trim().length < 2}>{busy ? "Đang tìm…" : "Tìm"}</button>
    </form>
    {names.length > 1 && <div className="brief-examples">{names.map(n => <button key={n} type="button" className="s" disabled={busy} onClick={() => void search(n)}>Tìm {n}</button>)}</div>}
    <div role="status">{message && <p className="msg warning">{message}</p>}</div>
    {!!found?.length && <ul>{found.map(f => <li key={f.place_id}><button type="button" className="s" onClick={() => onFound(boxOf(f))}>{f.display_name}</button></li>)}</ul>}
    <p className="muted">Tên địa điểm được gửi tới <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> khi bạn bấm Tìm.</p>
  </div>;
}
