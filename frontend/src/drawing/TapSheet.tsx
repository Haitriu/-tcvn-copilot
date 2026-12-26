import { useRef, useState, type ReactNode } from "react";
import type { XY } from "./trace";

/** Hình phóng to được để chạm điểm. Tọa độ 0..1 theo bề ngang và chiều cao của hình, gốc góc trên trái. */
export function TapSheet({ url, alt, points, line, max, onPoints, children }: {
  url: string; alt: string; points: XY[]; line: XY[]; max: number; onPoints: (points: XY[]) => void; children: ReactNode;
}) {
  const [zoom, setZoom] = useState(1);
  const frame = useRef<HTMLDivElement>(null);

  /** Phóng to quanh giữa khung, để chỗ đang xem không chạy mất. */
  function scale(next: number) {
    const el = frame.current!, x = (el.scrollLeft + el.clientWidth / 2) / zoom, y = (el.scrollTop + el.clientHeight / 2) / zoom;
    setZoom(next);
    requestAnimationFrame(() => el.scrollTo(x * next - el.clientWidth / 2, y * next - el.clientHeight / 2));
  }

  function pick(e: React.MouseEvent<HTMLDivElement>) {
    if (points.length >= max) return; // vẫn nhận khi máy chủ đang đọc, để không nuốt mất điểm chạm
    const r = e.currentTarget.getBoundingClientRect();
    const at = (v: number, from: number, size: number) => Math.min(1, Math.max(0, Number(((v - from) / size).toFixed(5))));
    onPoints([...points, [at(e.clientX, r.left, r.width), at(e.clientY, r.top, r.height)]]);
  }

  return <>
    <div className="page-frame" ref={frame}>
      <div className="page-sheet" data-testid="page-sheet" style={{ width: `${zoom * 100}%` }} onClick={pick}>
        <img src={url} alt={alt} draggable={false}/>
        <svg viewBox="0 0 1 1" preserveAspectRatio="none"><polyline points={line.map(p => p.join(",")).join(" ")}/></svg>
        {points.map(([x, y], i) => <i key={i} style={{ left: `${x * 100}%`, top: `${y * 100}%` }}>{i + 1}</i>)}
      </div>
    </div>
    <div className="row tools">
      <button type="button" className="s" aria-label="Thu nhỏ hình" disabled={zoom <= 1} onClick={() => scale(zoom / 2)}>−</button>
      <button type="button" className="s" aria-label="Phóng to hình" disabled={zoom >= 8} onClick={() => scale(zoom * 2)}>+</button>
      <button type="button" className="s" disabled={!points.length} onClick={() => onPoints(points.slice(0, -1))}>Bỏ điểm cuối</button>
      <button type="button" className="s" disabled={!points.length} onClick={() => onPoints([])}>Chạm lại</button>
      {children}
    </div>
  </>;
}
