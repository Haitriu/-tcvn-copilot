import { useEffect, useRef, useState, type MutableRefObject } from "react";
import { ApiError } from "../api";
import { fitStakes, readPdfProfile, type PdfPlanResult, type PdfProfile, type Stake, type StakeHint } from "./api";
import { metres, ProfileChart, profileAt } from "./ProfileChart";
import { innerVertices } from "./profileEnd";
import { stakeRows, StakeTable, type StakeRow } from "./StakeTable";

export type ReadProfile = { zStart: string; zEnd: string; rows: { sta: string; elev: string; curve_length: string }[] };

export type ProfileMemory = MutableRefObject<{ file: File; page: string; found?: PdfProfile; table?: StakeRow[]; error: string } | undefined>;

const km = (value: number, digits: number) => {
  const v = Number(value.toFixed(digits)); // làm tròn trước, để 999,7 m không thành Km0+1.000
  return `Km${Math.floor(v / 1000)}+${(v % 1000).toLocaleString("vi-VN", { minimumIntegerDigits: 3, maximumFractionDigits: digits })}`;
};

/** Đọc bảng trắc dọc trong PDF thành đề xuất. Chỉ điền vào bảng khi người dùng bấm dùng.
 * `source` là tệp bình đồ đang mở: hồ sơ thường gộp các bản vẽ trong một tệp.
 * `memory` giữ kết quả và bảng đang sửa khi khung này tạm bị gỡ, ví dụ lúc đọc lại bình đồ với tỉ lệ khác. */
export function ProfileRead({ id, length, planStart, source, memory, onUse }: { id: string; length: number | null; planStart?: PdfPlanResult["start"]; source?: File; memory?: ProfileMemory; onUse: (profile: ReadProfile) => void }) {
  const [file, setFile] = useState(memory?.current?.file);
  const [page, setPage] = useState(memory?.current?.page ?? "");
  const [found, setFound] = useState(memory?.current?.found);
  const [busy, setBusy] = useState(false);
  const [usedFor, setUsedFor] = useState<number | null>(); // chiều dài tuyến lúc bấm dùng
  const [error, setError] = useState(memory?.current?.error ?? "");
  const [table, setTable] = useState(memory?.current?.table); // bảng cọc đang sửa
  const controller = useRef<AbortController>();
  useEffect(() => () => controller.current?.abort(), []);
  // Ghi sau mỗi lần đổi, nên gỡ khung giữa lúc đang tính lại vẫn còn bảng người dùng đã sửa.
  useEffect(() => { if (memory) memory.current = file && { file, page, found, table, error }; }, [memory, file, page, found, table, error]);

  function read(next: File, at: string) {
    setFile(next); setTable(undefined);
    return load(signal => readPdfProfile(id, next, at.trim(), signal));
  }

  async function load(get: (signal: AbortSignal) => Promise<PdfProfile>) {
    controller.current?.abort();
    const mine = controller.current = new AbortController();
    setBusy(true); setError(""); setFound(undefined); setUsedFor(undefined);
    try {
      const result = await get(mine.signal);
      if (mine.signal.aborted) return;
      setFound(result); setTable(undefined);
    }
    catch (e) {
      if (mine.signal.aborted) return;
      setError(e instanceof Error && !(e instanceof TypeError) ? e.message : "Không kết nối được máy chủ. Hãy thử lại.");
      const body = e instanceof ApiError ? e.body as { stakes?: Stake[] | null; hints?: StakeHint[] } | undefined : undefined;
      if (body?.stakes) setTable(stakeRows(body.stakes, body.hints));
      // Tính lại vẫn chưa được: giữ bảng đang sửa, chỉ cập nhật chỗ đáng ngờ. Gợi ý thiếu cọc chưa xem thì giữ lại.
      else if (body?.hints) setTable(rows => rows?.map((r, i) => ({ ...r, hints: [...r.hints?.filter(h => h.kind !== "row") ?? [], ...body.hints!.filter(h => h.row === i)] })));
    }
    finally { if (!mine.signal.aborted) setBusy(false); }
  }

  const used = usedFor !== undefined && (usedFor === length || usedFor !== null && length !== null && Math.abs(usedFor - length) <= 0.01);
  const known = length !== null && length > 0;
  const gap = found && known ? found.length_m - length : 0;
  // Trắc dọc dài hơn tuyến thì cắt ở cuối tuyến; ngắn hơn hẳn thì thiếu số liệu, không kéo dài hộ.
  const short = known && gap < -Math.max(1, 0.003 * length);
  const inner = found ? innerVertices(found.points, known ? length : null) : [];
  // Chỉ so khi trắc dọc ghi lý trình thật; dòng cộng dồn thường tính lại từ 0 trên từng bản vẽ.
  const shift = found?.source === "chainage" && found.start_chainage !== null && planStart ? found.start_chainage - planStart.chainage_m : null;
  const apart = shift !== null && Math.abs(shift) > planStart!.tolerance_m;
  const cut = !!found && inner.length < found.points.length - 2;

  function use() {
    if (!found) return;
    const plain = (v: number) => String(Math.round(v * 1000) / 1000);
    const last = found.points[found.points.length - 1];
    onUse({
      zStart: plain(found.points[0].elev),
      zEnd: plain(known && gap > 0 ? profileAt(found.points, length).elev : last.elev),
      rows: inner.map(p => ({ sta: plain(p.sta), elev: plain(p.elev), curve_length: p.curve_length ? plain(p.curve_length) : "" })),
    });
    setUsedFor(length);
  }

  return <div className="profile-read" data-testid="profile-read">
    <div className="row tools">
      {source && file !== source && <button type="button" className="s" disabled={busy} onClick={() => { setPage(""); void read(source, ""); }}>Tìm trắc dọc trong tệp này</button>}
      <label className="pdf-change file-button">{file ? "Chọn bản trắc dọc khác" : source ? "Đọc từ tệp khác" : "Đọc trắc dọc từ PDF hoặc ảnh"}
        <input type="file" accept=".pdf,application/pdf,image/png,image/jpeg" data-testid="profile-upload" disabled={busy}
          onChange={e => { const next = e.target.files?.[0]; e.target.value = ""; if (next) { setPage(""); void read(next, ""); } }} /></label>
      {file && <><label className="page-pick">Trang<input inputMode="numeric" placeholder="tự tìm" value={page} onChange={e => setPage(e.target.value.replace(/\D/g, ""))} /></label>
        <button type="button" className="s" disabled={busy} onClick={() => void read(file, page)}>Đọc lại</button></>}
    </div>
    {busy && <p role="status">{table ? "Đang tính lại trắc dọc…" : "Đang đọc bảng trắc dọc… Bản quét có thể mất nửa phút."}</p>}
    {error && <p className="msg bad" role="alert">{error}</p>}
    {table && file && <StakeTable rows={table} busy={busy} onChange={setTable} onClose={found && (() => setTable(undefined))}
      onFit={stakes => void load(signal => fitStakes(id, stakes, signal))}/>}
    {found && !table && <>
      <p>{found.source === "typed" ? "Bảng đã sửa có" : "Đọc được"} <b>{found.stakes.length} cọc</b>{found.pages.length > 0 && ` ở trang ${found.pages.join(", ")}`}, dài <b>{metres(found.length_m, 2)} m</b>
        {found.start_chainage ? `, bắt đầu từ ${km(found.start_chainage, 2)}` : ""}.
        Khớp thành {found.points.length - 2} đỉnh đổi dốc, lệch lớn nhất {metres(found.max_deviation_m * 1000, 0)} mm so với cao độ ghi trên bản vẽ.</p>
      <ProfileChart points={found.points} />
      <table><thead><tr><th>Lý trình (m)</th><th>Cao độ (m)</th><th>Cong đứng (m)</th><th>Bán kính (m)</th></tr></thead>
        <tbody>{found.points.map((p, i) => <tr key={i}><td>{metres(p.sta, 1)}</td><td>{metres(p.elev, 2)}</td>
          <td>{p.curve_length ? metres(p.curve_length, 0) : "–"}</td>
          <td>{p.radius_m ? metres(p.radius_m, 0) : "–"}{p.label_radius_m ? <small> bản vẽ: {metres(p.label_radius_m, 0)}</small> : null}</td></tr>)}</tbody></table>
      {found.warnings.map(w => <p className="msg warning" key={w}>{w}</p>)}
      {shift !== null && (apart ? <p className="msg warning" role="alert">Trắc dọc bắt đầu từ {km(found.start_chainage!, 2)}, còn theo nhãn trên bình đồ thì tuyến bắt đầu khoảng {km(Math.max(0, planStart!.chainage_m), 0)},
        lệch chừng {metres(Math.abs(shift), 0)} m. Nếu dùng, cao độ sẽ nằm sai chỗ. Hãy kiểm tra hai bản vẽ có cùng đoạn tuyến và cùng chiều không.</p>
        : <p className="muted">Lý trình đầu khớp với nhãn trên bình đồ.</p>)}
      {known && Math.abs(gap) > Math.max(1, 0.003 * length) && <p className="msg warning" role="alert">Trắc dọc dài {metres(found.length_m, 1)} m nhưng tuyến dài {metres(length, 1)} m.
        {short ? " Trắc dọc không phủ hết tuyến, hãy kiểm tra lại tỉ lệ, chọn đúng bản vẽ hoặc nhập tay." : ` Phần dư ở cuối sẽ bị bỏ${cut ? ", kể cả đỉnh nằm ở đó" : ""}. Hãy kiểm tra hai bản vẽ có cùng đoạn tuyến không.`}</p>}
      {cut && gap <= Math.max(1, 0.003 * length!) && <p className="msg warning" role="alert">Đỉnh trắc dọc sát cuối tuyến có cong đứng vượt quá cuối tuyến nên không được đưa vào. Hãy tự xem lại cao độ đoạn cuối.</p>}
      {usedFor !== undefined && !used && <p className="msg warning" role="alert">Chiều dài tuyến đã đổi sau khi điền trắc dọc, nên cao độ cuối tuyến không còn đúng. Hãy bấm dùng lại.</p>}
      <button type="button" className={used ? "s" : "p"} disabled={short} onClick={use}>{used ? "Đã điền vào bảng dưới" : "Dùng trắc dọc này"}</button>
      <button type="button" className="s" onClick={() => setTable(stakeRows(found.stakes.map(([sta, elev]) => [sta + (found.start_chainage ?? 0), elev])))}>Sửa bảng cọc</button>
      {!known && <p className="muted">Chưa biết chiều dài tuyến nên chưa đối chiếu được.</p>}
    </>}
  </div>;
}
