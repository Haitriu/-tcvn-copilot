import { createContext, Fragment, useContext } from "react";
import { cellLabel } from "./errors";
import {
  addArm, armLabel, directionOf, DIRECTIONS, MAX_ARMS, MAX_PHASES, moveLabel, removeArm,
  type Arm, type Form, type Movement, type ScalarKey, type Segment, type Side,
} from "./model";

interface Ctx { form: Form; bad: Map<string, string>; set: (form: Form, cell?: string) => void }
export const InputContext = createContext<Ctx | null>(null);

function Cell({ cell, value, onChange, text, width, placeholder }: { cell: string; value: string; onChange: (v: string) => void; text?: boolean; width?: number; placeholder?: string }) {
  const { form, bad } = useContext(InputContext)!;
  const problem = bad.get(cell);
  return <input type={text ? "text" : "number"} step="any" maxLength={text ? 100 : undefined} data-cell={cell} aria-label={cellLabel(form, cell)} aria-invalid={problem ? true : undefined}
    title={problem} style={width ? { width } : undefined} placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} />;
}

function Scalar({ k, unit, text, hint }: { k: ScalarKey; unit?: string; text?: boolean; hint?: string }) {
  const { form, set } = useContext(InputContext)!;
  return <label title={hint}>{cellLabel(form, k)}{unit && ` (${unit})`}<Cell cell={k} text={text} value={form[k]} onChange={(v) => set({ ...form, [k]: v }, k)} /></label>;
}

const SEGMENT_FIELDS = ["lanes", "length", "speed", "capacity"] as const;

export function InputTables() {
  const { form, bad, set } = useContext(InputContext)!;
  const setArm = (i: number, patch: Partial<Arm>, cell?: string) => set({ ...form, arms: form.arms.map((a, j) => (j === i ? { ...a, ...patch } : a)) }, cell);
  const setMove = (i: number, patch: Partial<Movement>, cell?: string) => set({ ...form, movements: form.movements.map((m, j) => (j === i ? { ...m, ...patch } : m)) }, cell);
  const setSegment = (i: number, side: Side, k: keyof Segment, v: string) => setArm(i, { [side]: { ...form.arms[i][side], [k]: v } }, `seg.${i}.${side}.${k}`);
  const first = form.arms[0].in;
  const copyFirst = () => {
    const fill = (s: Segment): Segment => ({ ...s, lanes: s.lanes || first.lanes, length: s.length || first.length, speed: s.speed || first.speed, capacity: s.capacity || first.capacity });
    set({ ...form, arms: form.arms.map((a) => ({ ...a, in: fill(a.in), out: fill(a.out) })) });
  };
  const bridges = form.movements.flatMap((m, i) => (m.on && m.bridge ? [i] : []));

  return <>
    <section className="card" aria-label="Thông số chung">
      <h2>1. Thông số chung</h2>
      <div className="traffic-fields">
        <Scalar k="revision" text /><Scalar k="name" text />
        <Scalar k="phf" unit="từ 0 đến 1" hint="Lưu lượng tính toán = lưu lượng giờ chia PHF" /><Scalar k="period" unit="giờ, để trống thì giả định 1 giờ" hint="T trong công thức độ trễ HCM 2000. Khi v/c gần hoặc trên 1, độ trễ phụ thuộc mạnh vào T" />
        <Scalar k="alpha" unit="hàm BPR" /><Scalar k="beta" unit="hàm BPR" />
      </div>
      <label>Ghi chú, nguồn số liệu
        <textarea rows={2} maxLength={1900} value={form.note} placeholder="Ví dụ: ngày đếm xe, tài liệu lấy dòng bão hòa, PHF, α, β" onChange={(e) => set({ ...form, note: e.target.value })} /></label>
    </section>

    <section className="card" aria-label="Các nhánh">
      <div className="traffic-title"><h2>2. Các nhánh và đoạn đường</h2>
        <button className="s" disabled={SEGMENT_FIELDS.every((k) => !first[k])} onClick={copyFirst} title="Chỉ điền vào ô còn trống">Chép dòng đầu vào ô trống</button>
        <button className="s" disabled={form.arms.length >= MAX_ARMS} onClick={() => set(addArm(form))}>Thêm nhánh</button></div>
      <table className="traffic-table"><thead><tr><th>Nhánh</th><th>Chiều</th><th>Số làn <small>(tham khảo)</small></th><th>Dài <small>m</small></th><th>Tốc độ tự do <small>km/h</small></th><th>Năng lực <small>xe/giờ</small></th></tr></thead>
        <tbody>{form.arms.map((a, i) => <Fragment key={a.key}>{(["in", "out"] as const).map((side) => <tr key={side} className={side === "out" ? "traffic-last" : ""}>
          {side === "in" && <td rowSpan={2} className="traffic-arm">
            <Cell cell={`arm.${i}.id`} text value={armLabel(a.id)} onChange={(id) => setArm(i, { id }, `arm.${i}.id`)} />
            <div><select aria-label={`Hướng của ${armLabel(a.id)} trên hình`} value={directionOf(a)} onChange={(e) => { const [, x, y] = DIRECTIONS[+e.target.value]; setArm(i, { x, y }); }}>
              {directionOf(a) < 0 && <option value={-1}>Hướng?</option>}{DIRECTIONS.map(([name], d) => <option key={name} value={d}>{name}</option>)}</select>
            <button className="s" disabled={form.arms.length <= 2} aria-label={`Bỏ ${armLabel(a.id)}`} onClick={() => set(removeArm(form, a.key))}>Bỏ</button></div></td>}
          <td className="traffic-side-name">{side === "in" ? "vào nút" : "ra khỏi nút"}</td>
          {SEGMENT_FIELDS.map((k) => <td key={k}><Cell cell={`seg.${i}.${side}.${k}`} value={a[side][k]} onChange={(v) => setSegment(i, side, k, v)} /></td>)}
        </tr>)}</Fragment>)}</tbody></table>
    </section>

    <section className="card" aria-label="Các hướng đi">
      <h2>3. Hướng đi qua nút</h2>
      <p className="muted">Lưu lượng là xe/giờ hoặc xe quy đổi/giờ, dùng cùng đơn vị với dòng bão hòa và năng lực. Bỏ dấu ở cột “Có” nếu cấm hoặc không có hướng đó.</p>
      <table className="traffic-table"><thead><tr><th>Có</th><th>Từ → đến</th><th>Lưu lượng <small>xe/giờ</small></th><th>Dòng bão hòa <small>xe/giờ xanh</small></th>
        {form.phases.map((p, j) => <th key={p.key} className="traffic-tick" title={p.id}>P{j + 1}</th>)}<th className="traffic-tick">Lên cầu</th></tr></thead>
        <tbody>{form.movements.map((m, i) => {
          const name = moveLabel(form, m), last = form.movements[i + 1]?.from !== m.from;
          return <tr key={`${m.from}-${m.to}`} className={`${last ? "traffic-last" : ""} ${m.on ? "" : "traffic-off"}`}>
            <td className="traffic-tick"><input type="checkbox" aria-label={`Có hướng ${name}`} checked={m.on} onChange={(e) => setMove(i, { on: e.target.checked })} /></td>
            <td>{name}</td>
            {m.on ? <>
              <td><Cell cell={`mv.${i}.volume`} value={m.volume} onChange={(volume) => setMove(i, { volume }, `mv.${i}.volume`)} /></td>
              <td><Cell cell={`mv.${i}.saturation`} value={m.saturation} onChange={(saturation) => setMove(i, { saturation }, `mv.${i}.saturation`)} /></td>
              {form.phases.map((p, j) => <td key={p.key} className={`traffic-tick ${bad.has(`mv.${i}.phases`) ? "traffic-bad" : ""}`}>
                <input type="checkbox" data-cell={j ? undefined : `mv.${i}.phases`} aria-label={`${name}: pha ${j + 1}`} checked={m.phases.includes(p.key)}
                  onChange={(e) => setMove(i, { phases: e.target.checked ? [...m.phases, p.key] : m.phases.filter((k) => k !== p.key) }, `mv.${i}.phases`)} /></td>)}
              <td className={`traffic-tick ${bad.has("ops") ? "traffic-bad" : ""}`}><input type="checkbox" aria-label={`${name}: đưa lên cầu vượt`} checked={m.bridge} onChange={(e) => setMove(i, { bridge: e.target.checked }, "ops")} /></td>
            </> : <td colSpan={form.phases.length + 3} className="muted">không có hướng này</td>}
          </tr>;
        })}</tbody></table>
    </section>

    <section className="card" aria-label="Đèn tín hiệu">
      <div className="traffic-title"><h2>4. Đèn tín hiệu</h2>
        <button className="s" disabled={form.phases.length >= MAX_PHASES} onClick={() => {
          const key = Math.max(...form.phases.map((p) => p.key)) + 1;
          let n = form.phases.length + 1; while (form.phases.some((p) => p.id === `Pha ${n}`)) n += 1;
          set({ ...form, phases: [...form.phases, { key, id: `Pha ${n}` }] });
        }}>Thêm pha</button></div>
      <div className="traffic-fields"><Scalar k="lost" unit="giây" /><Scalar k="cycle" unit="giây, để trống thì tính theo Webster" /><Scalar k="min" unit="giây" /><Scalar k="max" unit="giây" /></div>
      <div className="traffic-phases">{form.phases.map((p, j) => <span key={p.key}>P{j + 1}
        <Cell cell={`phase.${j}`} text width={150} value={p.id} onChange={(id) => set({ ...form, phases: form.phases.map((q) => (q === p ? { ...q, id } : q)) }, `phase.${j}`)} />
        <button className="s" disabled={form.phases.length <= 1} aria-label={`Bỏ pha ${j + 1}`} onClick={() => set({
          ...form, phases: form.phases.filter((q) => q !== p), movements: form.movements.map((m) => ({ ...m, phases: m.phases.filter((k) => k !== p.key) })),
        })}>Bỏ</button></span>)}</div>
    </section>

    <section className="card" aria-label="Cầu vượt">
      <h2>5. Cầu vượt</h2>
      {bridges.length === 0 ? <p className="muted">Chưa có hướng nào lên cầu. Đánh dấu ở cột “Lên cầu” của bảng 3.</p> :
        <table className="traffic-table"><thead><tr><th>Hướng lên cầu</th><th>Chiều dài <small>m</small></th><th>Tốc độ tự do <small>km/h</small></th><th>Năng lực <small>xe/giờ</small></th></tr></thead>
          <tbody>{bridges.map((i) => <tr key={i}><td>{moveLabel(form, form.movements[i])}</td>{(["length", "speed", "capacity"] as const).map((k) =>
            <td key={k}><Cell cell={`bridge.${i}.${k}`} value={form.movements[i][k]} onChange={(v) => setMove(i, { [k]: v }, `bridge.${i}.${k}`)} /></td>)}</tr>)}</tbody></table>}
    </section>

    <section className="card" aria-label="Phân bổ">
      <h2>6. Cách phân bổ</h2>
      <select aria-label="Cách phân bổ" value={form.method} onChange={(e) => set({ ...form, method: e.target.value as Form["method"] })}>
        <option value="fixed">Giữ nguyên hướng đi, không đổi đường</option><option value="user_equilibrium">Cân bằng người dùng (Frank–Wolfe)</option></select>
      {form.method === "user_equilibrium" && <>
        <p className="muted">Với một nút giao, mỗi cặp vào–ra chỉ có một đường nên hai cách cho cùng lưu lượng. Để trống ba ô dưới thì máy chủ dùng thiết lập số học sẵn có.</p>
        <div className="traffic-fields"><Scalar k="maxIter" /><Scalar k="gap" /><Scalar k="signalIter" /></div></>}
    </section>
  </>;
}
