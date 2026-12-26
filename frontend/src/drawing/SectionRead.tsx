import { useEffect, useRef, useState, type MutableRefObject } from "react";
import { readPdfSection, type HalfSection, type PdfSection } from "./api";
import { metres } from "./ProfileChart";
import type { Side } from "./RightSide";

export type ReadSection = { lanes: string; lane_width: string; shoulder_width: string; median_width: string; right: Side | null };
/** Giữ kết quả khi khung này tạm bị gỡ, ví dụ lúc đọc lại bình đồ với tỉ lệ khác. */
export type SectionMemory = MutableRefObject<{ file: File; page: string; found: PdfSection[] } | undefined>;

const kinds = { lane: "Làn xe", shoulder: "Lề gia cố", soil: "Lề đất", median: "Phân cách", safety: "An toàn", sidewalk: "Vỉa hè", other: "Dải khác" };
const side = (h: HalfSection) => ({ lanes: String(h.lanes), lane_width: String(h.lane_width), shoulder_width: String(h.shoulder_width) });
const say = (h: HalfSection) => `${h.lanes} làn × ${metres(h.lane_width, 2)} m, lề ${metres(h.shoulder_width, 2)} m`;

const twoWay = (s: PdfSection) => !!s.right || (s.median_width ?? 0) > 0;

/** Đọc mặt cắt ngang trong PDF thành đề xuất. Chỉ điền vào ô khi người dùng bấm dùng. */
export function SectionRead({ id, source, memory, oneWay, onUse }: { id: string; source?: File; memory?: SectionMemory; oneWay: boolean; onUse: (section: ReadSection) => void }) {
  const [file, setFile] = useState(memory?.current?.file);
  const [page, setPage] = useState(memory?.current?.page ?? "");
  const [found, setFound] = useState(memory?.current?.found);
  const [used, setUsed] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const controller = useRef<AbortController>();
  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => setUsed(undefined), [oneWay]);

  async function read(next: File, at: string) {
    controller.current?.abort();
    const mine = controller.current = new AbortController();
    setFile(next); setBusy(true); setError(""); setFound(undefined); setUsed(undefined);
    if (memory) memory.current = undefined;
    try {
      const { sections } = await readPdfSection(id, next, at.trim(), mine.signal);
      if (mine.signal.aborted) return;
      setFound(sections);
      if (memory) memory.current = { file: next, page: at, found: sections };
    }
    catch (e) { if (!mine.signal.aborted) setError(e instanceof Error && !(e instanceof TypeError) ? e.message : "Không kết nối được máy chủ. Hãy thử lại."); }
    finally { if (!mine.signal.aborted) setBusy(false); }
  }

  return <div className="profile-read section-read" data-testid="section-read">
    <div className="row tools">
      {source && file !== source && <button type="button" className="s" disabled={busy} onClick={() => { setPage(""); void read(source, ""); }}>Tìm mặt cắt trong tệp này</button>}
      <label className="pdf-change file-button">{file ? "Chọn bản mặt cắt khác" : source ? "Đọc từ tệp khác" : "Đọc mặt cắt từ PDF hoặc ảnh"}
        <input type="file" accept=".pdf,application/pdf,image/png,image/jpeg" data-testid="section-upload" disabled={busy}
          onChange={e => { const next = e.target.files?.[0]; e.target.value = ""; if (next) { setPage(""); void read(next, ""); } }} /></label>
      {file && <><label className="page-pick">Trang<input inputMode="numeric" placeholder="tự tìm" value={page} onChange={e => setPage(e.target.value.replace(/\D/g, ""))} /></label>
        <button type="button" className="s" disabled={busy} onClick={() => void read(file, page)}>Đọc lại</button></>}
    </div>
    {busy && <p role="status">Đang tìm mặt cắt ngang… Bản quét có thể mất nửa phút.</p>}
    {error && <p className="msg bad" role="alert">{error}</p>}
    {found?.map((s, i) => <section key={i} data-testid="read-section" aria-label={`Mặt cắt ${i + 1}`}>
      <p><b>Mặt cắt {found.length > 1 ? i + 1 : ""} ở trang {s.page}</b>, rộng {metres(s.total_width, 2)} m</p>
      <div className="strips">{s.strips.map((p, k) => <div key={k} className={"strip " + (p.kind ?? "none")} style={{ flexGrow: p.width }} title={p.label ?? undefined}/>)}</div>
      <table><thead><tr><th>Dải, trái sang phải</th><th>Rộng (m)</th></tr></thead><tbody>{s.strips.map((p, k) => <tr key={k}>
        <td><span className={"strip-key " + (p.kind ?? "none")}/>{p.kind ? kinds[p.kind] : "Không ghi tên"}{p.kind && !p.label && <small> suy từ bên đối xứng</small>}</td>
        <td>{p.count ? `${p.count} × ${metres(p.width / p.count, 2)}` : metres(p.width, 2)}</td></tr>)}</tbody></table>
      {s.warnings.map(w => <p className="msg warning" key={w}>{w}</p>)}
      {s.left && <>
        <p>{s.right ? <>Bên trái: {say(s.left)}. Bên phải: {say(s.right)}.</> : <>Mỗi bên: {say(s.left)}.</>} Dải phân cách {metres(s.median_width ?? 0, 2)} m.</p>
        {oneWay && (twoWay(s) ? <p className="msg warning">Bạn đang khai đường một chiều, còn mặt cắt này có hai chiều riêng. Bỏ đánh dấu Đường một chiều nếu muốn dùng.</p> :
          <p className="muted">Bạn đang khai đường một chiều, nên hệ thống điền tổng {2 * s.left.lanes} làn.</p>)}
        <button type="button" className={used === i ? "s" : "p"} disabled={oneWay && twoWay(s)} onClick={() => { onUse({ ...side(s.left!), ...(oneWay ? { lanes: String(2 * s.left!.lanes) } : {}), median_width: String(s.median_width ?? 0), right: s.right && side(s.right) }); setUsed(i); }}>
          {used === i ? "Đã điền vào các ô dưới" : "Dùng mặt cắt này"}</button></>}
    </section>)}
  </div>;
}
