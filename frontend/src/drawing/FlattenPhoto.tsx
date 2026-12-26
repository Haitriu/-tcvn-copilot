import { useEffect, useMemo, useState } from "react";
import { cornersError, lies, seenRatio, sortCorners, straighten, type Paper } from "./straighten";
import { TapSheet } from "./TapSheet";
import type { XY } from "./trace";

const sizes: Record<string, [number, number]> = { A4: [297, 210], A3: [420, 297], A2: [594, 420], A1: [841, 594], A0: [1189, 841] };
const mm = (text: string) => text.trim() ? Number(text.trim().replace(",", ".")) : NaN;

/** Nắn ảnh chụp nghiêng máy: người dùng chạm bốn góc tờ giấy và cho biết khổ giấy. Làm ngay trong trình duyệt. */
export function FlattenPhoto({ file, onDone, onCancel }: { file: File; onDone: (flat: File, paper: Paper) => void; onCancel: () => void }) {
  const [url, setUrl] = useState("");
  const [image, setImage] = useState<[number, number]>();
  const [points, setPoints] = useState<XY[]>([]);
  const [size, setSize] = useState("");
  const [turned, setTurned] = useState<boolean>(); // người dùng chọn chiều giấy, bỏ trống thì theo ảnh
  const [own, setOwn] = useState(["", ""]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const made = URL.createObjectURL(file);
    let live = true;
    setUrl(made);
    createImageBitmap(file).then(b => { if (live) setImage([b.width, b.height]); b.close(); }, () => { if (live) setError("Không mở được ảnh này."); });
    return () => { live = false; URL.revokeObjectURL(made); };
  }, [file]);

  const corners = useMemo(() => image && points.length === 4 ? sortCorners(points).map(([x, y]): XY => [x * image[0], y * image[1]]) : null, [image, points]);
  const wrong = corners ? cornersError(corners) : "";
  const wide = turned ?? (corners && !wrong ? lies(corners, ...image!) : true);
  const custom = own.map(mm) as [number, number];
  const sized = size === "own" ? custom.every(v => v >= 50 && v <= 5000) : !!size;
  const paper: Paper = size === "own" ? custom : sizes[size] ? wide ? sizes[size] : [sizes[size][1], sizes[size][0]] : null;
  const seen = corners && !wrong ? seenRatio(corners, ...image!) : null;
  const chosen = paper ? paper[0] / paper[1] : wide ? Math.SQRT2 : 1 / Math.SQRT2;
  const odd = sized && seen !== null && Math.abs(Math.log(seen / chosen)) > 0.08;

  async function run() {
    setBusy(true); setError("");
    await new Promise(done => setTimeout(done, 30)); // cho trình duyệt vẽ dòng chờ trước khi tính
    try { onDone(await straighten(file, corners!, paper, wide), paper); }
    catch { setError("Không nắn được ảnh này, có thể máy thiếu bộ nhớ. Hãy chụp lại với độ phân giải thấp hơn."); setBusy(false); }
  }

  return <div className="page-trace" data-testid="straighten">
    <p>Chạm vào <strong>bốn góc của tờ giấy</strong> trên ảnh, theo thứ tự nào cũng được. Phóng to để chạm sát góc. Ảnh thiếu góc giấy thì chạm bốn góc khung bản vẽ và tự nhập kích thước khung.</p>
    {url && <TapSheet url={url} alt="Ảnh chụp bản vẽ" points={points} line={corners && image ? [...corners, corners[0]].map(([x, y]): XY => [x / image[0], y / image[1]]) : []} max={4} onPoints={setPoints}>{null}</TapSheet>}
    <div className="pdf-options">
      <label>Khổ giấy<select value={size} onChange={e => setSize(e.target.value)}>
        <option value="">Chọn khổ giấy</option>{Object.keys(sizes).map(k => <option key={k}>{k}</option>)}
        <option value="ratio">Khổ A, không rõ cỡ</option><option value="own">Tự nhập kích thước</option></select></label>
      {size === "own" ? ["Bề ngang trên ảnh (mm)", "Chiều cao trên ảnh (mm)"].map((label, i) => <label key={label}>{label}
        <input inputMode="decimal" value={own[i]} onChange={e => setOwn(o => o.map((v, k) => k === i ? e.target.value : v))}/></label>) :
        <label>Chiều giấy trên ảnh<select value={wide ? "ngang" : "doc"} onChange={e => setTurned(e.target.value === "ngang")}>
          <option value="ngang">Nằm ngang</option><option value="doc">Đứng dọc</option></select></label>}
    </div>
    {wrong && <p className="msg bad" role="alert">{wrong}</p>}
    {odd && <p className="msg warning" role="status">Tờ giấy trong ảnh có vẻ rộng gấp {seen!.toLocaleString("vi-VN", { maximumFractionDigits: 2 })} lần chiều cao, còn khổ bạn chọn là {chosen.toLocaleString("vi-VN", { maximumFractionDigits: 2 })} lần. Hãy xem lại bốn góc và khổ giấy, vì chọn sai thì bán kính sẽ sai. Ảnh đã cắt xén thì bỏ qua lời nhắc này.</p>}
    {error && <p className="msg bad" role="alert">{error}</p>}
    <div className="row tools">
      <button type="button" className="p" disabled={busy || !corners || !!wrong || !sized} onClick={() => void run()}>{busy ? "Đang nắn ảnh…" : "Nắn phẳng ảnh"}</button>
      <button type="button" className="s" disabled={busy} onClick={onCancel}>Thôi, dùng ảnh gốc</button>
    </div>
  </div>;
}
