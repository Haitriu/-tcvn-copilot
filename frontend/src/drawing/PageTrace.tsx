import { useEffect, useRef, useState } from "react";
import { pageImage } from "./api";
import type { XY } from "./trace";

const MAX_POINTS = 20;

interface Props {
  id: string;
  file: File;
  page: string;
  points: XY[]; // 0..1 theo bề ngang và chiều cao của hình, gốc góc trên trái
  line: XY[]; // nét máy chủ dò được, cùng cách tính
  busy: boolean;
  onPoints: (points: XY[]) => void;
  onTrace: () => void;
}

/** Hình của trang để người dùng chạm lên nét tim tuyến. Máy chủ dò nét, ở đây chỉ thu các điểm chạm. */
export function PageTrace({ id, file, page, points, line, busy, onPoints, onTrace }: Props) {
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const [zoom, setZoom] = useState(1);
  const frame = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    let made = "";
    setUrl(""); setError(""); setZoom(1);
    pageImage(id, file, page, controller.signal).then(blob => {
      if (!controller.signal.aborted) setUrl(made = URL.createObjectURL(blob));
    }).catch(e => { if (!controller.signal.aborted) setError(e instanceof Error && !(e instanceof TypeError) ? e.message : "Không tải được hình của trang. Hãy thử lại."); });
    return () => { controller.abort(); if (made) URL.revokeObjectURL(made); };
  }, [id, file, page]);

  /** Phóng to quanh giữa khung, để chỗ đang xem không chạy mất. */
  function scale(next: number) {
    const el = frame.current!, x = (el.scrollLeft + el.clientWidth / 2) / zoom, y = (el.scrollTop + el.clientHeight / 2) / zoom;
    setZoom(next);
    requestAnimationFrame(() => el.scrollTo(x * next - el.clientWidth / 2, y * next - el.clientHeight / 2));
  }

  function pick(e: React.MouseEvent<HTMLDivElement>) {
    if (points.length >= MAX_POINTS) return; // vẫn nhận khi máy chủ đang đọc, để không nuốt mất điểm chạm
    const r = e.currentTarget.getBoundingClientRect();
    const at = (v: number, from: number, size: number) => Math.min(1, Math.max(0, Number(((v - from) / size).toFixed(5))));
    onPoints([...points, [at(e.clientX, r.left, r.width), at(e.clientY, r.top, r.height)]]);
  }

  return <div className="page-trace">
    <p>Chạm vào <strong>đầu nét tim tuyến</strong>, rồi chạm vào <strong>cuối nét</strong>. Nét mờ, hở hoặc có nhiều nhánh thì chạm thêm vài điểm giữa theo thứ tự.</p>
    {error && <p className="msg bad" role="alert">{error}</p>}
    {!url && !error && <p role="status">Đang tải hình của trang…</p>}
    {url && <>
      <div className="page-frame" ref={frame}>
        <div className="page-sheet" data-testid="page-sheet" style={{ width: `${zoom * 100}%` }} onClick={pick}>
          <img src={url} alt="Trang bản vẽ" draggable={false}/>
          <svg viewBox="0 0 1 1" preserveAspectRatio="none"><polyline points={line.map(p => p.join(",")).join(" ")}/></svg>
          {points.map(([x, y], i) => <i key={i} style={{ left: `${x * 100}%`, top: `${y * 100}%` }}>{i + 1}</i>)}
        </div>
      </div>
      <div className="row tools">
        <button type="button" className="s" aria-label="Thu nhỏ hình" disabled={zoom <= 1} onClick={() => scale(zoom / 2)}>−</button>
        <button type="button" className="s" aria-label="Phóng to hình" disabled={zoom >= 8} onClick={() => scale(zoom * 2)}>+</button>
        <button type="button" className="s" disabled={!points.length} onClick={() => onPoints(points.slice(0, -1))}>Bỏ điểm cuối</button>
        <button type="button" className="s" disabled={!points.length} onClick={() => onPoints([])}>Chạm lại</button>
        <button type="button" className="p" disabled={busy || points.length < 2} onClick={onTrace}>Dò nét</button>
      </div>
      <p className="muted">{points.length ? `Đã chạm ${points.length} điểm.` : "Chưa chạm điểm nào."}{line.length > 1 && " Đường đỏ là nét đã dò, hãy phóng to để kiểm tra."}</p>
    </>}
  </div>;
}
