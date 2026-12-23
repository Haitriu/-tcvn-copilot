import { useEffect, useRef, useState } from "react";
import { request } from "../api";
import type { BridgeFile } from "./bridge";
import type { Pair, Picker } from "./PlacementPanel";

export type Obstacle = { id:string; footprint:Pair[]; z_min:number|null; z_max:number|null };
type Preset = { id:string; label:string; value_m:number; source:string; verified_by:string|null };
type Outcome = "intersects" | "insufficient_data" | "no_intersection";
export type ClearanceFinding = {
  part_id:string; obstruction_id:string; kind:"user"|"building"|"road"; label:string; geometric_result:Outcome;
  plan_overlap_m2:number; vertical_overlap_m:number|null; overlap_m3:number|null; vertical_gap_m:number|null;
  below_required:boolean|null; lonlat:Pair; notes:string[];
};
type Report = {
  findings:ClearanceFinding[]; counts:Record<Outcome,number>; checked:Record<string,number>;
  warnings:string[]; required_clearance:{value_m:number;source:string}|null; disclaimer:string; saved:boolean;
};

const outcomes: Record<Outcome,string> = {
  intersects:"Giao nhau", insufficient_data:"Thiếu dữ liệu", no_intersection:"Không giao",
};
const kinds = { user:"Vật cản tự khai", building:"Nhà", road:"Tim đường" };
const metres = (value:number|null, unit:string) => value === null ? "Chưa đo được" : value.toFixed(2) + " " + unit;

function optional(value:string, name:string) {
  if (!value.trim()) return null;
  if (!Number.isFinite(Number(value))) throw Error(name + " phải là số.");
  return Number(value);
}

export function ClearancePanel({id, active, placed, onPicker, onObstacles, onFindings, onFocus}: {
  id:string; active:boolean; placed:BridgeFile|null; onPicker:(picker:Picker|null)=>void; onObstacles:(items:Obstacle[])=>void;
  onFindings:(items:ClearanceFinding[])=>void; onFocus:(point:Pair)=>void;
}) {
  const [items,setItems] = useState<Obstacle[]>([]);
  const [draft,setDraft] = useState<Pair[]|null>(null);
  const [low,setLow] = useState("");
  const [high,setHigh] = useState("");
  const [useSite,setUseSite] = useState(true);
  const [ground,setGround] = useState("");
  const [required,setRequired] = useState("");
  const [source,setSource] = useState("");
  const [presets,setPresets] = useState<Preset[]>([]);
  const [report,setReport] = useState<Report>();
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [serial,setSerial] = useState(1);
  const call = useRef<AbortController>();
  useEffect(()=>()=>call.current?.abort(),[]);
  // Không tải được thì vẫn tự nhập được khoảng hở, nên không báo lỗi.
  useEffect(()=>{ request<Preset[]>("/drawing/clearance-presets").then(setPresets).catch(()=>{}); },[]);

  useEffect(()=>{ if (!active) { setDraft(null); onPicker(null); } },[active,onPicker]);
  // Đặt lại cầu thì kết quả cũ không còn đúng.
  useEffect(()=>{ call.current?.abort(); setBusy(false); setReport(undefined); onFindings([]); },[placed,onFindings]);
  // Trụ, mố chỉ được kiểm khi có cao độ nền, nên lấy sẵn giá trị đã dùng để dựng cầu.
  useEffect(()=>{ if (placed?.ground !== undefined) setGround(String(placed.ground)); },[placed]);

  function stale() { call.current?.abort(); setBusy(false); setReport(undefined); onFindings([]); }
  function choose(preset?:Preset) {
    setRequired(preset ? String(preset.value_m) : "");
    setSource(preset ? preset.source+(preset.verified_by ? "" : " (chưa có kỹ sư duyệt)") : ""); stale();
  }
  function replace(next:Obstacle[]) { setItems(next); onObstacles(next); stale(); }
  function draw() {
    setError(""); setDraft([]);
    onPicker(point=>setDraft(points=>points && [...points,point]));
  }
  function stopDrawing() { setDraft(null); onPicker(null); }
  function finish() {
    if (!draft || draft.length < 3) return;
    try {
      const z_min = optional(low,"Cao độ đáy"), z_max = optional(high,"Cao độ đỉnh");
      if ((z_min===null) !== (z_max===null)) throw Error("Nhập cả hai cao độ, hoặc để trống cả hai nếu chưa biết.");
      if (z_min!==null && z_max!==null && z_min>=z_max) throw Error("Cao độ đáy phải thấp hơn cao độ đỉnh.");
      replace([...items,{id:"Vật cản "+serial,footprint:draft,z_min,z_max}]);
      setSerial(serial+1); setError(""); stopDrawing();
    } catch(e) { setError((e as Error).message); }
  }

  async function check() {
    stale();
    const controller = new AbortController();
    call.current = controller;
    setBusy(true); setError("");
    try {
      const value = optional(required,"Khoảng hở yêu cầu");
      if (value!==null && source.trim().length<3) throw Error("Ghi nguồn của khoảng hở yêu cầu, ví dụ số hiệu nhiệm vụ thiết kế.");
      const body = JSON.stringify({obstructions:items,use_site:useSite,ground_m:optional(ground,"Cao độ nền"),
        required_clearance:value===null?null:{value_m:value,source:source.trim()}});
      const data = await request<Report>("/drawing/projects/"+encodeURIComponent(id)+"/clearance",{method:"POST",body,signal:controller.signal});
      if (controller.signal.aborted) return;
      setReport(data); onFindings(data.findings);
    } catch(e) {
      if (!controller.signal.aborted) setError(e instanceof TypeError ? "Không kết nối được máy chủ." : (e as Error).message);
    } finally { if (!controller.signal.aborted) setBusy(false); }
  }

  return <div className="placement-panel clearance-panel">
    <h3>Kiểm giao cắt với hiện trạng</h3>
    <p>So cầu đã đặt với nhà, tim đường trong gói hiện trạng và vật cản bạn khai. Cao độ dùng cùng mốc với bản thiết kế.</p>
    <fieldset disabled={busy}>
      <label className="check"><span><input type="checkbox" checked={useSite} onChange={e=>{setUseSite(e.target.checked);stale();}}/> Dùng gói hiện trạng</span></label>
      <label>Cao độ nền giả định (m) <input type="number" step="any" value={ground} onChange={e=>{setGround(e.target.value);stale();}}/></label>
      {presets.length>0 && <label>Lấy tĩnh không theo quy chuẩn <select data-testid="clearance-preset"
        value={presets.find(p=>required===String(p.value_m) && source.startsWith(p.source))?.id ?? ""}
        onChange={e=>choose(presets.find(p=>p.id===e.target.value))}>
        <option value="">Không lấy, tự nhập</option>
        {presets.map(p=><option key={p.id} value={p.id}>{p.label}: {p.value_m} m</option>)}</select></label>}
      <label>Khoảng hở yêu cầu (m) <input type="number" step="any" min="0" value={required} onChange={e=>{setRequired(e.target.value);stale();}}/></label>
      <label>Nguồn của yêu cầu <input value={source} maxLength={500} onChange={e=>{setSource(e.target.value);stale();}}/></label>
    </fieldset>
    <fieldset disabled={busy}>
      <label>Cao độ đáy vật cản (m) <input type="number" step="any" value={low} onChange={e=>setLow(e.target.value)}/></label>
      <label>Cao độ đỉnh vật cản (m) <input type="number" step="any" value={high} onChange={e=>setHigh(e.target.value)}/></label>
      {draft===null ? <button type="button" className="s" onClick={draw}>Vẽ vật cản trên bản đồ</button> : <>
        <button type="button" className="p" disabled={draft.length<3} onClick={finish}>Khép vật cản ({draft.length} điểm)</button>
        <button type="button" className="s" onClick={stopDrawing}>Hủy vẽ</button></>}
      <button type="button" className="p" disabled={draft!==null} onClick={()=>void check()}>{busy?"Đang kiểm…":"Kiểm giao cắt"}</button>
    </fieldset>
    {items.length>0 && <ul>{items.map(o=><li key={o.id}>{o.id}: {o.z_min===null?"chưa biết cao độ":"từ "+o.z_min+" m đến "+o.z_max+" m"}{" "}
      <button type="button" className="s" disabled={busy} onClick={()=>replace(items.filter(x=>x.id!==o.id))}>Xóa {o.id}</button></li>)}</ul>}
    {error && <p className="msg warning" role="alert">{error}</p>}
    {report && <div data-testid="clearance-report">
      <p role="status"><strong>{report.counts.intersects} giao nhau, {report.counts.insufficient_data} thiếu dữ liệu, {report.counts.no_intersection} không giao.</strong>{" "}
        Đã xét {report.checked.building} nhà, {report.checked.road} đường và {report.checked.user} vật cản tự khai gần cầu.</p>
      <p className="msg info">{report.disclaimer}</p>
      <p>{report.saved ? "Kết quả này đã được ghi lại và sẽ có trong báo cáo." : "Tài khoản chỉ xem, nên kết quả không được ghi vào báo cáo."}</p>
      {report.warnings.map(w=><p key={w} className="msg warning">{w}</p>)}
      {report.findings.length>0 && <div className="clearance-table"><table>
        <thead><tr><th>Đối tượng</th><th>Bộ phận cầu</th><th>Kết quả</th><th>Khoảng hở đứng</th><th>Thể tích giao</th>
          {report.required_clearance && <th>So với {report.required_clearance.value_m} m ({report.required_clearance.source})</th>}</tr></thead>
        <tbody>{report.findings.map((f,i)=><tr key={i} data-result={f.geometric_result} title={f.notes.join("\n")}>
          <td><button type="button" className="s" onClick={()=>onFocus(f.lonlat)}>{f.label}</button><small>{kinds[f.kind]}</small></td>
          <td>{f.part_id}</td><td>{outcomes[f.geometric_result]}</td>
          <td>{metres(f.vertical_gap_m,"m")}</td><td>{metres(f.overlap_m3,"m³")}</td>
          {report.required_clearance && <td>{f.below_required===null?"Chưa so được":f.below_required?"Thấp hơn yêu cầu đã nhập":"Không thấp hơn"}</td>}
        </tr>)}</tbody></table></div>}
      {!report.findings.length && <p>Không có đối tượng đã xét nào nằm dưới hoặc trên mặt bằng cầu.</p>}
    </div>}
  </div>;
}
