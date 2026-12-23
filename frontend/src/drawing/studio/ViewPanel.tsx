import { useState } from "react";
import { Check, Choice, Group } from "./Fields";
import { vn, type Piece, type StudioModel, type XYZ } from "./model";
import type { Cut } from "./stage";

export type ViewState = { hidden: Set<string>; xray: boolean; explode: number; ground: "map" | "plain" | "clear"; cut: Cut | null; measuring: boolean };

const kinds: [string, string][] = [["deck", "Nhịp"], ["pier", "Trụ"], ["abutment", "Mố"], ["approach", "Cầu dẫn"], ["barrier", "Lan can"], ["footing", "Bệ"], ["pile", "Cọc"]];
const layerNames = { mat_duong: "Mặt đường", le: "Lề", dai_phan_cach: "Dải phân cách", vach: "Vạch kẻ" };

function CutTools({ model, cut, onCut }: { model: StudioModel; cut: Cut | null; onCut: (cut: Cut | null) => void }) {
  const { joints, pieces, path } = model, first = joints[0].sta, last = joints[joints.length - 1].sta;
  const half = Math.max(...model.width), zs = path.map(p => p.at[2]), low = (model.ground ?? Math.min(...zs) - 10) - (pieces.some(p => p.kind === "pile") ? 30 : 0);
  const range = { across: [first, last, .25], along: [-half, half, .05], level: [low, Math.max(...zs) + 1.5, .05] } as const;
  const start = { across: (first + last) / 2, along: 0, level: joints[Math.floor(joints.length / 2)].at[2] - .8 };
  const [min, max, step] = cut ? range[cut.axis] : [0, 1, 1];
  return <Group title="Cắt để xem bên trong">
    <Choice label="Hướng cắt" value={cut?.axis ?? "none"} options={[["none", "Không"], ["across", "Ngang"], ["along", "Dọc"], ["level", "Bằng"]]}
      onChange={axis => onCut(axis === "none" ? null : { axis, at: start[axis], flip: false })}/>
    {cut && <>
      <label className="studio-range">{{ across: "Lý trình", along: "Cách tim tuyến", level: "Cao độ" }[cut.axis]} <output>{vn(cut.at + (cut.axis === "level" ? model.origin[2] : 0))} m</output>
        <input type="range" min={min} max={max} step={step} value={cut.at} onChange={e => onCut({ ...cut, at: Number(e.target.value) })}/></label>
      <button type="button" onClick={() => onCut({ ...cut, flip: !cut.flip })}>Xem nửa bên kia</button>
    </>}
  </Group>;
}

export function ViewPanel({ model, view, points, selected, onView, onSelect }: {
  model: StudioModel; view: ViewState; points: XYZ[]; selected: string | null;
  onView: (next: Partial<ViewState>) => void; onSelect: (id: string | null) => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const all = [...model.pieces.map(p => p.id), ...model.layers.map(l => "layer/" + l.name)];
  const toggle = (ids: string[]) => {
    const next = new Set(view.hidden), show = ids.every(id => next.has(id));
    ids.forEach(id => show ? next.delete(id) : next.add(id));
    onView({ hidden: next });
  };
  const only = (ids: string[]) => onView({ hidden: new Set(all.filter(id => !ids.includes(id))) });
  const row = (label: string, ids: string[], name?: string, pieces?: Piece[]) => <li key={label}>
    <div>
      <button type="button" className="eye" aria-pressed={!ids.every(id => view.hidden.has(id))} aria-label={"Hiện hoặc ẩn " + label} onClick={() => toggle(ids)}>{ids.every(id => view.hidden.has(id)) ? "○" : "●"}</button>
      <button type="button" className={"name" + (ids.length === 1 && ids[0] === selected ? " on" : "")} aria-expanded={pieces ? open === name : undefined}
        onClick={() => pieces ? setOpen(open === name ? null : name!) : onSelect(ids[0])}>{label}{pieces && <small>{pieces.length}</small>}</button>
      <button type="button" onClick={() => only(ids)} aria-label={"Chỉ xem " + label}>Riêng</button>
    </div>
    {pieces && open === name && <ul>{pieces.map(p => row(p.label, [p.id]))}</ul>}
  </li>;
  const [a, b] = points;
  return <>
    <Group title="Đo khoảng cách">
      <Check label="Bật thước đo" value={view.measuring} onChange={measuring => onView({ measuring })}/>
      {view.measuring && <p className="studio-hint" role="status" data-testid="studio-measure">{!b ? a ? "Chạm điểm thứ hai." : "Chạm hai điểm trên cầu. Thước tự bắt vào góc gần nhất."
        : `Dài ${vn(Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]), 3)} m · ngang ${vn(Math.hypot(b[0] - a[0], b[1] - a[1]), 3)} m · chênh cao ${vn(Math.abs(b[2] - a[2]), 3)} m`}</p>}
    </Group>
    <CutTools model={model} cut={view.cut} onCut={cut => onView({ cut })}/>
    <Group title="Cách hiển thị">
      <label className="studio-range">Tách rời các bộ phận <output>{Math.round(view.explode * 100)}%</output>
        <input type="range" min={0} max={1} step={.02} value={view.explode} onChange={e => onView({ explode: Number(e.target.value) })}/></label>
      <Check label="Nhìn xuyên" value={view.xray} onChange={xray => onView({ xray })}/>
      <Choice label="Mặt đất" value={view.ground} options={[["map", "Bản đồ"], ["plain", "Nền trơn"], ["clear", "Thấy móng"]]} onChange={ground => onView({ ground })}/>
    </Group>
    <Group title="Bộ phận">
      {view.hidden.size > 0 && <button type="button" onClick={() => onView({ hidden: new Set() })}>Hiện lại tất cả</button>}
      <ul className="studio-tree">
        {kinds.map(([kind, label]) => { const pieces = model.pieces.filter(p => p.kind === kind); return pieces.length ? row(label, pieces.map(p => p.id), kind, pieces) : null; })}
        {row("Mặt đường và vạch", model.layers.map(l => "layer/" + l.name))}
      </ul>
      <p className="studio-hint">{model.layers.map(l => layerNames[l.name]).join(", ")} vẽ theo mặt cắt tuyến. Vạch kẻ chỉ để dễ nhìn.</p>
    </Group>
  </>;
}
