import { useEffect, useState } from "react";
import { pageImage } from "./api";
import { TapSheet } from "./TapSheet";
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

  useEffect(() => {
    const controller = new AbortController();
    let made = "";
    setUrl(""); setError("");
    pageImage(id, file, page, controller.signal).then(blob => {
      if (!controller.signal.aborted) setUrl(made = URL.createObjectURL(blob));
    }).catch(e => { if (!controller.signal.aborted) setError(e instanceof Error && !(e instanceof TypeError) ? e.message : "Không tải được hình của trang. Hãy thử lại."); });
    return () => { controller.abort(); if (made) URL.revokeObjectURL(made); };
  }, [id, file, page]);

  return <div className="page-trace">
    <p>Chạm vào <strong>đầu nét tim tuyến</strong>, rồi chạm vào <strong>cuối nét</strong>. Nét mờ, hở hoặc có nhiều nhánh thì chạm thêm vài điểm giữa theo thứ tự.</p>
    {error && <p className="msg bad" role="alert">{error}</p>}
    {!url && !error && <p role="status">Đang tải hình của trang…</p>}
    {url && <>
      <TapSheet url={url} alt="Trang bản vẽ" points={points} line={line} max={MAX_POINTS} onPoints={onPoints}>
        <button type="button" className="p" disabled={busy || points.length < 2} onClick={onTrace}>Dò nét</button>
      </TapSheet>
      <p className="muted">{points.length ? `Đã chạm ${points.length} điểm.` : "Chưa chạm điểm nào."}{line.length > 1 && " Đường đỏ là nét đã dò, hãy phóng to để kiểm tra."}</p>
    </>}
  </div>;
}
