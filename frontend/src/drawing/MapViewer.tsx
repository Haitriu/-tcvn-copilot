/// <reference types="vite/client" />
import { memo, useCallback, useEffect, useMemo, useState } from "react";
import {
  Axis, BoundingSphere, Cartographic, Cartesian2, Cartesian3, Color, createWorldImageryAsync, createWorldTerrainAsync,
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

function Camera({ points, is3D, selection, heading }: { points: Cartesian3[]; is3D: boolean; selection: Props["selection"]; heading?: number }) {
  const { viewer } = useCesium();
  useEffect(() => {
    if (!viewer || !points.length) return;
    const { scene, camera } = viewer;
    camera.cancelFlight();
    if (is3D && scene.mode !== SceneMode.SCENE3D) scene.morphTo3D(0);
    if (!is3D && scene.mode !== SceneMode.SCENE2D) scene.morphTo2D(0);
    const bounds = BoundingSphere.fromPoints(points);
    const aspect = scene.canvas.clientWidth / scene.canvas.clientHeight;
    // 2D dùng bề rộng khung nhìn, 3D dùng khoảng cách từ camera đến tâm.
    const beside = is3D && heading !== undefined;
    const scale = beside ? 2.5 * Math.max(1, 1 / aspect) : is3D ? 3.3 * Math.max(aspect, 1 / aspect) : 2.6 * Math.max(1, aspect);
    const range = Math.max(180, bounds.radius * scale);
    camera.flyToBoundingSphere(bounds, {
      duration: selection.id || selection.at ? 1 : 0,
      offset: new HeadingPitchRange(beside ? heading : 0, beside ? -0.3 : -0.85, range),
    });
  }, [viewer, points, is3D, selection, heading]);
  return null;
}

/** Nét bám mặt đất bị đứt quãng ở 2D. Nhìn thẳng từ trên xuống thì độ cao không đổi vị trí, chỉ quyết định nét nào nằm trên. */
function flat(line: Position[], level: number) {
  return line.map(([lon, lat]) => Cartesian3.fromDegrees(lon, lat, level));
}

const Route = memo(function Route({ drawing, points, is3D }: { drawing: Drawing; points: Cartesian3[]; is3D: boolean }) {
  const plan = useMemo(() => flat(drawing.centerline.coordinates, 20), [drawing]);
  return <>
    <Entity key={String(is3D)} polyline={{ positions: is3D ? points : plan, width: 4, clampToGround: is3D, material: Color.DEEPSKYBLUE }} />
    {drawing.km_posts.map(post => <Entity key={post.station} position={position(post.coordinates)}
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
  return <div className="drawing-map" data-testid="drawing-viewer">
    {available ? <Scene {...props} /> : <p className="msg warning" role="alert">
      Không khởi tạo được WebGL. Hãy bật tăng tốc đồ họa và tải lại trang để xem bản đồ.
      Bạn vẫn có thể xem vi phạm và xuất phiếu.
    </p>}
  </div>;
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

function Scene({ id, drawing, violations, selection, onOverview, area, onSelect, picker, anchor, bridge, obstacles, findings, compare }: Props) {
  const [is3D, set3D] = useState(false);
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
    if (!bridge) {setBridgeUrl("");setBridgeRoadUrl("");setBridgeMessage("");return;}
    const url = URL.createObjectURL(bridge.blob), roadUrl = bridge.road ? URL.createObjectURL(bridge.road) : "";
    setBridgeRoadUrl(roadUrl);
    setBridgeUrl(url);setBridgeMessage("Đang hiển thị cầu 3D…");set3D(true);
    return ()=>{URL.revokeObjectURL(url);if(roadUrl)URL.revokeObjectURL(roadUrl);};
  },[bridge]);
  const [siteLayers,setSiteLayers] = useState<SiteLayerState>({buildings:false,metro:false});
  const [mapWarning, setMapWarning] = useState("");
  const [modelWarning, setModelWarning] = useState("");
  const [modelReady, setModelReady] = useState(false);
  const [corridor, setCorridor] = useState<{ url: string; matrix: Matrix4 }>();
  const points = useMemo(() => drawing.centerline.coordinates.map(position), [drawing]);
  const comparePoints = useMemo(() => compare && (is3D ? compare.map(position) : flat(compare, 30)), [compare, is3D]);
  const segments = useMemo(() => violations.map(v => ({ v, line: v.geometry.coordinates.map(position) })), [violations]);
  const selected = segments.find(({ v }) => v.id === selection.id);
  const at = useMemo(() => selection.at ? [Cartesian3.fromDegrees(...selection.at)] : null, [selection]);
  const modelFailed = useCallback(() => setModelWarning("Không hiển thị được thân đường 3D."), []);
  const { model } = drawing;

  useEffect(() => {
    setCorridor(undefined); setModelReady(false); setModelWarning("");
    if (model.alignment.vertical.length < 2 || !model.typical_sections.length) {
      setModelWarning("Thiếu trắc dọc hoặc mặt cắt ngang để dựng thân đường 3D.");
      return;
    }
    const controller = new AbortController();
    let url: string | undefined;
    void fetchCorridor(id, controller.signal).then(({ lon, lat, height, blob, convergence }) => {
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(blob);
      setCorridor({ url, matrix: gridFrame(lon, lat, height, convergence) });
    }).catch(() => {
      if (!controller.signal.aborted) setModelWarning("Không tải được mô hình thân đường.");
    });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [id, model]);

  return <>
    <Viewer full baseLayer={false} terrainProvider={ellipsoid} sceneMode={SceneMode.SCENE2D}
      baseLayerPicker={false} geocoder={false} animation={false} timeline={false} homeButton={false}
      navigationHelpButton={false} fullscreenButton={false} sceneModePicker={false}
      selectionIndicator={false} infoBox={false}>
      <Background onWarning={setMapWarning} />
      <GroundPlane height={bridge?.ground} />
      <DemoSiteLayers {...siteLayers} />
      <Camera points={(focusKind === "bridge" ? bridgeFocus : null) ?? (focusKind === "site" ? demoLayerBounds : null) ?? at ?? selected?.line ?? points} is3D={is3D} selection={selection}
        heading={focusKind === "bridge" && bridge ? besideBridge(bridge.line) : undefined} />
      <PickPlacement picker={picker}/>
      <Boundary area={area}/>
      <Obstacles items={obstacles} />
      {findings.map((f,i)=><Entity key={i} position={Cartesian3.fromDegrees(...f.lonlat,bridge?.ground)}
        point={{pixelSize:f.geometric_result==="intersects"?16:10,color:findingColors[f.geometric_result],
          outlineColor:Color.BLACK,outlineWidth:1,disableDepthTestDistance:Infinity}} />)}
      {anchor && <Entity position={Cartesian3.fromDegrees(...anchor)}
        point={{pixelSize:12,color:Color.YELLOW,disableDepthTestDistance:Infinity}} />}
      {bridge && bridgeUrl && bridgeMatrix && <Model key={bridgeUrl} url={bridgeUrl} modelMatrix={bridgeMatrix}
        upAxis={Axis.Z} forwardAxis={Axis.X} show={is3D} color={bridgeTint}
        onReady={()=>setBridgeMessage("Đã hiển thị cầu 3D.")}
        onError={()=>setBridgeMessage("Không hiển thị được mô hình cầu 3D.")} />}
      <Route drawing={drawing} points={points} is3D={is3D} />
      {comparePoints && <Entity key={"compare"+is3D} polyline={{positions:comparePoints,width:4,clampToGround:is3D,zIndex:is3D?3:undefined,
        material:Color.fromCssColorString("#f47230")}} />}
      {/* GLB của pipeline đã theo Đông, Bắc, cao độ. Giữ nguyên trục trong hệ ENU. */}
      {corridor && <Model key={bridgeRoadUrl||corridor.url} url={bridgeRoadUrl||corridor.url} modelMatrix={corridor.matrix} show={is3D}
        upAxis={Axis.Z} forwardAxis={Axis.X} onError={modelFailed}
        onReady={() => setModelReady(true)} />}
      {segments.map(({ v, line }) => {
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
    <div className="drawing-controls">
      <button className="p" data-testid="mode-toggle" onClick={() => set3D(!is3D)}>{is3D ? "2D" : "3D"}</button>
      <button className="s" onClick={onOverview}>Toàn tuyến</button>
      <DemoSiteControls state={siteLayers} onChange={next=>{
        setSiteLayers(next);
        setFocus({ bridge, selection, kind: next.buildings || next.metro ? "site" : focusKind === "bridge" ? "bridge" : null });
        if(next.buildings&&!siteLayers.buildings)set3D(true);
      }} />
    </div>
    <div className="drawing-map-status" role="status">
      {compare && <span className="msg info">Nét cam: tim tuyến của phương án. Nét xanh: bản đang xem.</span>}
      {picker && <span className="msg info">Đang chọn điểm đặt trên bản đồ.</span>}
      {is3D && bridge && bridgeMessage && <span className="msg info">{bridgeMessage}</span>}
      {is3D && bridge?.warnings && <span className="msg warning">{bridge.warnings}</span>}
      {is3D && bridge?.ground !== undefined && <span className="msg info">Mặt bản đồ đặt ở cao độ nền giả định {bridge.ground} m.</span>}
      {mapWarning && <span className="msg warning">{mapWarning}</span>}
      {is3D && (modelWarning ? <span className="msg warning">{modelWarning}</span>
        : !modelReady && <span className="msg info">Đang tải thân đường 3D…</span>)}
    </div>
  </>;
}
