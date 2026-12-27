import { useMemo, lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { createProject, saveSettings, type ProjectSettings, processProject, uploadFile, readPlan, hasRoutes, sendArea, sendSketch, saveDrawing, openReport, loadProject, type DxfCandidate, type DxfPlan, type Position, type RecentProject, type RuleMode } from "./api";
import { RuleCoverage, RuleModeSelect } from "./RuleCoverage";
import { RecentProjects } from "./RecentProjects";
import { MapViewer } from "./MapViewer";
import { PlacementPanel, type Pair, type Picker } from "./PlacementPanel";
import { BridgeForm } from "./BridgeForm";
import { BriefBuild, BriefForm, useBrief, type BriefPlan } from "./Brief";
import type { BridgeHandoff } from "../traffic/handoff";
import { deckWidth, detail } from "./studio/suggest";
import { postJson } from "../api";
import type { BridgeFile } from "./bridge";
import { CurveTable, curvedLine, curveError, parseCurves, routeLength, type CurveRow } from "./CurveTable";
import { parseProfile, ProfileTable, profileError, type ProfileRow } from "./ProfileTable";
import { leftLabel, OneWay, parseSide, RightSide, sideError, type Side } from "./RightSide";
import { parseSections, SectionChanges, sectionsError, type SectionRow } from "./SectionChanges";
import { ClearancePanel, type ClearanceFinding, type Obstacle } from "./ClearancePanel";
import { DxfPick, placeShape } from "./DxfPick";
import { ReviewSummary } from "./ReviewSummary";
import { LegalPanel } from "./LegalPanel";
import { VariantsPanel } from "./VariantsPanel";
import type { Pvi } from "./ProfileCompare";
import { newRoad, RoadFields, RoadNote, settingsOf, SettingsPanel } from "./ProjectSettings";
import { SupplementPanel } from "./SupplementPanel";
import { ViolationPanel } from "./ViolationPanel";
import { SightPanel } from "./SightPanel";
import {SiteMap} from "./SiteMap";
import {PdfPlan,submitPdf,type Flat,type PdfDraft} from "./PdfPlan";
import {Library} from "./Library";
import { buildSample, samples, type Sample } from "./samples";
import {SectionRead} from "./SectionRead";
import type {XY} from "./trace";
import "./drawing.css";

// Thư viện 3D của xưởng chỉ tải khi mở.
const Studio = lazy(() => import("./studio/Studio"));

const provinces: Record<string, string> = {
  "Hà Nam": "EPSG:5897", "Ninh Bình": "EPSG:5897", "Hà Nội": "EPSG:5897",
  "Bắc Giang": "EPSG:9214", "Đồng Nai": "EPSG:5899", "Long An": "EPSG:9210",
  "Bắc Ninh": "EPSG:9209", "Nghệ An": "EPSG:9208",
};

type Tab = "rules" | "legal" | "variants" | "place" | "clearance";
const tabs: [Tab, string][] = [["rules","Kiểm tiêu chuẩn"],["legal","Pháp lý"],["variants","Phương án"],["place","Đặt cầu"],["clearance","Giao cắt"]];

const dimFields=[["lanes","Số làn mỗi chiều",1],["lane_width","Bề rộng làn (m)",0.01],["shoulder_width","Lề mỗi bên (m)",0.01],
  ["median_width","Dải phân cách (m)",0.01],["crown_pct","Dốc ngang ra hai mép (%)",0.1],["z_start","Cao độ đầu (m)",0.01],["z_end","Cao độ cuối (m)",0.01]] as const;
type Dims=Record<(typeof dimFields)[number][0],string>;
const optionalDims=new Set<keyof Dims>(["shoulder_width","median_width","crown_pct"]);
const emptyDims:Dims={lanes:"2",lane_width:"3.5",shoulder_width:"",median_width:"",crown_pct:"",z_start:"",z_end:""};

/** WebP, HEIC và các dạng khác mà trình duyệt mở được thì đổi sang JPEG, vì máy chủ chỉ đọc PNG và JPEG. */
async function asJpeg(file: File) {
  try {
    const bitmap = await createImageBitmap(file), scale = Math.min(1, 4000 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale); canvas.height = Math.round(bitmap.height * scale);
    const pen = canvas.getContext("2d")!;
    pen.fillStyle = "white"; pen.fillRect(0, 0, canvas.width, canvas.height);
    pen.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    const blob = await new Promise<Blob | null>(done => canvas.toBlob(done, "image/jpeg", .95));
    return new File([blob!], file.name.replace(/\.[^.]*$/, "") + ".jpg", { type: "image/jpeg" });
  } catch { throw new Error("Không mở được ảnh này. Hãy lưu ảnh thành PNG hoặc JPEG rồi chọn lại."); }
}

export default function DrawingPage({ canWrite,userId,handoff,onHandoffDone }: { canWrite: boolean;userId:number;handoff:BridgeHandoff|null;onHandoffDone:()=>void }) {
  const [restored, setRestored] = useState(false);
  const [name, setName] = useState("");
  const [province, setProvince] = useState("Hà Nam");
  const [road, setRoad] = useState(newRoad);
  const [id, setId] = useState("");
  const [filename, setFilename] = useState("");
  const [ruleMode,setRuleMode] = useState<RuleMode>("demo");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [bridge,setBridge] = useState<BridgeFile|null>(null);
  const [anchor,setAnchor] = useState<Pair|null>(null);
  const [picker,setPicker] = useState<Picker|null>(null);
  const onPicker = useCallback((next:Picker|null)=>setPicker(()=>next), []);
  const [tab,setTab] = useState<Tab>("rules");
  const [preview,setPreview] = useState<Position[]|null>(null);
  const [houses,setHouses] = useState<Obstacle[]>([]);
  const [obstacles,setObstacles] = useState<Obstacle[]>([]);
  const marked = useMemo(()=>[...obstacles,...houses],[obstacles,houses]);
  const [findings,setFindings] = useState<ClearanceFinding[]>([]);
  useEffect(()=>{setBridge(null);setAnchor(null);onPicker(null);setObstacles([]);setFindings([]);setPreview(null);setTab("rules");},[id,onPicker]);
  const [result, setResult] = useState<Awaited<ReturnType<typeof processProject>>>();
  const [studio,setStudio] = useState(false);
  const [studioSaves,setStudioSaves] = useState(0);
  const hasProfile = !!result && result.drawing.model.typical_sections.length>0 && result.drawing.model.alignment.vertical.length>1;
  const [selection, setSelection] = useState<{ id?: string; at?: Pair }>({});
  const [mode,setMode]=useState<"file"|"map"|"pdf">("file");
  const [pdfFile,setPdfFile]=useState<File>();
  const [flat,setFlat]=useState<Flat>();
  const [dxf,setDxf]=useState<{file:File;plan:DxfPlan;chosen:DxfCandidate|null;unit?:number;flipped?:boolean}>();
  const [pdf,setPdf]=useState<PdfDraft|null>(null);
  const onPdf=useCallback((next:PdfDraft|null)=>{setPdf(next);setConfirmed(false);},[]);
  const [area,setArea]=useState<XY[]>([]);
  const [anchors,setAnchors]=useState<XY[]>([]);
  const [tool,setTool]=useState<"pan"|"boundary"|"route">("pan");
  const [dims,setDims]=useState(emptyDims);
  const [right,setRight]=useState<Side|null>(null);
  const [oneWay,setOneWay]=useState(false);
  const [sections,setSections]=useState<SectionRow[]>([]);
  const [profile,setProfile]=useState<ProfileRow[]>([]);
  const [curves,setCurves]=useState<CurveRow[]>([]);
  const [confirmed,setConfirmed]=useState(false);
  const [ends,setEnds]=useState<XY[]>([]);
  const brief=useBrief(provinces[province],ends);
  const drafting=!id&&brief.open;
  // Tới từ trang Giao thông thì mở sẵn bản nháp; mọi số trong đó vẫn là giả định để người dùng xem lại.
  useEffect(()=>{if(handoff&&canWrite)void brief.read(handoff.oneWay?"Cầu vượt một chiều":"Cầu vượt");},[]);
  const wasDrafting=useRef(false);
  useEffect(()=>{if(wasDrafting.current&&!drafting)onHandoffDone();wasDrafting.current=drafting;},[drafting]);
  // Câu có tên tỉnh thì chuyển bản đồ tới đó, người dùng vẫn đổi được.
  useEffect(()=>{
    const named=brief.reply&&Object.keys(provinces).find(p=>brief.text.toLowerCase().includes(p.toLowerCase()));
    if(named){setProvince(named);setEnds([]);}
  },[brief.reply]);
  const route=anchors;
  const placing=mode==="file"&&!!dxf?.chosen?.shape;
  const placed=useMemo(()=>dxf?.chosen?.shape?placeShape(dxf.chosen.shape,anchors,hasRoutes(dxf.file)?1:dxf.unit,dxf.flipped):null,[dxf,anchors]);
  function pick(point:XY){
    if(drafting){if(!busy)setEnds(a=>a.length>=10?a:[...a,point]);return;}
    if(busy||tool==="pan")return;
    setConfirmed(false);
    if(tool==="boundary")setArea(a=>[...a,point]);
    else setAnchors(a=>mode!=="map"&&a.length>=2?[point]:[...a,point]);
  }
  function switchMode(next:typeof mode){
    if(mode!==next)setFilename("");if(next!=="pdf")setPdfFile(undefined);setFlat(undefined);if(next!=="file")setDxf(undefined);
    setMode(next);setAnchors([]);setProfile([]);setSections([]);setCurves([]);setConfirmed(false);setTool(next==="file"?"pan":"route");setError("");
  }
  const controller = useRef<AbortController>();
  const heading = useRef<HTMLDivElement>(null);
  useEffect(() => () => controller.current?.abort(), []);

  async function run(message: string, action: () => Promise<void>) {
    setBusy(message);
    setError("");
    try { await action(); return true; }
    catch (e) {
      setError(e instanceof Error && !(e instanceof TypeError) ? e.message : "Không kết nối được máy chủ. Hãy thử lại.");
      return false;
    } finally { setBusy(""); }
  }

  function create() {
    return run("Đang tạo dự án…", async () => {
      const project = await createProject(name.trim(), provinces[province], road.design_speed_kmh, road.terrain, road.road_class, road.surface ?? "", road.street ?? "");
      setId(project.id);
      setWarnings([project.warning]);
    });
  }

  function upload(file?: File) {
    if (!file || busy) return;
    setFilename("");
    if (/\.(pdf|png|jpe?g)$/i.test(file.name)) { switchMode("pdf"); setPdfFile(file); return; }
    // Trình duyệt coi DXF là "image/vnd.dxf", nên chỉ xét loại ảnh khi đuôi tệp không phải CAD.
    if (file.type.startsWith("image/") && !/\.(xml|dxf|ifc|dwg)$/i.test(file.name)) return run("Đang đọc ảnh…", async () => {
      const picture = await asJpeg(file);
      switchMode("pdf"); setPdfFile(picture);
    });
    if (/\.dwg$/i.test(file.name)) {
      setError("Chưa đọc được DWG. Hãy mở bản vẽ bằng phần mềm đã lập nó, chọn Lưu thành (Save As) DXF rồi tải tệp DXF lên. Giữ tệp DWG gốc để đối chiếu.");
      return;
    }
    if (!/\.(xml|dxf|ifc)$/i.test(file.name)) {
      setError("Hãy chọn tệp .xml, .dxf, .ifc, bình đồ .pdf hoặc ảnh chụp.");
      return;
    }
    if (mode === "pdf") switchMode("file");
    if (mode === "file") { setAnchors([]); setTool("pan"); }
    setDxf(undefined);
    return run("Đang tải bản vẽ lên…", async () => {
      const plan = await readPlan(id, file);
      // Có đúng một tuyến hoặc đúng lớp tim tuyến nhưng tọa độ cục bộ thì vẫn cần người dùng đặt lên bản đồ.
      if (!plan.default_layer || !plan.candidates.some(c => c.line) && plan.candidates.some(c => c.shape)) {
        setDxf({ file, plan, chosen: null });
        return;
      }
      await send(file);
    });
  }

  async function send(file: File, centerline?: DxfCandidate) {
    const uploaded = await uploadFile(id, file, centerline, placed ?? undefined);
    setDxf(undefined);
    if (mode === "file") { setAnchors([]); setTool("pan"); }
    setFilename(uploaded.filename);
    setWarnings(uploaded.warnings);
  }

  function process(prepare = true) {
    return run("Đang gửi yêu cầu kiểm tra…", async () => {
      if(prepare && mode==="pdf"){
        const info=await submitPdf(id,pdf!,confirmed);
        setFilename(info.filename);
      }else if(prepare && mode!=="file"){
        const info=await sendSketch(id,{source:mode,points:route,lanes:Number(dims.lanes),lane_width:Number(dims.lane_width),
          shoulder_width:Number(dims.shoulder_width),median_width:oneWay?0:Number(dims.median_width),crown_pct:Number(dims.crown_pct),
          one_way:oneWay,right:oneWay?null:parseSide(right),section_changes:oneWay?[]:parseSections(sections),
          z_start:Number(dims.z_start),z_end:Number(dims.z_end),profile:parseProfile(profile),curves:parseCurves(route,curves),confirmed});
        setFilename(info.filename);
      }
      if(prepare && area.length>=3)await sendArea(id,area);
      controller.current = new AbortController();
      const data = await processProject(id, controller.current.signal, setBusy, ruleMode);
      setWarnings([...new Set([data.warning, ...data.drawing.model.source.warnings,
        ...data.drawing.advisories.map(v => v.explanation)])]);
      setResult(data);
    });
  }

  /** Sau khi áp dụng phương án hoặc quay lại bản cũ: lấy kết quả của bản hiện hành, chưa có thì chạy kiểm. */
  async function reload(ready: boolean) {
    setSelection({});
    if (!ready) { await process(false); return; }
    await run("Đang mở kết quả…", async () => {
      controller.current = new AbortController();
      const { signal } = controller.current;
      const data = await loadProject(id, signal).catch(() => processProject(id, signal, setBusy, ruleMode));
      setWarnings([...new Set([data.warning, ...data.drawing.model.source.warnings, ...data.drawing.advisories.map(v => v.explanation)])]);
      setResult(data);
    });
  }

  /** Lưu khai báo mới rồi kiểm lại ngay: kết quả cũ tính theo khai báo cũ nên không còn dùng được. */
  async function changeSettings(next: ProjectSettings) {
    const saved = await saveSettings(id, next);
    setRoad(settingsOf(saved));
    if (!result) return;
    setSelection({});
    if (!await process(false)) setError(e => "Đã lưu khai báo mới nhưng chưa kiểm lại được. Kết quả bên dưới còn theo khai báo cũ. " + e);
  }

  function openSample(sample: Sample) {
    return run("Đang tạo dự án mẫu…", async () => {
      controller.current = new AbortController();
      const { signal } = controller.current;
      await show({ id: await buildSample(sample, signal, setBusy), name: sample.name }, signal);
    });
  }

  /** Dựng từ câu mô tả bằng đúng các API của phần Tự vẽ và Đặt cầu. */
  function buildBrief(plan: BriefPlan) {
    return run("Đang tạo dự án…", async () => {
      controller.current = new AbortController();
      const { signal } = controller.current, sketch = plan.sketch as { points: XY[] };
      const place = brief.reply?.place;
      const title = (place ? "Cầu vượt " + place : handoff?.name ?? "Cầu vượt").slice(0, 120);
      const speedNow = Number(brief.values!.speed);
      const { id: made } = await createProject(title, provinces[province], speedNow, "dong_bang", "do_thi", brief.surface);
      setBusy("Đang dựng đường…");
      await sendSketch(made, sketch);
      const data = await processProject(made, signal, setBusy, ruleMode);
      let failed: unknown;
      setBusy("Đang dựng cầu…");
      try { await postJson(`/drawing/projects/${encodeURIComponent(made)}/infra/bridge`, detail(plan.bridge!, deckWidth(data.drawing))); }
      catch (e) { failed = e; }
      brief.close(); setEnds([]);
      await show({ id: made, name: title }, signal);
      if (failed) throw new Error("Đã dựng đường nhưng chưa dựng được cầu: " + (failed instanceof Error ? failed.message : "lỗi kết nối") + " Hãy khai báo cầu ở thẻ “Đặt cầu”.");
    });
  }

  function openSaved(r: RecentProject){
    return run("Đang mở kết quả…",async()=>{
      controller.current=new AbortController();
      await show(r,controller.current.signal);
    });
  }

  async function show(r: { id: string; name: string }, signal: AbortSignal){
    // Đổi khai báo xong mà chưa kịp kiểm lại thì dự án chưa có kết quả mới: kiểm luôn khi mở.
    const data=await loadProject(r.id,signal).catch(e=>{
      if(!(e instanceof Error&&e.message==="Chưa có kết quả xử lý bản vẽ."))throw e;
      return processProject(r.id,signal,setBusy);
    });
    setName(r.name);
    setId(r.id);
    setRoad(settingsOf(data.drawing.model.project));
    setRestored(true);
    setRuleMode(data.coverage?.mode ?? "demo");
    setFilename("");
    setArea([]);
    setSelection({});
    setResult(data);
    setWarnings([data.warning,...data.drawing.model.source.warnings,...data.drawing.advisories.map(v=>v.explanation)]);
    setTimeout(()=>heading.current?.scrollIntoView({block:"start"}));
  }

  function reset() {
    setRestored(false);
    setRoad(newRoad);
    setRuleMode("demo");
    setId("");
    setArea([]);switchMode("file");setDims(emptyDims);setRight(null);setOneWay(false);
    setName("");
    setFilename("");
    setWarnings([]);
    setError("");
    setSelection({});
    setResult(undefined);
  }

  if (!canWrite) return <p className="card">Cần quyền cộng tác viên hoặc quản trị viên để tạo dự án và xử lý bản vẽ.</p>;

  return <section className="drawing">
    <Library/>
    {!id && <BriefForm brief={brief} from={handoff} busy={!!busy} provinces={Object.keys(provinces)} province={province} onProvince={p=>{setProvince(p);setEnds([]);}}/>}
    {!id && !drafting && <section className="card" aria-labelledby="samples-title">
      <h2 id="samples-title">Xem thử bằng dự án mẫu</h2>
      <ul className="recent-projects samples">{samples.map(s => <li key={s.key}>
        <div><strong>{s.title}</strong><div className="muted">{s.note}</div></div>
        <button className="s" type="button" disabled={!!busy} data-testid={"sample-" + s.key} onClick={() => void openSample(s)}>Mở mẫu</button>
      </li>)}</ul>
    </section>}
    {!id && !drafting && <RecentProjects key={userId} userId={userId} disabled={!!busy} onOpen={openSaved} />}
    {drafting ? null : !id ? <form className="card new-project" onSubmit={e => { e.preventDefault(); void create(); }}>
      <h2>1. Dự án mới</h2>
      <fieldset className="row" disabled={!!busy}>
        <label className="grow">Tên dự án
          <input required value={name} onChange={e => setName(e.target.value)} placeholder="Tên tuyến đường" />
        </label>
        <label>Khu vực và hệ tọa độ dự án
          <select value={province} onChange={e => setProvince(e.target.value)}>
            {Object.entries(provinces).map(([p, crs]) => <option key={p} value={p}>{p} · {crs}</option>)}
          </select>
        </label>
        <RoadFields value={road} onChange={setRoad}/>
        <button className="p" data-testid="drawing-new-project" disabled={!!busy || !name.trim()}>Tạo dự án</button>
        <RoadNote value={road}/>
      </fieldset>
    </form> : <>
      <div className="drawing-heading" ref={heading}>
        <div><strong>{name}</strong>{restored ? " · Kết quả đã lưu" : ` · ${province} · ${provinces[province]} · ${road.design_speed_kmh} km/h`}
          {filename && <div className="muted">{filename} · {result ? "Đã xử lý" : "Đã tải lên"}</div>}
        </div>
        <button className="s" disabled={!!busy} onClick={reset}>Dự án mới</button>
      </div>
      <SettingsPanel key={id+JSON.stringify(road)} value={road} checked={!!result} busy={!!busy} onSave={changeSettings}/>
    </>}
    {error && <div className="msg bad" role="alert">{error}</div>}
    {!result && <div className="site-work">
      <div>
        {id&&<div className="row tools">
          <button className={tool==="pan"?"p":"s"} onClick={()=>setTool("pan")}>Di chuyển</button>
          <button className={tool==="boundary"?"p":"s"} onClick={()=>setTool("boundary")}>Khoanh vùng · {area.length}</button>
          {(mode!=="file"||placing)&&<button className={tool==="route"?"p":"s"} onClick={()=>setTool("route")}>{mode==="map"?"Vẽ tuyến":"Đặt hai mốc"} · {anchors.length}</button>}
          {tool!=="pan"&&<><button className="s" onClick={()=>{setConfirmed(false);if(tool==="route")setCurves(c=>c.slice(0,Math.max(0,anchors.length-3)));(tool==="route"?setAnchors:setArea)(a=>a.slice(0,-1));}}>Hoàn tác</button>
          <button className="s" onClick={()=>{setConfirmed(false);if(tool==="route")setCurves([]);(tool==="route"?setAnchors:setArea)([]);}}>Xóa {tool==="boundary"?"vùng":mode==="map"?"tuyến":"mốc"}</button></>}
        </div>}
        <SiteMap province={province} names={drafting?brief.reply?.names:undefined} area={area} points={drafting?ends:route} line={drafting?brief.line:mode==="pdf"?pdf?.line??[]:mode==="file"&&dxf?placed?.line??dxf.chosen?.line??[]:mode==="map"&&curves.some(c=>c.radius.trim())?curvedLine(route,curves):undefined} onPoint={pick}/>
        <p className="muted">{drafting?"Kéo để di chuyển, chụm hai ngón hoặc cuộn để phóng to.":id?"Kéo để di chuyển, cuộn để phóng to. Vùng cam tự khép từ 3 điểm. Tim tuyến màu xanh.":"Chọn khu vực để xem bản đồ. Kiểm tra lại mã EPSG của hồ sơ trước khi tạo dự án."}</p>
      </div>
      {drafting&&<BriefBuild brief={brief} busy={!!busy} points={ends} onClear={()=>setEnds([])} onUndo={()=>setEnds(a=>a.slice(0,-1))} onBuild={plan=>void buildBrief(plan)}/>}
      {id&&<fieldset disabled={!!busy} className="site-form"><h2>2. Phương án tuyến</h2>
        <div className="row tools">{(["file","pdf","map"] as const).map((k,i)=><button key={k} className={mode===k?"p":"s"} onClick={()=>switchMode(k)}>{["Tệp CAD","Bình đồ PDF, ảnh","Tự vẽ"][i]}</button>)}</div>
        {mode==="file"?<>
        <label className="drawing-drop" onDragOver={e => e.preventDefault()}
          onDrop={e => { e.preventDefault(); void upload(e.dataTransfer.files[0]); }}>
          <strong>Kéo thả hoặc chọn tệp .xml, .dxf, .ifc, .pdf, ảnh</strong>
          <input type="file" accept=".xml,.dxf,.ifc,.pdf,.dwg,image/*" data-testid="drawing-upload" disabled={!!busy}
            onChange={e => { void upload(e.target.files?.[0]); e.target.value = ""; }} />
          LandXML, DXF bình đồ, IFC 4.3 có tim tuyến, bình đồ PDF, bản quét hoặc ảnh chụp. Tệp DWG cần lưu thành DXF trước.
        </label>
        {dxf&&<DxfPick plan={dxf.plan} file={dxf.file} chosen={dxf.chosen} anchors={anchors} placed={placed} onAnchors={setAnchors} onUnit={unit=>setDxf({...dxf,unit})}
          flipped={!!dxf.flipped} onFlip={flipped=>setDxf({...dxf,flipped})}
          onChoose={chosen=>{setDxf({...dxf,chosen,unit:undefined,flipped:false});setAnchors([]);setTool(chosen.shape?"route":"pan");}}
          onUse={()=>void run("Đang tải bản vẽ lên…",()=>send(dxf.file,dxf.chosen!))}/>}
        </>:mode==="pdf"?<>
        <PdfPlan key={pdfFile?pdfFile.name+pdfFile.size+pdfFile.lastModified:""} id={id} file={pdfFile} onFile={file=>void upload(file)}
          flat={flat} onFlat={(file,next)=>{setPdfFile(file);setFlat(next);setAnchors([]);setConfirmed(false);}}
          anchors={anchors} onAnchors={setAnchors} onDraft={onPdf}/>
        {pdf&&<label><input type="checkbox" checked={confirmed} disabled={!pdf.body} onChange={e=>setConfirmed(e.target.checked)}/> Tôi đã đối chiếu nét tuyến, tỉ lệ, vị trí và thông số với bản vẽ.</label>}
        </>:<>
        <p>Bấm các điểm theo thứ tự từ đầu đến cuối tuyến. Tối đa 120 điểm, chiều dài 50 km.</p>
        <SectionRead id={id} oneWay={oneWay} onUse={s=>{setDims(d=>({...d,lanes:s.lanes,lane_width:s.lane_width,shoulder_width:s.shoulder_width,median_width:s.median_width}));setRight(s.right);setConfirmed(false);}}/>
        <OneWay on={oneWay} onChange={on=>{setOneWay(on);setConfirmed(false);}}/>
        <div className="site-dims">
          {dimFields.filter(([key])=>!(oneWay&&key==="median_width")).map(([key,label,step])=>
            <label key={key}>{leftLabel(label,right,oneWay)}
              <input type="number" step={step} min={key.startsWith("z_")?undefined:0} placeholder={optionalDims.has(key)?"Chưa khai":undefined} value={dims[key]} onChange={e=>{setDims({...dims,[key]:e.target.value});setConfirmed(false);}}/>
            </label>)}
        </div>
        {!oneWay&&<><RightSide left={dims} right={right} onChange={next=>{setRight(next);setConfirmed(false);}}/>
        <SectionChanges first={{...dims,right}} length={route.length>1?routeLength(route,curves):null} rows={sections} onChange={rows=>{setSections(rows);setConfirmed(false);}}/></>}
        {mode==="map"&&<CurveTable points={route} rows={curves} onChange={rows=>{setCurves(rows);setConfirmed(false);}}/>}
        <ProfileTable id={id} onRead={p=>{setProfile(p.rows);setDims(d=>({...d,z_start:p.zStart,z_end:p.zEnd}));setConfirmed(false);}} length={routeLength(route,curves)} zStart={dims.z_start} zEnd={dims.z_end} rows={profile} onChange={rows=>{setProfile(rows);setConfirmed(false);}}/>
        <p className="msg warning">Mô hình sơ bộ, trắc dọc {profile.length?"theo các đỉnh bạn nhập":"nối thẳng hai cao độ"}, {Number(dims.crown_pct)>0?`dốc ngang ${dims.crown_pct.replace(".",",")}% ra hai mép`:"mặt đường phẳng"}{curves.some(c=>c.radius.trim()&&c.tilt.trim())?" ngoài đoạn có siêu cao":""}. Lề, dải phân cách để trống thì luật tương ứng báo thiếu dữ liệu. Cầu khai báo sau khi dựng tuyến, ở thẻ “Đặt cầu”.</p>
        <label><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/> Tôi đã kiểm tra vị trí, nét tuyến và thông số.</label>
        </>}
        {area.length>0&&area.length<3&&<p>Chọn thêm điểm để khép vùng hoặc xóa vùng.</p>}
        <RuleModeSelect value={ruleMode} onChange={setRuleMode}/>
        <button className="p" data-testid="drawing-process" disabled={!!busy||(area.length>0&&area.length<3)||
          (mode==="file"?!filename:mode==="pdf"?!pdf?.body||!confirmed:(!confirmed||route.length<2||dimFields.some(([key])=>!optionalDims.has(key)&&!dims[key].trim())||(profile.length>0&&!!profileError(profile,routeLength(route,curves)))||!oneWay&&(!!sideError(right)||!!sectionsError(sections,routeLength(route,curves)))||!!curveError(route,curves)))} onClick={()=>void process()}>{mode==="file"?"Xử lý bản vẽ":"Dựng 2D, 3D và rà soát"}</button>
      </fieldset>}
    </div>}
    <div role="status">{busy}</div>
    {!!warnings.length && <div className="msg warning">
      {warnings[0]}
      {warnings.length > 1 && <details><summary>Cảnh báo khác ({warnings.length - 1})</summary>
        <ul>{warnings.slice(1).map(w => <li key={w}>{w}</li>)}</ul>
      </details>}
    </div>}
    {result&&<fieldset className="row tools" disabled={!!busy}>
      <RuleModeSelect value={ruleMode} onChange={setRuleMode}/>
      <button className="s" data-testid="drawing-process" onClick={()=>void process(false)}>Chạy lại kiểm tra</button>
    </fieldset>}
    {result&&<div className="row tools">
      {hasProfile&&<button className="p" disabled={!!busy} data-testid="open-studio" onClick={()=>setStudio(true)}>Mở Xưởng 3D</button>}
      <button className="s" disabled={!!busy} data-testid="open-report" onClick={()=>void run("Đang lập báo cáo…",async()=>{
        if(await openReport(id)==="downloaded")setWarnings(w=>[...new Set(["Trình duyệt chặn thẻ mới nên báo cáo đã được tải về máy. Mở tệp bao-cao-so-bo.html để xem và in.",...w])]);
      })}>Xem báo cáo</button>
      <button className="s" disabled={!!busy} onClick={()=>void run("Đang tải DXF…",()=>saveDrawing(id,"plan.dxf"))}>Tải bình đồ DXF</button>
      {hasProfile&&<button className="s" disabled={!!busy} onClick={()=>void run("Đang tải GLB…",()=>saveDrawing(id,"corridor.glb"))}>Tải mô hình 3D GLB</button>}
      <span className="muted">Không dùng kết quả riêng lẻ để kết luận tuân thủ pháp luật.</span>
    </div>}
    {result && <ReviewSummary id={id} version={result} violations={result.violations} coverage={result.coverage} bridgePlaced={!!bridge}
      findings={findings} applied={/^phuong-an-\d+\.json$/.test(result.drawing.model.source.file ?? "")} onOpen={setTab}/>}
    {result && <SupplementPanel id={id} version={result} busy={!!busy} onSaved={()=>void reload(false)}/>}
    {result && <div className="drawing-results">
      <MapViewer area={area} onSelect={id=>{setSelection({id});setTab("rules");}} id={id} drawing={result.drawing} violations={result.violations} selection={selection}
        onOverview={() => setSelection({})} picker={picker} anchor={anchor} bridge={bridge} obstacles={marked} findings={findings} compare={preview} />
      <div className="drawing-tools">
        <div role="tablist" aria-label="Các bước làm việc" className="drawing-tabs">
          {tabs.map(([key,label])=><button key={key} type="button" role="tab" id={"tab-"+key} aria-controls={"panel-"+key}
            aria-selected={tab===key} onClick={()=>setTab(key)}>{label}</button>)}
        </div>
        {/* Các bảng luôn được giữ lại để không mất dữ liệu đang nhập khi đổi bước. */}
        <div role="tabpanel" id="panel-rules" aria-labelledby="tab-rules" hidden={tab!=="rules"}>
          <ViolationPanel id={id} violations={result.violations} evaluated={!!result.coverage && result.coverage.conclusion !== "no_basis"} selected={selection.id} onSelect={id => setSelection({ id })} />
          <RuleCoverage coverage={result.coverage}/>
          <SightPanel key={"sight-"+id} id={id} version={result} bridge={bridge} obstacles={obstacles} onFocus={at=>setSelection({at})}/>
        </div>
        <div role="tabpanel" id="panel-legal" aria-labelledby="tab-legal" hidden={tab!=="legal"}>
          <LegalPanel key={id} id={id} active={tab==="legal"} version={result}/>
        </div>
        <div role="tabpanel" id="panel-variants" aria-labelledby="tab-variants" hidden={tab!=="variants"}>
          <VariantsPanel key={id+JSON.stringify(road)} id={id} active={tab==="variants"} mode={ruleMode} busy={!!busy} profile={result.drawing.model.alignment.vertical as Pvi[]}
            onPreview={setPreview} onHouses={setHouses} onChanged={reload}/>
        </div>
        <div role="tabpanel" id="panel-place" aria-labelledby="tab-place" hidden={tab!=="place"}>
          <BridgeForm key={"bridge-"+id} id={id} drawing={result.drawing} bridge={bridge} version={studioSaves} onBridge={setBridge} onStudio={()=>setStudio(true)}/>
          <PlacementPanel key={id} id={id} active={tab==="place"} onPicker={onPicker} onBridge={setBridge} onAnchor={setAnchor} />
        </div>
        <div role="tabpanel" id="panel-clearance" aria-labelledby="tab-clearance" hidden={tab!=="clearance"}>
          <ClearancePanel key={id} id={id} active={tab==="clearance"} placed={bridge} onPicker={onPicker} onObstacles={setObstacles}
            onFindings={setFindings} onFocus={at=>setSelection({at})} />
        </div>
      </div>
    </div>}
    {studio&&result&&<Suspense fallback={<div role="status">Đang mở Xưởng 3D…</div>}>
      <Studio id={id} canWrite={canWrite} drawing={result.drawing} onClose={()=>setStudio(false)} onSaved={()=>setStudioSaves(n=>n+1)}/>
    </Suspense>}
  </section>;
}
