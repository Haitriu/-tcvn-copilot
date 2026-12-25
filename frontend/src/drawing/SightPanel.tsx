import { useEffect, useRef, useState } from "react";
import { postJson } from "../api";
import type { Obstacle } from "./ClearancePanel";
import type { Pair } from "./PlacementPanel";

type Status = "met" | "short" | "may_be_short" | "insufficient_data";
type Stretch = { sta_from:number; sta_to:number; lonlat:Pair|null };
type Side = "left" | "right";
type Report = {
  speed_kmh:number; required_m:number|null; source:string|null; verified:boolean;
  profile:{ status:Status; reason:string; available_min_m:number|null; stretches:(Stretch & {direction:"forward"|"backward"; available_m:number})[] };
  plan:{ status:Status; reason:string; stretches:(Stretch & {side:Side; intrusion_m:number})[];
    hiding:(Stretch & {kind:"building"|"user"; label:string; side:Side; intrusion_m:number; certain:boolean})[]; clear_zones:(Stretch & {side:Side; beyond_edge_m:number})[] };
  notes:string[]; saved:boolean;
};
const labels: Record<Status,string> = { met:"Không bị che", short:"Bị che", may_be_short:"Có thể bị che", insufficient_data:"Chưa đủ dữ liệu" };
const sides = { left:"Bên trái", right:"Bên phải" };
const metres = (value:number) => value.toLocaleString("vi-VN",{maximumFractionDigits:1})+" m";
const range = (s:Stretch) => `${metres(s.sta_from)} đến ${metres(s.sta_to)}`;

function height(value:string, name:string, least:number) {
  const number = Number(value.trim().replace(",","."));
  if (!value.trim() || !Number.isFinite(number) || number < least || number > 5) throw Error(`${name} phải là số mét, không quá 5.`);
  return number;
}

/** Tầm nhìn dừng xe. Cao độ mắt và cao độ vật không có giá trị sẵn vì quy chuẩn không ghi. */
export function SightPanel({id, version, bridge, obstacles, onFocus}: { id:string; version:unknown; bridge:unknown; obstacles:Obstacle[]; onFocus:(point:Pair)=>void }) {
  const [eye,setEye] = useState("");
  const [target,setTarget] = useState("");
  const [source,setSource] = useState("");
  const [report,setReport] = useState<Report>();
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const turn = useRef(0);
  const stale = () => { turn.current++; setBusy(false); setReport(undefined); setError(""); };
  // Xử lý lại bản vẽ, sửa cầu hoặc vẽ thêm vật cản thì số đo cũ không còn đúng.
  useEffect(stale,[version,bridge,obstacles]);
  useEffect(()=>()=>{ turn.current++; },[]);

  async function measure() {
    stale();
    const mine = turn.current;
    try {
      const given = eye.trim() || target.trim()
        ? { eye_m:height(eye,"Cao độ mắt",0.01), object_m:height(target,"Cao độ vật",0), source:source.trim() } : null;
      if (given && given.source.length < 3) throw Error("Ghi nguồn của hai cao độ, ví dụ số hiệu tiêu chuẩn thiết kế.");
      setBusy(true);
      const data = await postJson<Report>(`/drawing/projects/${encodeURIComponent(id)}/sight`, {...given, obstructions:obstacles});
      if (mine === turn.current) setReport(data);
    } catch(e) {
      if (mine === turn.current) setError(e instanceof TypeError ? "Không kết nối được máy chủ." : (e as Error).message);
    } finally { if (mine === turn.current) setBusy(false); }
  }
  const spot = (s:Stretch) => s.lonlat ? <button type="button" className="s" onClick={()=>onFocus(s.lonlat!)}>{range(s)}</button> : range(s);

  return <section className="card placement-panel sight-panel" aria-labelledby="sight-heading">
    <h3 id="sight-heading">Tầm nhìn dừng xe</h3>
    <p>Đo người lái có thấy đủ xa để dừng xe không, trên trắc dọc và trên bình đồ. Quy chuẩn không ghi cao độ mắt và cao độ vật, nên bạn
      nhập theo tiêu chuẩn thiết kế của dự án. Để trống thì chỉ đo trên bình đồ.</p>
    <p>{obstacles.length ? `Sẽ xét ${obstacles.length} vật cản bạn đã vẽ.` : "Muốn xét nhà, tường hoặc hàng cây, hãy vẽ chúng ở thẻ Giao cắt trước khi đo."}</p>
    <fieldset disabled={busy}>
      <label>Cao độ mắt người lái (m) <input inputMode="decimal" value={eye} onChange={e=>{setEye(e.target.value);stale();}}/></label>
      <label>Cao độ vật cần thấy (m) <input inputMode="decimal" value={target} onChange={e=>{setTarget(e.target.value);stale();}}/></label>
      <label>Nguồn của hai cao độ <input value={source} maxLength={500} onChange={e=>{setSource(e.target.value);stale();}}/></label>
      <button type="button" className="p" onClick={()=>void measure()}>{busy?"Đang đo…":"Đo tầm nhìn"}</button>
    </fieldset>
    {error && <p className="msg warning" role="alert">{error}</p>}
    {report && <div data-testid="sight-report">
      {report.required_m!==null && <p role="status">Yêu cầu ở {report.speed_kmh} km/h: <strong>{metres(report.required_m)}</strong> ({report.source}
        {report.verified ? "" : ", chưa có kỹ sư duyệt"}).</p>}
      <p data-part="profile" data-status={report.profile.status}><strong>Trắc dọc: {labels[report.profile.status]}.</strong> {report.profile.reason}
        {report.profile.status==="short" && report.profile.available_min_m!==null && ` Chỗ ngắn nhất thấy được ${metres(report.profile.available_min_m)}.`}</p>
      {report.profile.stretches.length>0 && <div className="scroll"><table><caption>Vị trí người lái không thấy đủ xa</caption>
        <thead><tr><th>Lý trình</th><th>Chiều đi</th><th>Thấy được</th></tr></thead>
        <tbody>{report.profile.stretches.map((s,i)=><tr key={i}><td>{spot(s)}</td><td>{s.direction==="forward"?"Theo chiều tuyến":"Ngược chiều tuyến"}</td>
          <td>{metres(s.available_m)}</td></tr>)}</tbody></table></div>}
      <p data-part="plan" data-status={report.plan.status}><strong>Bình đồ: {labels[report.plan.status]}.</strong> {report.plan.reason}</p>
      {report.plan.stretches.length>0 && <div className="scroll"><table><caption>Lan can nằm trong phạm vi cần thông thoáng</caption>
        <thead><tr><th>Lý trình</th><th>Phía</th><th>Lấn vào</th></tr></thead>
        <tbody>{report.plan.stretches.map((s,i)=><tr key={i}><td>{spot(s)}</td><td>{sides[s.side]}</td><td>{metres(s.intrusion_m)}</td></tr>)}</tbody></table></div>}
      {report.plan.hiding.length>0 && <div className="scroll"><table><caption>Nhà và vật cản trong phạm vi cần thông thoáng</caption>
        <thead><tr><th>Lý trình</th><th>Đối tượng</th><th>Lấn vào</th><th>Kết quả</th></tr></thead>
        <tbody>{report.plan.hiding.map((s,i)=><tr key={i}><td>{spot(s)}</td><td>{s.label}, {sides[s.side].toLowerCase()}</td><td>{metres(s.intrusion_m)}</td>
          <td>{s.certain ? "Bị che" : "Có thể bị che"}</td></tr>)}</tbody></table></div>}
      {report.plan.clear_zones.length>0 && <div className="scroll"><table><caption>Phạm vi cần giữ thông thoáng ngoài mép đường</caption>
        <thead><tr><th>Lý trình</th><th>Phía</th><th>Rộng tới</th></tr></thead>
        <tbody>{report.plan.clear_zones.map((s,i)=><tr key={i}><td>{spot(s)}</td><td>{sides[s.side]}</td><td>{metres(s.beyond_edge_m)}</td></tr>)}</tbody></table></div>}
      <p>{report.saved ? "Kết quả này đã được ghi lại và sẽ có trong báo cáo." : "Tài khoản chỉ xem, nên kết quả không được ghi vào báo cáo."}</p>
      <ul className="muted">{report.notes.map(n=><li key={n}>{n}</li>)}</ul>
    </div>}
  </section>;
}
