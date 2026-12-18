import { useEffect, useMemo, useRef, useState } from "react";
import { request, requestResponse } from "../api";

export type Pair = [number, number];
export type BridgeFile = { blob: Blob; lon: number; lat: number; height: number; warnings: string };
type Method = "snap" | "two_anchors";
type Infra = { project?: { crs?: string }; structures?: {id: string; kind?: string}[] };
type Result = { residual_m: number; rotation_deg: number; anchor_lonlat: Pair; snapped?: { distance_m: number } | null };
export type Picker = (point: Pair) => void;

function pair(value: string, geographic = false): Pair {
  const [a, b, ...rest] = value.split(",").map(s => s.trim());
  const x = Number(a), y = Number(b);
  if (!a || !b || rest.length || !Number.isFinite(x) || !Number.isFinite(y)
      || (geographic && (Math.abs(x) > 180 || Math.abs(y) > 90))) {
    throw Error(geographic ? "Nhập đúng kinh độ, vĩ độ WGS84." : "Nhập đúng tọa độ Đông, Bắc (m).");
  }
  return [x,y];
}

function number(value: string) {
  if (!value.trim() || !Number.isFinite(Number(value))) throw Error("Nhập góc và cao độ bằng số hữu hạn.");
  return Number(value);
}

function errorText(error: unknown) {
  if (!(error instanceof Error) || error instanceof TypeError) return "Không kết nối được máy chủ.";
  return error.message.startsWith("[") ? "Dữ liệu chưa đúng định dạng API. Kiểm tra tệp JSON hoặc các tọa độ." : error.message;
}

export function PlacementPanel({id, onPicker, onAnchor, onBridge}: {
  id:string; onPicker:(picker:Picker|null)=>void; onAnchor:(point:Pair|null)=>void;
  onBridge:(file:BridgeFile|null)=>void;
}) {
  const base = "/drawing/projects/" + encodeURIComponent(id);
  const [open,setOpen] = useState(false);
  const [model,setModel] = useState<Infra>();
  const [bridge,setBridge] = useState("");
  const [method,setMethod] = useState<Method>("two_anchors");
  const [crs,setCrs] = useState("");
  const [local1,setLocal1] = useState("");
  const [local2,setLocal2] = useState("");
  const [world1,setWorld1] = useState("");
  const [world2,setWorld2] = useState("");
  const [road,setRoad] = useState("");
  const [bearing,setBearing] = useState("0");
  const [orientation,setOrientation] = useState("perpendicular");
  const [rotate,setRotate] = useState("0");
  const [lift,setLift] = useState("0");
  const [ground,setGround] = useState("");
  const [preview,setPreview] = useState(0);
  const [outcome,setOutcome] = useState<{key:string; value:Result}>();
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  const [saved,setSaved] = useState("");
  const [picking,setPicking] = useState("");
  const modelLoad = useRef<AbortController>();
  const write = useRef<AbortController>();
  useEffect(()=>()=>write.current?.abort(),[]);

  function useModel(data: Infra) {
    setModel(data);
    const reference = data.project?.crs;
    if (reference) setCrs(reference);
  }

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    modelLoad.current = controller;
    void request<Infra>(base+"/infra", {signal:controller.signal}).then(data => {
      if (!controller.signal.aborted) useModel(data);
    }).catch(() => { /* Dự án mới có thể chưa có mô hình. */ });
    return () => controller.abort();
  }, [base, open]);

  const draft = useMemo(() => {
    try {
      if (!crs.trim()) throw Error("Nhập mã hệ tọa độ phẳng của mô hình thiết kế (m).");
      const common = {crs:crs.trim(), rotate_deg:number(rotate), lift_m:number(lift)};
      const local = pair(local1), world = pair(world1,true);
      if (method === "two_anchors") return {body:{...common,kind:method,local:[local,pair(local2)],world:[world,pair(world2,true)]}};
      const points = road.trim().split(/\r?\n/).filter(s=>s.trim()).map(s=>pair(s,true));
      if (points.length < 2) throw Error("Tim đường tham chiếu cần ít nhất hai điểm.");
      return {body:{...common,kind:method,local_point:local,local_bearing_deg:number(bearing),road:points,point:world,orientation}};
    } catch(e) { return {error:errorText(e)}; }
  }, [crs,rotate,lift,local1,local2,world1,world2,road,bearing,orientation,method]);
  const key = JSON.stringify(draft.body);
  const current = outcome?.key === key ? outcome?.value : undefined;
  useEffect(() => {
    if (!open || !preview) return;
    onAnchor(null);
    if (!key) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setError("");
      void request<Result>("/drawing/placement",{method:"POST",body:key,signal:controller.signal}).then(value => {
        if (!controller.signal.aborted) { setOutcome({key,value}); onAnchor(value.anchor_lonlat); }
      }).catch(e => {
        if (!controller.signal.aborted) { setOutcome(undefined); setError(errorText(e)); }
      });
    },220);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [key,open,preview,onAnchor]);

  async function upload(file: File) {
    modelLoad.current?.abort();
    const controller = new AbortController();
    write.current = controller;
    setBusy(true); setError(""); setSaved("");
    try {
      const text = await file.text();
      const data = JSON.parse(text) as Infra;
      await request(base+"/infra", {method:"PUT",body:text,signal:controller.signal});
      if (controller.signal.aborted) return;
      setBridge(""); useModel(data); onBridge(null); setPreview(0); setOutcome(undefined); onAnchor(null);
    } catch (e) { if (!controller.signal.aborted) setError(e instanceof SyntaxError ? "Tệp không phải JSON hợp lệ." : errorText(e)); }
    finally { if (!controller.signal.aborted) setBusy(false); }
  }

  async function save() {
    if (!current || !bridge || !key) return;
    const controller = new AbortController();
    write.current = controller;
    setBusy(true); setError(""); setSaved("");
    try {
      const query = ground.trim() ? "?ground_m=" + encodeURIComponent(number(ground)) : "";
      const position = await request<Result>(base+"/infra/placement",{method:"POST",body:key,signal:controller.signal});
      if (controller.signal.aborted) return;
      onAnchor(position.anchor_lonlat);
      onBridge(null);
      setSaved("Đã lưu vị trí. Đang tải cầu 3D…");
      const response = await requestResponse(base+"/structures/"+encodeURIComponent(bridge)+"/bridge.glb"+query,{cache:"no-store",signal:controller.signal});
      const [lon,lat,height] = ["Lon","Lat","Height"].map(k=>{
        const value = response.headers.get("X-Origin-"+k);
        if (!value?.trim() || !Number.isFinite(Number(value))) throw Error("Thiếu tọa độ gốc mô hình cầu.");
        return Number(value);
      });
      let warnings = response.headers.get("X-Build-Warnings") ?? "";
      try { warnings = decodeURIComponent(warnings); } catch { /* Hiện chuỗi gốc. */ }
      const blob = await response.blob();
      if (controller.signal.aborted) return;
      onBridge({blob,lon,lat,height,warnings});
      setSaved("Đã lưu vị trí cầu.");
    } catch(e) { if (!controller.signal.aborted) setError(errorText(e)); }
    finally { if (!controller.signal.aborted) setBusy(false); }
  }

  function pick(target: "1"|"2") {
    setPicking(target);
    onPicker(([lon,lat])=>{
      (target==="1"?setWorld1:setWorld2)(lon.toFixed(8)+","+lat.toFixed(8));
      setPicking(""); onPicker(null);
    });
  }

  return <details className="placement-panel" onToggle={e=>{
    setOpen(e.currentTarget.open);
    if (!e.currentTarget.open) { setPicking(""); onPicker(null); }
  }}>
    <summary>Đặt cầu lên bản đồ</summary>
    <p>Chọn điểm trên bản đồ bên dưới hoặc nhập tọa độ. Tải JSON mới sẽ thay bản thiết kế và xóa phép đặt cũ. Xem trước không lưu.</p>
    <fieldset disabled={busy}>
      <label>Mô hình hạ tầng JSON
        <input type="file" accept=".json,application/json" onChange={e=>{const file=e.target.files?.[0]; if(file) void upload(file); e.target.value="";}}/>
      </label>
      <label>Cầu cần hiển thị <select value={bridge} onChange={e=>setBridge(e.target.value)}>
        <option value="">Chọn cầu</option>
        {model?.structures?.filter(s=>s.kind==="bridge").map(s=><option key={s.id}>{s.id}</option>)}
      </select></label>
      <label>Phương pháp đặt <select value={method} onChange={e=>{setMethod(e.target.value as Method);setPreview(0);setOutcome(undefined);setError("");setPicking("");onPicker(null);onAnchor(null);}}>
        <option value="two_anchors">Hai điểm neo</option><option value="snap">Khớp tim đường</option>
      </select></label>
      <label>Hệ tọa độ thiết kế <input value={crs} readOnly={!!model?.project?.crs} placeholder="EPSG hoặc định nghĩa CRS" onChange={e=>setCrs(e.target.value)}/></label>
      <label>Điểm thiết kế 1 (Đông, Bắc) <input value={local1} onChange={e=>setLocal1(e.target.value)}/></label>
      <label>Điểm chọn trên bản đồ 1 <input value={world1} onChange={e=>setWorld1(e.target.value)}/></label>
      <button type="button" className="s" onClick={()=>pick("1")}>Bấm bản đồ chọn điểm 1</button>
      {method==="two_anchors"?<>
        <label>Điểm thiết kế 2 (Đông, Bắc) <input value={local2} onChange={e=>setLocal2(e.target.value)}/></label>
        <label>Điểm chọn trên bản đồ 2 <input value={world2} onChange={e=>setWorld2(e.target.value)}/></label>
        <button type="button" className="s" onClick={()=>pick("2")}>Bấm bản đồ chọn điểm 2</button>
      </>:<>
        <label>Tim đường tham chiếu <textarea rows={3} value={road} placeholder="Mỗi dòng: kinh độ, vĩ độ" onChange={e=>setRoad(e.target.value)}/></label>
        <label>Phương vị thiết kế (°) <input type="number" step="any" value={bearing} onChange={e=>setBearing(e.target.value)}/></label>
        <label>Hướng so với tim đường <select value={orientation} onChange={e=>setOrientation(e.target.value)}>
          <option value="perpendicular">Vuông góc</option><option value="parallel">Song song</option>
        </select></label>
      </>}
      <label>Xoay thêm (°) <input type="number" step="any" value={rotate} onChange={e=>setRotate(e.target.value)}/></label>
      <label>Nâng thêm (m) <input type="number" step="any" value={lift} onChange={e=>setLift(e.target.value)}/></label>
      <label>Cao độ nền giả định (m) <input type="number" step="any" value={ground} onChange={e=>setGround(e.target.value)}/></label>
      <button type="button" className="s" onClick={()=>{setError(draft.error??"");setPreview(n=>n+1);}}>Xem trước phép đặt</button>
      <button type="button" className="p" onClick={()=>void save()} disabled={!current||!bridge}>Lưu vị trí và xem cầu</button>
    </fieldset>
    {picking && <p role="status">Bấm bản đồ để chọn điểm {picking}. <button type="button" className="s" onClick={()=>{setPicking("");onPicker(null);}}>Hủy chọn</button></p>}
    {current && <p role="status">Sai số neo: {current.residual_m.toFixed(3)} m. Góc: {current.rotation_deg.toFixed(2)}°.
      {current.snapped && <> Khoảng cách tới tim đường: {current.snapped.distance_m.toFixed(2)} m.</>}</p>}
    {saved && <p role="status">{saved}</p>}
    {(preview && draft.error || error) && <p className="msg warning" role="alert">{preview && draft.error || error}</p>}
  </details>;
}
