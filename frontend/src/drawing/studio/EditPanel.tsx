import type { BridgeDeclaration, BridgeEnd, Foundation, GirderShape } from "../bridge";
import { Check, Choice, Group, Num } from "./Fields";
import { vn, type Piece } from "./model";
import { barrier, detail, foundation, shapeFor } from "./suggest";

export type Change = (key: string, edit: (form: BridgeDeclaration) => void) => void;
type Props = { form: BridgeDeclaration; piece: Piece | null; width: number; onChange: Change; onSelect: (id: string | null) => void };

const shapes = [["solid", "Khối đặc"], ["box", "Dầm hộp"], ["beams", "Dầm chữ I"]] as const;
const boxFields = [["bottom_width", "Rộng đáy hộp", .1], ["top_width", "Rộng hộp phía trên", .1], ["web", "Dày sườn", .05],
  ["top_slab", "Dày bản trên", .01], ["edge_slab", "Dày mép cánh", .01], ["bottom_slab", "Dày bản đáy", .01]] as const;
const beamFields = [["spacing", "Khoảng cách dầm", .05], ["slab", "Dày bản mặt", .01], ["web", "Dày sườn", .01], ["top_flange", "Rộng cánh trên", .05],
  ["top_thick", "Dày cánh trên", .01], ["bottom_flange", "Rộng cánh dưới", .05], ["bottom_thick", "Dày cánh dưới", .01]] as const;

function Span({ form, i, width, onChange, onSelect }: Props & { i: number }) {
  const span = form.spans[i];
  if (!span) return null;
  const shape = span.shape ?? null;
  const set = (key: string, edit: (s: BridgeDeclaration["spans"][number]) => void) => onChange(`span-${i}-${key}`, f => edit(f.spans[i]));
  const inner = <T,>(key: string, value: T) => set(key, s => { (s.shape as Record<string, unknown>)[key] = value; });
  return <>
    <Num label="Chiều dài nhịp" value={span.length} step={.5} onChange={v => set("length", s => { s.length = v; })}/>
    <Num label="Chiều cao dầm" value={span.deck_depth} step={.05} onChange={v => set("depth", s => { s.deck_depth = v; })}/>
    <Choice label="Hình dạng dầm" value={shape?.kind ?? "solid"} options={shapes} onChange={kind => set("kind", s => { s.shape = shapeFor(kind, width, s.deck_depth ?? 1.5); })}/>
    {shape && <Group title="Kích thước mặt cắt dầm">
      {shape.kind === "box" ? <>
        <Num label="Số khoang" unit="" step={1} min={1} value={shape.cells ?? 1} onChange={v => inner("cells", v)}/>
        {boxFields.map(([key, label, step]) => <Num key={key} label={label} step={step} value={shape[key]} onChange={v => inner(key, v)}/>)}
      </> : <>
        <Num label="Số dầm" unit="" step={1} min={1} value={shape.count} onChange={v => inner("count", v)}/>
        {beamFields.map(([key, label, step]) => <Num key={key} label={label} step={step} value={shape[key]} onChange={v => inner(key, v)}/>)}
      </>}
    </Group>}
    <div className="studio-actions">
      <button type="button" onClick={() => onChange("same-shape", f => { for (const s of f.spans) s.shape = structuredClone(shape) as GirderShape | null; })}>Dùng mặt cắt này cho mọi nhịp</button>
      <button type="button" onClick={() => onChange("add-span", f => { f.spans.splice(i + 1, 0, structuredClone(f.spans[i])); })}>Thêm nhịp sau nhịp này</button>
      <button type="button" disabled={form.spans.length < 2} onClick={() => { onSelect(null); onChange("drop-span", f => { f.spans.splice(i, 1); }); }}>Bỏ nhịp {i + 1}</button>
    </div>
  </>;
}

function Footing({ value, name, size, set }: { value: Foundation | null | undefined; name: string; size: [number, number]; set: (key: string, value: Foundation | null) => void }) {
  const put = (key: string, edit: (f: Foundation) => void) => { const f = structuredClone(value!); edit(f); set(name + key, f); };
  return <Group title="Bệ và cọc">
    <Check label={"Có bệ " + (name === "pier" ? "trụ" : "mố")} value={!!value} onChange={on => set(name + "-foundation", on ? foundation(...size) : null)}/>
    {value && <>
      <Num label="Bệ dọc tuyến" value={value.along} step={.2} onChange={v => put("along", f => { f.along = v; })}/>
      <Num label="Bệ ngang tuyến" value={value.across} step={.2} onChange={v => put("across", f => { f.across = v; })}/>
      <Num label="Dày bệ" value={value.depth} step={.1} onChange={v => put("depth", f => { f.depth = v; })}/>
      <Num label="Chôn sâu dưới nền" value={value.cover} step={.1} min={0} onChange={v => put("cover", f => { f.cover = v; })}/>
      <Check label="Có cọc" value={!!value.piles} onChange={on => put("piles", f => { f.piles = on ? foundation(value.along, value.across).piles : null; })}/>
      {value.piles && <>
        <Num label="Đường kính cọc" value={value.piles.diameter} step={.1} onChange={v => put("diameter", f => { f.piles!.diameter = v; })}/>
        <Num label="Chiều dài cọc" value={value.piles.length} step={1} onChange={v => put("plength", f => { f.piles!.length = v; })}/>
        <Num label="Khoảng cách cọc" value={value.piles.spacing} step={.1} onChange={v => put("pspacing", f => { f.piles!.spacing = v; })}/>
        <Num label="Số hàng dọc tuyến" unit="" value={value.piles.rows} step={1} min={1} onChange={v => put("rows", f => { f.piles!.rows = v; })}/>
        <Num label="Số cọc mỗi hàng" unit="" value={value.piles.columns} step={1} min={1} onChange={v => put("columns", f => { f.piles!.columns = v; })}/>
      </>}
    </>}
  </Group>;
}

function Pier({ form, onChange }: Props) {
  const pier = form.pier;
  if (!pier) return null;
  const set = (key: string, edit: (p: NonNullable<BridgeDeclaration["pier"]>) => void) => onChange("pier-" + key, f => edit(f.pier!));
  const wide = (pier.across ?? 1) + ((pier.columns ?? 1) - 1) * (pier.spacing ?? 0);
  return <>
    <p className="studio-hint">Mọi trụ dùng chung kích thước này.</p>
    <Choice label="Dạng cột" value={pier.round ? "round" : "square"} options={[["square", "Chữ nhật"], ["round", "Tròn"]]} onChange={v => set("round", p => { p.round = v === "round"; if (p.round) p.along = p.across; })}/>
    <Num label={pier.round ? "Đường kính cột" : "Cột ngang tuyến"} value={pier.across} step={.1} onChange={v => set("across", p => { p.across = v; if (p.round) p.along = v; })}/>
    {!pier.round && <Num label="Cột dọc tuyến" value={pier.along} step={.1} onChange={v => set("along", p => { p.along = v; })}/>}
    <Num label="Số cột mỗi trụ" unit="" step={1} min={1} value={pier.columns ?? 1} onChange={v => set("count", p => { p.columns = v; if (v > 1) p.spacing ??= Math.round((p.across ?? 1) * 20) / 10; })}/>
    {(pier.columns ?? 1) > 1 && <Num label="Khoảng cách tim cột" value={pier.spacing} step={.1} onChange={v => set("spacing", p => { p.spacing = v; })}/>}
    <Group title="Xà mũ">
      <Check label="Có xà mũ" value={!!pier.cap} onChange={on => set("cap", p => { p.cap = on ? { along: Math.round(((p.along ?? 1) + .4) * 10) / 10, across: Math.round((wide + 1) * 10) / 10, depth: 1.2 } : null; })}/>
      {pier.cap && <>
        <Num label="Xà mũ ngang tuyến" value={pier.cap.across} step={.1} onChange={v => set("cap-across", p => { p.cap!.across = v; })}/>
        <Num label="Xà mũ dọc tuyến" value={pier.cap.along} step={.1} onChange={v => set("cap-along", p => { p.cap!.along = v; })}/>
        <Num label="Cao xà mũ" value={pier.cap.depth} step={.1} onChange={v => set("cap-depth", p => { p.cap!.depth = v; })}/>
      </>}
    </Group>
    <Footing name="pier" size={[pier.along ?? 1, wide + 1]} value={pier.foundation} set={(key, v) => onChange(key, f => { f.pier!.foundation = v; })}/>
  </>;
}

function Whole({ form, width, onChange, onSelect, pieces }: Props & { pieces: Piece[] }) {
  const total = form.spans.reduce((t, s) => t + (s.length ?? 0), 0);
  const end = (key: "approach_start" | "approach_end", label: string) => <>
    <Check label={"Có cầu dẫn " + label} value={!!form[key]} onChange={on => onChange(key, f => { f[key] = on ? { type: "Tường chắn có cốt", length: 30 } : null; })}/>
    {form[key] && <Num label={"Dài cầu dẫn " + label} value={form[key]!.length} step={1} onChange={v => onChange(key + "-length", f => { (f[key] as BridgeEnd).length = v; })}/>}
  </>;
  const missing = form.spans.some(s => !s.shape) || !form.pier?.cap && form.spans.length > 1 || !form.barrier;
  return <>
    <p className="studio-hint">Chạm vào một bộ phận trên hình để sửa. Kéo chấm cam để dời mép nhịp.</p>
    <Num label="Lý trình đầu cầu" value={form.sta_from} step={1} signed onChange={v => onChange("sta", f => { f.sta_from = v; })}/>
    <Num label="Cao độ nền giả định" value={form.ground_m} step={.5} signed onChange={v => onChange("ground", f => { f.ground_m = v; })}/>
    <p className="studio-hint">{form.spans.length} nhịp, dài {vn(total)} m, mặt cầu rộng {vn(width)} m theo mặt cắt tuyến.</p>
    <div className="studio-chips">{pieces.filter(p => p.kind === "deck").map(p => <button key={p.id} type="button" onClick={() => onSelect(p.id)}>{p.label}</button>)}
      {(["pier", "abutment", "barrier"] as const).map(kind => { const p = pieces.find(q => q.kind === kind); return p && <button key={kind} type="button" onClick={() => onSelect(p.id)}>{{ pier: "Trụ", abutment: "Mố", barrier: "Lan can" }[kind]}</button>; })}</div>
    <Check label="Số liệu còn là số giả định" value={!!form.assumed} onChange={on => onChange("assumed", f => { f.assumed = on; })}/>
    {missing && <div className="studio-callout">
      <button type="button" className="p" onClick={() => onChange("suggest", f => { Object.assign(f, detail(f, width), { assumed: true }); })}>Gợi ý chi tiết còn thiếu</button>
      <p>Điền dầm hộp, xà mũ, bệ, cọc, lan can bằng số giả định để có hình. Đây không phải thiết kế.</p>
    </div>}
    <Group title="Trụ, mố và cầu dẫn" open={false}>
      <Check label="Có trụ giữa các nhịp" value={!!form.pier} onChange={on => onChange("has-pier", f => { f.pier = on ? { type: "Trụ đặc", along: 1.6, across: 4 } : null; })}/>
      <Check label="Có mố hai đầu" value={!!form.abutment} onChange={on => onChange("has-abutment", f => { f.abutment = on ? { type: "Mố chữ U", length: 3 } : null; })}/>
      {end("approach_start", "đầu")}{end("approach_end", "cuối")}
      <Check label="Có lan can" value={!!form.barrier} onChange={on => onChange("has-barrier", f => { f.barrier = on ? barrier() : null; })}/>
    </Group>
  </>;
}

export function EditPanel(props: Props & { pieces: Piece[] }) {
  const { form, piece, width, onChange, onSelect } = props;
  if (!piece) return <Whole {...props}/>;
  const kind = piece.owner || piece.kind;
  return <>
    <div className="studio-title"><button type="button" onClick={() => onSelect(null)} aria-label="Về toàn cầu">‹</button>
      <strong>{piece.label}</strong>{piece.volume_m3 > 0 && <span>{vn(piece.volume_m3, 1)} m³</span>}</div>
    {kind === "deck" ? <Span {...props} i={piece.index}/> : kind === "pier" ? <Pier {...props}/>
      : kind === "abutment" && form.abutment ? <>
        <p className="studio-hint">Hai mố dùng chung kích thước này. Bề ngang bằng mặt cầu.</p>
        <Num label="Dài mố dọc tuyến" value={form.abutment.length} step={.1} onChange={v => onChange("abutment", f => { f.abutment!.length = v; })}/>
        <Footing name="abutment" size={[form.abutment.length ?? 3, width - 2]} value={form.abutment.foundation} set={(key, v) => onChange(key, f => { f.abutment!.foundation = v; })}/>
      </> : kind === "barrier" && form.barrier ? <>
        <Num label="Cao gờ bê tông" value={form.barrier.height} step={.05} onChange={v => onChange("bar-h", f => { f.barrier!.height = v; })}/>
        <Num label="Rộng gờ" value={form.barrier.width} step={.05} onChange={v => onChange("bar-w", f => { f.barrier!.width = v; })}/>
        <Check label="Có tay vịn thép" value={!!form.barrier.rail} onChange={on => onChange("rail", f => { f.barrier!.rail = on ? barrier().rail : null; })}/>
        {form.barrier.rail && <>
          <Num label="Tay vịn cao thêm" value={form.barrier.rail.height} step={.05} onChange={v => onChange("rail-h", f => { f.barrier!.rail!.height = v; })}/>
          <Num label="Đường kính ống" value={form.barrier.rail.diameter} step={.01} onChange={v => onChange("rail-d", f => { f.barrier!.rail!.diameter = v; })}/>
          <Num label="Khoảng cách cột" value={form.barrier.rail.post_spacing} step={.1} onChange={v => onChange("rail-s", f => { f.barrier!.rail!.post_spacing = v; })}/>
        </>}
      </> : kind === "approach" ? (() => {
        const key = piece.index === 0 && form.approach_start ? "approach_start" as const : "approach_end" as const;
        return <><Num label="Dài cầu dẫn" value={form[key]?.length} step={1} onChange={v => onChange(key + "-length", f => { f[key]!.length = v; })}/>
          <p className="studio-hint">Cầu dẫn là đoạn đắp có tường chắn hai bên, rộng bằng mặt cầu.</p></>;
      })() : null}
  </>;
}
