import { useEffect, useState } from "react";
import { Cartesian2, Cartesian3, Cartographic, Color, LabelStyle, Math as GeoMath, Rectangle, SceneMode, ScreenSpaceEventHandler, ScreenSpaceEventType } from "cesium";
import { Entity, useCesium, Viewer } from "resium";
import { Background, supportsWebGL, Boundary } from "./MapViewer";
import { PlaceSearch } from "./PlaceSearch";
import type { XY } from "./trace";

// Tâm khung nhìn ban đầu, không phải biên hành chính.
const centers: Record<string,XY> = {
  "Hà Nam":[105.905,20.6], "Ninh Bình":[105.975,20.254], "Hà Nội":[105.84,21.03],
  "Bắc Giang":[106.19,21.28], "Đồng Nai":[106.82,10.95], "Long An":[106.41,10.54],
  "Bắc Ninh":[106.08,21.18], "Nghệ An":[105.68,18.68],
};
function Picker({province,onPoint,reset,focus}:{province:string;onPoint:(point:XY)=>void;reset:number;focus:Rectangle|null}){
  const {viewer}=useCesium();
  useEffect(()=>{
    if(!viewer)return;
    const [lon,lat]=centers[province];
    viewer.camera.setView({destination:Rectangle.fromDegrees(lon-.07,lat-.052,lon+.07,lat+.052)});
  },[viewer,province,reset]);
  useEffect(()=>{if(viewer&&focus)viewer.camera.setView({destination:focus});},[viewer,focus]);
  useEffect(()=>{
    if(!viewer)return;
    const handler=new ScreenSpaceEventHandler(viewer.scene.canvas);
    handler.setInputAction((e:ScreenSpaceEventHandler.PositionedEvent)=>{
      const p=viewer.camera.pickEllipsoid(e.position,viewer.scene.globe.ellipsoid);
      if(!p)return;
      const c=Cartographic.fromCartesian(p);
      onPoint([GeoMath.toDegrees(c.longitude),GeoMath.toDegrees(c.latitude)]);
    },ScreenSpaceEventType.LEFT_CLICK);
    return ()=>{handler.destroy();};
  },[viewer,onPoint]);
  return null;
}

// `line` là tim tuyến vẽ riêng khi các điểm bấm chỉ là mốc đặt, không phải đỉnh tuyến.
// `names` là các địa điểm người dùng đã nhắc tới, để tìm sẵn.
export function SiteMap({province,area,points,line,names,onPoint}:{province:string;names?:string[];area:XY[];points:XY[];line?:XY[];onPoint:(point:XY)=>void}){
  const [available]=useState(supportsWebGL);
  const [message,setMessage]=useState("");
  const [reset,setReset]=useState(0);
  const [focus,setFocus]=useState<Rectangle|null>(null);
  const marks=points.map(([x,y])=>Cartesian3.fromDegrees(x,y));
  const path=line?line.map(([x,y])=>Cartesian3.fromDegrees(x,y)):marks;
  function showLine(){
    const xs=line!.map(p=>p[0]),ys=line!.map(p=>p[1]);
    const [w,e,s,n]=[Math.min(...xs),Math.max(...xs),Math.min(...ys),Math.max(...ys)],pad=Math.max(e-w,n-s,.0005)*.35;
    setFocus(Rectangle.fromDegrees(w-pad,s-pad,e+pad,n+pad));
  }
  if(!available)return <p className="msg warning">Cần WebGL để vẽ trên bản đồ. Bạn vẫn có thể nhập tệp XML hoặc DXF.</p>;
  return <><PlaceSearch names={names} province={province} center={centers[province]} onFound={box=>setFocus(Rectangle.fromDegrees(...box))}/>
  <div className="drawing-map site-map">
    <Viewer full sceneMode={SceneMode.SCENE2D} baseLayer={false} baseLayerPicker={false}
      animation={false} timeline={false} geocoder={false} homeButton={false} navigationHelpButton={false}
      sceneModePicker={false} selectionIndicator={false} infoBox={false} fullscreenButton={false}>
      <Background onWarning={setMessage}/>
      <Picker province={province} onPoint={onPoint} reset={reset} focus={focus}/>
      <Boundary area={area}/>
      {path.length>1&&<Entity polyline={{positions:path,material:Color.DEEPSKYBLUE,depthFailMaterial:Color.DEEPSKYBLUE,width:5}}/>}
      {marks.map((p,i)=><Entity key={i} position={p} label={i&&i<marks.length-1?{text:String(i),font:"600 14px sans-serif",
        pixelOffset:new Cartesian2(0,-18),fillColor:Color.BLACK,outlineColor:Color.WHITE,outlineWidth:4,style:LabelStyle.FILL_AND_OUTLINE}:undefined} point={{color:Color.DEEPSKYBLUE,pixelSize:9,outlineWidth:2,outlineColor:Color.WHITE}}/>)}
    </Viewer>
    <div className="drawing-controls"><button className="s" onClick={()=>setReset(n=>n+1)}>Về {province}</button>
      {!!line?.length&&<button className="s" onClick={showLine}>Phóng tới tuyến</button>}</div>
    {message&&<div className="drawing-map-status"><span className="msg warning">{message}</span></div>}
  </div></>;
}
