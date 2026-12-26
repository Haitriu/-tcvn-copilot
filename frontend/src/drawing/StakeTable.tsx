import { useRef } from "react";
import type { Stake } from "./api";

export type StakeRow = { sta: string; elev: string; added?: boolean };

const shown = (v: number | null) => v === null ? "" : String(Math.round(v * 1000) / 1000).replace(".", ",");
const parsed = (text: string) => /^\s*-?\d+([.,]\d+)?\s*$/.test(text) ? Number(text.replace(",", ".")) : null;
export const stakeRows = (stakes: Stake[]): StakeRow[] => stakes.map(([sta, elev]) => ({ sta: shown(sta), elev: shown(elev) }));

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
  const set = (i: number, part: Partial<StakeRow>) => onChange(rows.map((r, k) => k === i ? { ...r, ...part } : r));
  const next = () => {
    const field = box.current?.querySelector<HTMLInputElement>("input[aria-invalid=true]");
    field?.scrollIntoView({ block: "center" });
    field?.focus({ preventScroll: true });
  };
  const field = (i: number, key: "sta" | "elev", label: string) =>
    <input inputMode="decimal" aria-label={`${label} cọc ${i + 1}`} aria-invalid={parsed(rows[i][key]) === null} value={rows[i][key]}
      onChange={e => set(i, { [key]: e.target.value })} />;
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
      <button type="button" className="s" onClick={next}>Tới ô cần điền</button></div>}
    <div className="stake-rows" ref={box}>
      <div className="stake-row head"><span>Cọc</span><span>Lý trình (m)</span><span>Cao độ (m)</span><span/></div>
      {rows.map((_, i) => <div className="stake-row" key={i}><span>{i + 1}</span>{field(i, "sta", "Lý trình")}{field(i, "elev", "Cao độ")}
        <button type="button" className="s" aria-label={`Bỏ cọc ${i + 1}`} disabled={rows.length <= 3} onClick={() => onChange(rows.filter((_, k) => k !== i))}>×</button></div>)}
    </div>
    <div className="row tools">
      <button type="button" className="p" disabled={busy || missing > 0} onClick={fit}>Tính lại trắc dọc</button>
      <button type="button" className="s" onClick={add}>Thêm cọc</button>
      {onClose && <button type="button" className="s" onClick={onClose}>Đóng bảng</button>}
    </div>
  </section>;
}
