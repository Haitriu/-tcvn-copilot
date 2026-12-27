import { Fragment, useRef } from "react";
import type { Stake, StakeHint } from "./api";

export type StakeRow = { sta: string; elev: string; added?: boolean; hints?: StakeHint[] };

const shown = (v: number | null) => v === null ? "" : String(Math.round(v * 1000) / 1000).replace(".", ",");
const parsed = (text: string) => /^\s*-?\d+([.,]\d+)?\s*$/.test(text) ? Number(text.replace(",", ".")) : null;
export const stakeRows = (stakes: Stake[], hints: StakeHint[] = []): StakeRow[] =>
  stakes.map(([sta, elev], i) => ({ sta: shown(sta), elev: shown(elev), hints: hints.filter(h => h.row === i) }));

/** Cọc người dùng thêm được đưa vào đúng chỗ theo lý trình. Cọc đọc từ bản vẽ giữ nguyên thứ tự để lý trình đọc sai còn lộ ra. */
export function inOrder(rows: StakeRow[]): StakeRow[] {
  const out = rows.filter(r => !r.added);
  for (const row of rows.filter(r => r.added)) {
    const at = out.findIndex(r => (parsed(r.sta) ?? -Infinity) > (parsed(row.sta) ?? Infinity));
    out.splice(at < 0 ? out.length : at, 0, row);
  }
  return out;
}

/** Bảng cọc đọc từ bản vẽ. Người dùng điền ô trống hoặc sửa số sai rồi tính lại, không phải nhập cả bảng. */
export function StakeTable({ rows, busy, onChange, onFit, onClose }: {
  rows: StakeRow[]; busy: boolean; onChange: (rows: StakeRow[]) => void; onFit: (stakes: [number, number][]) => void; onClose?: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const values = rows.map(r => [parsed(r.sta), parsed(r.elev)] as Stake);
  const missing = values.flat().filter(v => v === null).length;
  const doubts = rows.reduce((n, r) => n + (r.hints?.length ?? 0), 0);
  const set = (i: number, part: Partial<StakeRow>) => onChange(rows.map((r, k) => k === i ? { ...r, ...part } : r));
  // Sửa số của cọc nào thì gợi ý về chính cọc đó hết tác dụng; gợi ý thiếu cọc thì chờ người dùng xác nhận.
  const edit = (i: number, part: Partial<StakeRow>) => set(i, { ...part, hints: rows[i].hints?.filter(h => h.kind !== "row") });
  const next = (selector: string) => {
    const target = box.current?.querySelector<HTMLElement>(selector);
    target?.scrollIntoView({ block: "center" });
    target?.focus({ preventScroll: true });
  };
  const hint = (i: number, h: StakeHint) => <div className="stake-hint" key={h.kind + h.text}><span>{h.kind === "row" && `Cọc ${i + 1}: `}{h.text}</span>
    <button type="button" className="s" aria-label={`Đã xem gợi ý ở cọc ${i + 1}`} onClick={() => set(i, { hints: rows[i].hints?.filter(o => o !== h) })}>Đã xem</button></div>;
  const hintsAt = (i: number, before: boolean) => rows[i].hints?.filter(h => (h.kind === "before") === before).map(h => hint(i, h));
  const field = (i: number, key: "sta" | "elev", label: string) =>
    <input inputMode="decimal" aria-label={`${label} cọc ${i + 1}`} aria-invalid={parsed(rows[i][key]) === null} value={rows[i][key]}
      onChange={e => edit(i, { [key]: e.target.value })} />;
  const add = () => {
    onChange([...rows, { sta: "", elev: "", added: true }]);
    requestAnimationFrame(() => { const list = box.current; if (list) { list.scrollTop = list.scrollHeight; list.querySelector<HTMLInputElement>(".stake-row:last-child input")?.focus({ preventScroll: true }); } });
  };
  const fit = () => {
    const sorted = inOrder(rows);
    onChange(sorted);
    onFit(sorted.map(r => [parsed(r.sta), parsed(r.elev)]) as [number, number][]);
  };
  return <section className="stake-table" data-testid="stake-table" aria-label="Sửa bảng cọc">
    <h4>Sửa bảng cọc</h4>
    <p className="muted">So từng số với bản vẽ rồi sửa chỗ sai. Cọc không có trên bản vẽ thì bấm × để bỏ, cọc còn thiếu (hay gặp ở hai đầu tuyến) thì bấm Thêm cọc.</p>
    {missing > 0 && <div className="row tools"><span role="status">Còn <b>{missing} ô</b> trống hoặc không phải số.</span>
      <button type="button" className="s" onClick={() => next("input[aria-invalid=true]")}>Tới ô cần điền</button></div>}
    {doubts > 0 && <div className="row tools" data-testid="stake-doubts"><span role="status">Có <b>{doubts} chỗ</b> đáng ngờ. Chỗ không báo vẫn có thể sai.</span>
      <button type="button" className="s" onClick={() => next(".stake-hint button")}>Tới chỗ đáng ngờ</button></div>}
    <div className="stake-rows" ref={box}>
      <div className="stake-row head"><span>Cọc</span><span>Lý trình (m)</span><span>Cao độ (m)</span><span/></div>
      {rows.map((_, i) => <Fragment key={i}>{hintsAt(i, true)}<div className="stake-row"><span>{i + 1}</span>{field(i, "sta", "Lý trình")}{field(i, "elev", "Cao độ")}
        <button type="button" className="s" aria-label={`Bỏ cọc ${i + 1}`} disabled={rows.length <= 3} onClick={() => onChange(rows.filter((_, k) => k !== i))}>×</button></div>{hintsAt(i, false)}</Fragment>)}
    </div>
    <div className="row tools">
      <button type="button" className="p" disabled={busy || missing > 0} onClick={fit}>Tính lại trắc dọc</button>
      <button type="button" className="s" onClick={add}>Thêm cọc</button>
      {onClose && <button type="button" className="s" onClick={onClose}>Đóng bảng</button>}
    </div>
  </section>;
}
