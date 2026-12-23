/// <reference types="vite/client" />
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Axis, ColorBlendMode, BoundingSphere, ClippingPlane, ClippingPlaneCollection, type Model as GlbModel, Cartographic, Cartesian2, Cartesian3, Color, createWorldImageryAsync, createWorldTerrainAsync,
  CustomHeightmapTerrainProvider, DistanceDisplayCondition, EllipsoidTerrainProvider, HeadingPitchRoll, Math as CesiumMath, HeadingPitchRange, Ion, IonWorldImageryStyle,
  OpenStreetMapImageryProvider, SceneMode, ScreenSpaceEventHandler, ScreenSpaceEventType, Transforms, type Matrix4,
} from "cesium";
import { Entity, Model, useCesium, Viewer } from "resium";
import { fetchCorridor, type Drawing, type Position, type Violation } from "./api";
import type { XY } from "./trace";
import type { BridgeFile } from "./bridge";
import type { Pair, Picker } from "./PlacementPanel";
import type { ClearanceFinding, Obstacle } from "./ClearancePanel";
import { DemoSiteControls, DemoSiteLayers, demoLayerBounds, type SiteLayerState } from "./SiteLayers";
import { CadSheet, gridPoint, limits, spansOf } from "./CadSheet";
import { metres, profileAt } from "./ProfileChart";
import { SectionTools, angle, horizontal, type Mark, type Side } from "./SectionTools";
import { frameBridge } from "./bridgeFrame";
import { faces, Orbit, type Command } from "./Orbit";
import "./workspace.css";
import { comparison } from "./ViolationPanel";

export function Boundary({area}:{area:XY[]}){
  const pts=area.map(([x,y])=>Cartesian3.fromDegrees(x,y));
  return <>
    {pts.length>=3&&<Entity polygon={{hierarchy:pts,material:Color.ORANGE.withAlpha(.18)}}/>}
    {pts.length>=2&&<Entity polyline={{positions:pts.length>2?[...pts,pts[0]]:pts,width:3,material:Color.ORANGE,clampToGround:true}}/>}
    {pts.map((p,i)=><Entity key={i} position={p} point={{pixelSize:7,color:Color.ORANGE,outlineWidth:1,outlineColor:Color.WHITE,disableDepthTestDistance:Infinity}}/>)}
  </>;
}


const token = import.meta.env.VITE_CESIUM_ION_TOKEN?.trim();
const ellipsoid = new EllipsoidTerrainProvider();
const red = Color.fromCssColorString("#f32732");
// Nhân màu bê tông cho sậm lại, nếu không thành cầu lẫn vào nền bản đồ sáng.
const bridgeTint = Color.fromBytes(150, 157, 170);
const darkRed = Color.fromCssColorString("#990023");

const touch = matchMedia("(pointer: coarse)").matches;

function position([lon, lat, height]: Position): Cartesian3 {
  return Cartesian3.fromDegrees(lon, lat, height);
}

export function Background({ onWarning }: { onWarning: (message: string) => void }) {
  const { viewer } = useCesium();
  useEffect(() => {
    if (!viewer) return;
    // Cesium mặc định tra thông tin ảnh nền khi bấm; ở 2D mà ô nền chưa tải xong thì nó ném lỗi. Trang này không dùng.
    viewer.screenSpaceEventHandler.removeInputAction(ScreenSpaceEventType.LEFT_CLICK);
    viewer.screenSpaceEventHandler.removeInputAction(ScreenSpaceEventType.LEFT_DOUBLE_CLICK);
    // Ô bản đồ ở phía chân trời chiếm phần lớn lệnh vẽ. Cho phần xa dùng ô thô hơn, phần gần giữ nguyên độ nét.
    viewer.scene.fog.screenSpaceErrorFactor = 25;
    const layers = viewer.imageryLayers;
    const provider = new OpenStreetMapImageryProvider({
      url: "https://tile.openstreetmap.org/", maximumLevel: 19,
    });
    const osm = layers.addImageryProvider(provider);
    const stopListening = provider.errorEvent.addEventListener(() => {
      onWarning("Không tải được một số ô bản đồ OpenStreetMap.");
    });
    let active = true;
    if (token) {
      Ion.defaultAccessToken = token;
      void Promise.all([
        createWorldImageryAsync({ style: IonWorldImageryStyle.AERIAL }),
        createWorldTerrainAsync(),
      ]).then(([imagery, terrain]) => {
        if (!active || viewer.isDestroyed()) return;
        layers.addImageryProvider(imagery);
        stopListening();
        layers.remove(osm);
        viewer.terrainProvider = terrain;
        onWarning("");
      }).catch(() => { if (active) onWarning("Không tải được Cesium ion. Đang dùng OpenStreetMap."); });
    }
    return () => {
      active = false;
      stopListening();
      if (!viewer.isDestroyed()) layers.removeAll();
    };
  }, [viewer, onWarning]);
  return null;
}

// GLB dùng trục Đông, Bắc của lưới chiếu; xoay theo góc hội tụ để khớp Bắc thật của bản đồ.
function gridFrame(lon: number, lat: number, height: number, convergence: number) {
  return Transforms.headingPitchRollToFixedFrame(Cartesian3.fromDegrees(lon, lat, height),
    new HeadingPitchRoll(CesiumMath.toRadians(convergence), 0, 0));
}

/** Đặt mặt bản đồ ở cao độ nền đã khai, để chân trụ chạm đất thay vì lơ lửng trên mặt elip 0 m. */
function GroundPlane({ height }: { height?: number }) {
  const { viewer } = useCesium();
  useEffect(() => {
    if (!viewer || height === undefined) return;
    const { globe } = viewer.scene;
    // Lưới 33 điểm: ô bản đồ thô hơn thì dây cung của mặt cong Trái Đất lõm xuống vài mét.
    const flat = new CustomHeightmapTerrainProvider({ width: 33, height: 33, callback: () => new Float32Array(33 * 33).fill(height) });
    let previous = viewer.terrainProvider;
    viewer.terrainProvider = flat;
    // Phần chân mái đất và móng nằm dưới nền thì bị đất che, không vẽ đè lên bản đồ.
    globe.depthTestAgainstTerrain = true;
    // Địa hình Cesium ion tải xong muộn hơn thì chỉ ghi nhớ để trả lại sau.
    const stop = globe.terrainProviderChanged.addEventListener(() => {
      if (viewer.terrainProvider === flat) return;
      previous = viewer.terrainProvider;
      viewer.terrainProvider = flat;
    });
    return () => {
      stop();
      if (viewer.isDestroyed()) return;
      globe.depthTestAgainstTerrain = false;
      viewer.terrainProvider = previous;
    };
  }, [viewer, height]);
  return null;
}

/** Hướng nhìn chéo ngang thân cầu, để thấy trụ và khoảng trống bên dưới thay vì nhìn dọc mặt cầu. */
function besideBridge(line: Position[]) {
  const [a, b] = [line[0], line[line.length - 1]];
  if (!a || !b || a === b) return undefined;
  const along = Math.atan2((b[0] - a[0]) * Math.cos(CesiumMath.toRadians(a[1])), b[1] - a[1]);
  // Chọn phía cho khung nhìn gần hướng Bắc hơn, để không đảo ngược bản đồ.
  return [along - 1.2, along + 1.2].sort((p, q) => Math.cos(q) - Math.cos(p))[0];
}

function PlanCamera({ points, selection }: { points: Cartesian3[]; selection: Props["selection"] }) {
  const { viewer } = useCesium();
  useEffect(() => {
    if (!viewer || !points.length) return;
    const { scene, camera } = viewer;
    camera.cancelFlight();
    if (scene.mode !== SceneMode.SCENE2D) scene.morphTo2D(0);
    const bounds = BoundingSphere.fromPoints(points);
    const aspect = scene.canvas.clientWidth / Math.max(1, scene.canvas.clientHeight);
    const range = Math.max(180, bounds.radius * 2.6 * Math.max(1, aspect));
    camera.flyToBoundingSphere(bounds, {
      duration: selection.id || selection.at ? 1 : 0,
      offset: new HeadingPitchRange(0, -0.85, range),
    });
  }, [viewer, points, selection]);
  return null;
}

/** Nét bám mặt đất bị đứt quãng ở 2D. Nhìn thẳng từ trên xuống thì độ cao không đổi vị trí, chỉ quyết định nét nào nằm trên. */
function flat(line: Position[], level: number) {
  return line.map(([lon, lat]) => Cartesian3.fromDegrees(lon, lat, level));
}

const Route = memo(function Route({ drawing, points, is3D }: { drawing: Drawing; points: Cartesian3[]; is3D: boolean }) {
  const { viewer } = useCesium();
  const [compact,setCompact] = useState(false);
  useEffect(()=>{
    if (!viewer) return;
    const watch = new ResizeObserver(([entry])=>setCompact(entry.contentRect.width < 520));
    watch.observe(viewer.scene.canvas);
    return ()=>watch.disconnect();
  },[viewer]);
  const plan = useMemo(() => flat(drawing.centerline.coordinates, 20), [drawing]);
  return <>
    <Entity key={String(is3D)} polyline={{ positions: is3D ? points : plan, width: 4, clampToGround: is3D, material: Color.DEEPSKYBLUE }} />
    {drawing.km_posts.filter(post=>!compact || post.station % 300 === 0).map(post => <Entity key={post.station} position={position(post.coordinates)}
      label={{
        text: post.label, font: "13px sans-serif", showBackground: true,
        pixelOffset: new Cartesian2(0, 20), disableDepthTestDistance: Infinity,
        distanceDisplayCondition: post.station % 1000 === 0 ? undefined : new DistanceDisplayCondition(0, 650),
      }} />)}
  </>;
});

interface Props {
  id: string;
  drawing: Drawing;
  violations: Violation[];
  selection: { id?: string; at?: Pair };
  obstacles: Obstacle[];
  findings: ClearanceFinding[];
  /** Tim tuyến của phương án đang xem thử. */
  compare: Position[] | null;
  onOverview: () => void;
  area: XY[];
  onSelect: (id:string) => void;
  picker: Picker | null;
  anchor: Pair | null;
  bridge: BridgeFile | null;
}

const findingColors = { intersects: Color.RED, insufficient_data: Color.YELLOW, no_intersection: Color.LIMEGREEN };

const Obstacles = memo(function Obstacles({ items }: { items: Obstacle[] }) {
  return <>{items.map(o => {
    const ring = o.footprint.map(p => Cartesian3.fromDegrees(...p));
    // Chưa biết cao độ thì chỉ vẽ đường bao, không dựng khối giả.
    return o.z_min === null || o.z_max === null
      ? <Entity key={o.id} name={o.id} polyline={{positions:[...ring,ring[0]],width:3,clampToGround:true,material:Color.YELLOW}} />
      : <Entity key={o.id} name={o.id} polygon={{hierarchy:ring,height:o.z_min,extrudedHeight:o.z_max,material:Color.ORANGE.withAlpha(.7)}} />;
  })}</>;
});

export function supportsWebGL(): boolean {
  const canvas = document.createElement("canvas");
  const gl = typeof WebGL2RenderingContext === "undefined"
    ? canvas.getContext("webgl") : canvas.getContext("webgl2");
  gl?.getExtension("WEBGL_lose_context")?.loseContext();
  return !!gl;
}

export function MapViewer(props: Props) {
  const [available] = useState(supportsWebGL);
  const [expanded,setExpanded] = useState(false);
  const [collapsed,setCollapsed] = useState(false);
  useEffect(()=>{
    setExpanded(false);
    setCollapsed(false);
  },[props.id]);
  useEffect(()=>{
    if (!expanded) return;
    const close = (e:KeyboardEvent)=>{ if(e.key==="Escape") setExpanded(false); };
    document.addEventListener("keydown",close);
    return ()=>document.removeEventListener("keydown",close);
  },[expanded]);
  return <section className="vis" data-expanded={expanded} data-collapsed={collapsed} data-testid="drawing-viewer" aria-label="Không gian bản vẽ">
    <header className="vis-head">
      <strong>{props.bridge ? "Cầu "+props.bridge.id : "Tuyến"} <span> / {props.drawing.model.source.file}</span></strong>
      {!expanded && <button aria-expanded={!collapsed} onClick={()=>setCollapsed(!collapsed)}>{collapsed?"Mở bảng":"Thu bảng"}</button>}
      <button aria-pressed={expanded} onClick={()=>setExpanded(!expanded)}>{expanded?"Thoát toàn màn hình":"Toàn màn hình"}</button>
    </header>
    <Scene key={props.id} {...props} available={available} />
  </section>;
}

function PickPlacement({picker}:{picker:Picker|null}) {
  const {viewer} = useCesium();
  useEffect(()=>{
    if (!viewer || !picker) return;
    const {scene,camera} = viewer;
    const handler = new ScreenSpaceEventHandler(scene.canvas);
    handler.setInputAction(({position:pixel}:{position:Cartesian2})=>{
      const ray = camera.getPickRay(pixel);
      const point = ray && scene.globe.pick(ray,scene);
      const picked = point ?? camera.pickEllipsoid(pixel,scene.globe.ellipsoid);
      if (!picked) return;
      const ll = Cartographic.fromCartesian(picked);
      picker([CesiumMath.toDegrees(ll.longitude), CesiumMath.toDegrees(ll.latitude)]);
    },ScreenSpaceEventType.LEFT_CLICK);
    return ()=>{handler.destroy();};
  },[viewer,picker]);
  return null;
}

function Scene({ id, drawing, violations, selection, onOverview, area, onSelect, picker, anchor, bridge, obstacles, findings, compare, available }: Props & { available: boolean }) {
  const [mode, setMode] = useState(available?"2D trực quan":"2D CAD");
  const cad = mode === "2D CAD";
  const [start,end] = limits(drawing);
  const [station,setStation] = useState((start+end)/2);
  const [cuts,setCuts] = useState<Mark[]>([]);
  const [side,setSide] = useState<Side>("forward");
  const [sheet,setSheet] = useState("Bình đồ");
  function chooseCut(mark:Mark) {
    setSide(mark.side);
    moveStation(mark.station);
  }
  useEffect(()=>{
    const spans = spansOf(bridge);
    const a = spans[0]?.from ?? start, b = spans[spans.length-1]?.to ?? end;
    setCuts([a+(b-a)*.25,a+(b-a)*.75].map(s=>({station:Math.max(start,Math.min(end,s)),side:"forward"})));
    setSide("forward");
    setStation(Math.max(start,Math.min(end,(a+b)/2)));
  },[drawing,bridge,start,end]);
  useEffect(()=>{ if (picker && available) setMode(m=>m==="2D CAD"?"2D trực quan":m); },[picker,available]);

  const technical = mode === "3D kỹ thuật";
  const is3D = mode.startsWith("3D");
  const set3D = (value: boolean) => setMode(value && available ? "3D phối cảnh" : "2D trực quan");
  const spans = useMemo(()=>spansOf(bridge),[bridge]);
  const [spanIndex,setSpanIndex] = useState<number | null>(null);
  useEffect(()=>setSpanIndex(null),[bridge,drawing,selection]);
  const [command, setCommand] = useState<Command>({});
  const [clipping, setClipping] = useState(false);
  useEffect(()=>setClipping(false),[drawing,bridge]);
  const [deck, setDeck] = useState<GlbModel>();
  const [road, setRoad] = useState<GlbModel>();
  const cube = useRef<HTMLDivElement>(null);
  const lookFrom = (face: keyof typeof faces) => {
    if (face === "Dưới" || faces[face][1] === 0) setMode("3D kỹ thuật");
    setCommand({face});
  };
  const [wire, setWire] = useState(false);
  const [layers, setLayers] = useState({ bridge: true, road: true, line: true, errors: true });
  const [planLine,setPlanLine] = useState(true);
  useEffect(()=>{setLayers(l=>({...l,line:!bridge?.declaration}));},[bridge]);
  const [extent, setExtent] = useState<{ url: string; sphere: BoundingSphere }>();
  const [picked, setPicked] = useState<string>();
  const names = { bridge: "Cầu", road: "Thân đường", line: "Tim và cọc bản đồ", errors: "Phát hiện" };
  const choose = (id: string) => { if (!picker) setPicked(id); };
  useEffect(() => { setPicked(undefined); }, [bridge, drawing, selection]);

  const [bridgeUrl,setBridgeUrl] = useState("");
  const [bridgeMessage,setBridgeMessage] = useState("");
  const [bridgeRoadUrl,setBridgeRoadUrl] = useState("");
  const bridgeMatrix = useMemo(()=>bridge ? gridFrame(bridge.lon,bridge.lat,bridge.height,bridge.convergence) : undefined,[bridge]);
  const bridgeFocus = useMemo(()=>bridge && (bridge.line.length ? bridge.line : [[bridge.lon,bridge.lat,bridge.height] as Position]).map(position),[bridge]);
  const [focus, setFocus] = useState<{
    bridge: BridgeFile | null;
    kind: "bridge" | "site" | null;
    selection: Props["selection"];
  }>({ bridge: null, kind: null, selection });
  if (focus.bridge !== bridge) {
    setFocus(bridge ? { bridge, kind: "bridge", selection }
      : { ...focus, bridge: null, kind: focus.kind === "site" ? "site" : null });
  }
  // Mỗi lần chọn (kể cả cùng một dòng) tạo một đối tượng selection mới.
  const focusKind = focus.selection === selection ? focus.kind : null;
  useEffect(()=>{
    if (!bridge || !available) {setBridgeUrl("");setBridgeRoadUrl("");setBridgeMessage("");return;}
    const url = URL.createObjectURL(bridge.blob), roadUrl = bridge.road ? URL.createObjectURL(bridge.road) : "";
    setBridgeRoadUrl(roadUrl);
    setBridgeUrl(url);setBridgeMessage("Đang hiển thị cầu 3D…");set3D(true);
    return ()=>{URL.revokeObjectURL(url);if(roadUrl)URL.revokeObjectURL(roadUrl);};
  },[bridge]);
  const [siteLayers,setSiteLayers] = useState<SiteLayerState>({buildings:false,metro:false});
  const [mapWarning, setMapWarning] = useState("");
  const [modelWarning, setModelWarning] = useState("");
  const [modelReady, setModelReady] = useState(false);
  const [corridor, setCorridor] = useState<{ url: string; matrix: Matrix4; height: number }>();
  const points = useMemo(() => drawing.centerline.coordinates.map(position), [drawing]);
  const comparePoints = useMemo(() => compare && (is3D ? compare.map(position) : flat(compare, 30)), [compare, is3D]);
  const segments = useMemo(() => violations.map(v => ({ v, line: v.geometry.coordinates.map(position) })), [violations]);
  const selected = segments.find(({ v }) => v.id === selection.id);
  useEffect(()=>{
    if (selected) setStation(Math.max(start, Math.min(end, selected.v.sta_from)));
  },[selected,selection,start,end]);
  const at = useMemo(() => selection.at ? [Cartesian3.fromDegrees(...selection.at)] : null, [selection]);
  const modelFailed = useCallback(() => setModelWarning("Không hiển thị được thân đường 3D."), []);
  const { model } = drawing;

  useEffect(() => {
    setCorridor(undefined); setModelReady(false); setModelWarning("");
    if (!available) return;
    if (model.alignment.vertical.length < 2 || !model.typical_sections.length) {
      setModelWarning("Thiếu trắc dọc hoặc mặt cắt ngang để dựng thân đường 3D.");
      return;
    }
    const controller = new AbortController();
    let url: string | undefined;
    void fetchCorridor(id, controller.signal).then(({ lon, lat, height, blob, convergence }) => {
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(blob);
      setCorridor({ url, height, matrix: gridFrame(lon, lat, height, convergence) });
    }).catch(() => {
      if (!controller.signal.aborted) setModelWarning("Không tải được mô hình thân đường.");
    });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [id, model]);

  const origin = gridPoint(model.alignment.horizontal, start);
  const section = gridPoint(model.alignment.horizontal, station);
  const profile = model.alignment.vertical;
  const level = profile.length>1 && station>=profile[0].sta && station<=profile[profile.length-1].sta
    ? profileAt(profile,station).elev : undefined;
  const canClip = !!(origin && section && (bridge?.declaration || !bridge)) &&
    (!horizontal(side) || (Number.isFinite(level) && corridor!==undefined));
  const cut = technical && clipping && canClip;
  const focused = focusKind === "bridge" && bridge;
  const frame = useMemo(()=>frameBridge(drawing,bridge,spanIndex),[drawing,bridge,spanIndex]);
  const closeUp = focused && frame ? frame : undefined;
  function moveStation(value:number) {
    setStation(value);
    // Giữ mặt phẳng cắt trong khung khi đổi từ một nhịp sang nhịp khác.
    if (!focused || spanIndex===null) return;
    const current=spans[spanIndex];
    if (current && current.from<=value && value<=current.to) return;
    const next=spans.findIndex(s=>s.from<=value && value<=s.to);
    setSpanIndex(next<0 ? null : next);
    if (next<0) setFocus({bridge,selection,kind:null});
    setCommand(next<0 ? {fit:"road"} : {fit:"bridge",angle:command.angle});
  }
  function focusBridge(index:number|null, angle?:Command["angle"]) {
    setSpanIndex(index);
    if(index!==null) setStation((spans[index].from+spans[index].to)/2);
    setFocus({bridge,selection,kind:"bridge"});
    if (angle==="side") setMode("3D kỹ thuật");
    setClipping(false);
    setLayers(l=>({...l,bridge:true}));
    setCommand({fit:"bridge",angle});
    setPicked(bridge?.id);
  }
  const target = (focused ? bridgeFocus : null) ?? (focusKind === "site" ? demoLayerBounds : null) ?? at ?? selected?.line ?? points;
  const modelStyle = {
    enableDebugWireframe: true, debugWireframe: technical && wire,
    silhouetteSize: technical && !wire ? 1 : 0, silhouetteColor: Color.fromBytes(137, 180, 200),
  };
  return <>
    <nav className="vis-modes" aria-label="Chế độ bản vẽ">
      {["2D CAD", "2D trực quan", "3D kỹ thuật", "3D phối cảnh"].map(label =>
        <button key={label} disabled={!available && label!=="2D CAD"} aria-pressed={mode === label} onClick={()=>setMode(label)}>{label}</button>)}
    </nav>
    {cad && <CadSheet id={id} drawing={drawing} bridge={bridge} cuts={cuts} station={station} side={side} onCut={chooseCut} view={sheet} setView={setSheet}
      violations={violations} selected={selection.id} onSelect={onSelect} onPick={choose} onSpan={i=>focusBridge(i)}/>}
    <div className="drawing-map" hidden={cad}>
    {available && <>
    <Viewer full requestRenderMode maximumRenderTimeChange={Infinity} baseLayer={false} terrainProvider={ellipsoid} sceneMode={SceneMode.SCENE2D}
      baseLayerPicker={false} geocoder={false} animation={false} timeline={false} homeButton={false}
      navigationHelpButton={false} fullscreenButton={false} sceneModePicker={false}
      selectionIndicator={false} infoBox={false}>
      <Background onWarning={setMapWarning} />
      <GroundPlane height={bridge?.ground} />
      <DemoSiteLayers {...siteLayers} />
      <Orbit cube={cube} active={is3D} technical={technical} points={target} selection={selection} command={command}
        frame={closeUp} bounds={closeUp?.bounds ?? (focused && extent?.url === bridgeUrl ? extent.sphere : undefined)}
        heading={focused ? besideBridge(focused.line) : undefined}/>
      {!is3D && !cad && <PlanCamera points={target} selection={selection} />}
      <RefreshModels wire={wire} layers={layers}/>
      <CutPreview models={[deck,road]} from={origin} at={cut ? section : undefined} side={side}
        level={level} deckZ={bridge?.height} roadZ={corridor?.height}/>
      <PickPlacement picker={picker}/>
      <Boundary area={area}/>
      <Obstacles items={obstacles} />
      {findings.map((f,i)=><Entity key={i} position={Cartesian3.fromDegrees(...f.lonlat,bridge?.ground)}
        point={{pixelSize:f.geometric_result==="intersects"?16:10,color:findingColors[f.geometric_result],
          outlineColor:Color.BLACK,outlineWidth:1,disableDepthTestDistance:Infinity}} />)}
      {anchor && <Entity position={Cartesian3.fromDegrees(...anchor)}
        point={{pixelSize:12,color:Color.YELLOW,disableDepthTestDistance:Infinity}} />}
      {bridge && bridgeUrl && bridgeMatrix && <Model key={bridgeUrl} url={bridgeUrl} modelMatrix={bridgeMatrix}
        upAxis={Axis.Z} forwardAxis={Axis.X} show={is3D && layers.bridge} color={technical ? Color.fromBytes(190,221,231) : bridgeTint}
        colorBlendMode={technical ? ColorBlendMode.MIX : ColorBlendMode.HIGHLIGHT} colorBlendAmount={.48}
        {...modelStyle} onClick={()=>choose(bridge.id)}
        onReady={model=>{
          setDeck(model);
          setExtent({url: bridgeUrl, sphere: BoundingSphere.clone(model.boundingSphere)});
          setBridgeMessage("Đã hiển thị cầu 3D.");
        }}
        onError={()=>setBridgeMessage("Không hiển thị được mô hình cầu 3D.")} />}
      {(is3D ? layers.line : planLine) && !technical && <Route drawing={drawing} points={points} is3D={is3D} />}
      {comparePoints && <Entity key={"compare"+is3D} polyline={{positions:comparePoints,width:4,clampToGround:is3D,zIndex:is3D?3:undefined,
        material:Color.fromCssColorString("#f47230")}} />}
      {/* GLB của pipeline đã theo Đông, Bắc, cao độ. Giữ nguyên trục trong hệ ENU. */}
      {corridor && <Model key={bridgeRoadUrl||corridor.url} url={bridgeRoadUrl||corridor.url} modelMatrix={corridor.matrix} show={is3D && layers.road} {...modelStyle}
        color={technical? Color.fromBytes(51,88,113) : Color.WHITE}
        colorBlendMode={technical?ColorBlendMode.MIX:ColorBlendMode.HIGHLIGHT} colorBlendAmount={.54} onClick={()=>choose("Thân đường")}
        upAxis={Axis.Z} forwardAxis={Axis.X} onError={modelFailed}
        onReady={item => {setRoad(item); setModelReady(true);}} />}
      {layers.errors && segments.map(({ v, line }) => {
        const active = v.id === selection.id;
        const color = active ? darkRed : red;
        return <Entity key={v.id+is3D} onClick={()=>{if (!picker) onSelect(v.id);}} position={line[Math.floor(line.length / 2)]}
          polyline={{ positions: is3D ? line : flat(v.geometry.coordinates, active ? 50 : 40), material: color, width: active ? 10 : 5,
            depthFailMaterial: is3D ? color : undefined }}
          ellipse={active?{semiMajorAxis:16,semiMinorAxis:16,material:Color.RED.withAlpha(.15),
            outline:true,outlineColor:darkRed,height:is3D?(v.geometry.coordinates[Math.floor(line.length/2)][2]??0):0}:undefined}
          point={{ pixelSize: active ? 22 : 13, color, outlineColor: Color.WHITE, outlineWidth: 2, disableDepthTestDistance: Infinity }}
          label={{ text: active ? v.rule_id+" · "+v.title+"\n"+(v.rule_id==="G-ROW"?"Ngoài vùng đã khoanh":comparison(v)) : v.id, font: "bold 14px sans-serif", showBackground: true,
            backgroundColor: darkRed, pixelOffset: new Cartesian2(0, active?-48:-22-(violations.indexOf(v)%3)*21), disableDepthTestDistance: Infinity }} />;
      })}
    </Viewer>
    {is3D && !picker && <div className="orientation" aria-label="Khối định hướng" role="group">
      <div ref={cube}>
        {(Object.keys(faces) as Array<keyof typeof faces>).map(face=>
          <button key={face} type="button" title={"Nhìn từ "+face.toLowerCase()} tabIndex={-1}
            onClick={()=>lookFrom(face)}>{face}</button>)}
      </div>
    </div>}
    </>}
    </div>
    {available && !cad && <div className="drawing-controls">
      {is3D && bridge && <button onClick={()=>focusBridge(null)}>Vừa cầu</button>}
      {is3D && frame && <>
        <select aria-label="Tập trung nhịp" value={focused ? spanIndex??"" : ""}
          onChange={e=>focusBridge(e.target.value==="" ? null : Number(e.target.value),command.angle)}>
          <option value="">Các nhịp</option>
          {spans.map((s,i)=><option key={i} value={i}>Nhịp {i+1} · {metres(s.to-s.from,2)} m</option>)}
        </select>
        <button onClick={()=>focusBridge(spanIndex,"quarter")}>Góc 3/4</button>
        <button onClick={()=>focusBridge(spanIndex,"side")}>Nhìn cạnh</button>
      </>}
      {is3D && <select aria-label="Hướng nhìn" value="" onChange={e=>lookFrom(e.target.value as keyof typeof faces)}>
        <option value="" disabled>Góc nhìn</option>
        {Object.keys(faces).map(key=><option key={key}>{key}</option>)}
      </select>}
      {technical && <button disabled={!canClip} aria-pressed={cut} onClick={()=>setClipping(!clipping)}>Cắt thử</button>}
      {technical && <button aria-pressed={wire} onClick={()=>setWire(!wire)}>Khung dây</button>}
      <details className="vis-layers"><summary>Lớp</summary>
        <div>{(Object.keys(names) as Array<keyof typeof names>).map(key=>
          <label key={key}><input type="checkbox" checked={key==="line" && !is3D ? planLine : layers[key]} onChange={()=>key==="line" && !is3D ? setPlanLine(!planLine) : setLayers({...layers,[key]:!layers[key]})}/>{names[key]}</label>)}</div>
      </details>
      <button className="p" data-testid="mode-toggle" onClick={() => set3D(!is3D)}>{is3D ? "2D" : "3D"}</button>
      <button className="s" onClick={()=>{onOverview();setCommand({fit:"road"});}}>Toàn tuyến</button>
      <DemoSiteControls state={siteLayers} onChange={next=>{
        setSiteLayers(next);
        setFocus({ bridge, selection, kind: next.buildings || next.metro ? "site" : focusKind === "bridge" ? "bridge" : null });
        if(next.buildings&&!siteLayers.buildings)set3D(true);
      }} />
    </div>}
    {(cad || technical) && end>start && <SectionTools id={id} drawing={drawing} bridge={bridge} start={start} end={end}
      current={{station,side}} marks={cuts} onMarks={setCuts} onChange={chooseCut}/>}
    <div className="vis-inspector" data-station={station}>
      {(technical || cad) && model.alignment.vertical.length>1 && station>=model.alignment.vertical[0].sta &&
        station<=model.alignment.vertical[model.alignment.vertical.length-1].sta &&
        <span>Cao độ {metres(profileAt(model.alignment.vertical,station).elev,3)} m</span>}
      <strong>{picked ?? selected?.v.id ?? bridge?.id ?? model.source.file ?? "Tuyến"}</strong>
      {selected && <span>{selected.v.title} · {selected.v.sta_from}–{selected.v.sta_to} m</span>}
      {closeUp && spanIndex!==null && spans[spanIndex] &&
        <span>Nhịp {spanIndex+1} · {metres(spans[spanIndex].from,2)} – {metres(spans[spanIndex].to,2)} m</span>}
      {technical && bridge && <span className="layer-key"><i/> Cầu <i/> Đường</span>}
      {is3D && <span>{touch ? "Một ngón xoay · Hai ngón dịch và thu phóng" : "Kéo trái xoay · Kéo phải dịch · Cuộn thu phóng"}</span>}
    </div>
    <div className="drawing-map-status" role="status">
      {!available && <span className="msg warning" role="alert">Không khởi tạo được WebGL. Vẫn xem được bản vẽ CAD 2D.</span>}
      {cut && <span className="msg warning">Cắt xem trước trên lưới 3D, chưa có biên cắt để đo.</span>}
      {technical && !canClip && <span className="msg warning">Thiếu đoạn thẳng có tọa độ, cao độ hoặc khai báo cầu khớp để cắt tại đây.</span>}
      {compare && <span className="msg info">Nét cam: tim tuyến của phương án. Nét xanh: bản đang xem.</span>}
      {picker && <span className="msg info">Đang chọn điểm đặt trên bản đồ.</span>}
      {is3D && bridge && bridgeMessage && <span className="msg info">{bridgeMessage}</span>}
      {is3D && bridge?.warnings && <span className="msg warning">{bridge.warnings}</span>}
      {is3D && !technical && bridge?.ground !== undefined && <span className="msg info">Mặt bản đồ đặt ở cao độ nền giả định {bridge.ground} m.</span>}
      {mapWarning && <span className="msg warning">{mapWarning}</span>}
      {is3D && (modelWarning ? <span className="msg warning">{modelWarning}</span>
        : !modelReady && <span className="msg info">Đang tải thân đường 3D…</span>)}
    </div>
  </>;
}


// Hai GLB cùng gốc tuyến và trục lưới. Chỉ tác động hiển thị, không sinh mặt cắt tính toán.
type GridPoint = ReturnType<typeof gridPoint>;
function CutPreview({ models: [deck,road], from, at, side, level, deckZ, roadZ }: {
  side: Side; level?: number; deckZ?: number; roadZ?: number;
  models: (GlbModel | undefined)[]; from: GridPoint; at: GridPoint;
}) {
  const { viewer } = useCesium();
  useEffect(()=>{
    if (!viewer) return;
    for (const [item,z0] of [[deck,deckZ],[road,roadZ]] as const) {
      if (!item || item.isDestroyed()) continue;
      if (!at || !from || (horizontal(side) && (level===undefined || z0===undefined))) {
        if (item.clippingPlanes) item.clippingPlanes.enabled=false;
        continue;
      }
      // Pháp tuyến chỉ về nửa được giữ. Tính cao độ theo gốc riêng của từng GLB.
      const heading=at.b+angle(side);
      const normal=horizontal(side) ? new Cartesian3(0,0,side==="up"?1:-1)
        : new Cartesian3(Math.sin(heading),Math.cos(heading),0);
      const distance=horizontal(side) ? (z0!-level!)*normal.z
        : -((at.x-from.x)*normal.x+(at.y-from.y)*normal.y);
      if (!item.clippingPlanes) {
        item.clippingPlanes = new ClippingPlaneCollection({
          planes: [new ClippingPlane(normal,distance)], edgeWidth: 1.5, edgeColor: Color.ORANGE,
        });
      } else {
        item.clippingPlanes.enabled=true;
        const plane=item.clippingPlanes.get(0);
        plane.normal=normal;
        plane.distance=distance;
      }
    }
    viewer.scene.requestRender();
  },[viewer,deck,road,side,level,deckZ,roadZ,at?.x,at?.y,at?.b,from?.x,from?.y]);
  return null;
}

/** Resium cập nhật thuộc tính mô hình mà không nhất thiết đánh thức vòng vẽ theo nhu cầu. */
function RefreshModels({wire, layers}: {wire: boolean; layers: object}) {
  const {viewer} = useCesium();
  useEffect(()=>{
    if (!viewer) return;
    const frame=requestAnimationFrame(()=>{if(!viewer.isDestroyed()) viewer.scene.requestRender();});
    return ()=>cancelAnimationFrame(frame);
  },[viewer,wire,layers]);
  return null;
}
