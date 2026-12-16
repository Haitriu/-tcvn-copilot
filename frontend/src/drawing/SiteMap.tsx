import { useEffect, useState } from "react";
import { Cartesian3, Cartographic, Color, Math as GeoMath, Rectangle, SceneMode, ScreenSpaceEventHandler, ScreenSpaceEventType } from "cesium";
import { Entity, useCesium, Viewer } from "resium";
import { Background, supportsWebGL, Boundary } from "./MapViewer";
import type { XY } from "./trace";

// Tâm khung nhìn ban đầu, không phải biên hành chính.
const centers: Record<string,XY> = {
  "Hà Nam":[105.905,20.6], "Ninh Bình":[105.975,20.254], "Hà Nội":[105.84,21.03],
  "Bắc Giang":[106.19,21.28], "Đồng Nai":[106.82,10.95], "Long An":[106.41,10.54],
  "Bắc Ninh":[106.08,21.18], "Nghệ An":[105.68,18.68],
};
function Picker({province,onPoint,reset}:{province:string;onPoint:(point:XY)=>void;reset:number}){
  const {viewer}=useCesium();
  useEffect(()=>{
    if(!viewer)return;
    const [lon,lat]=centers[province];
    viewer.camera.setView({destination:Rectangle.fromDegrees(lon-.07,lat-.052,lon+.07,lat+.052)});
  },[viewer,province,reset]);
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

export function SiteMap({province,area,points,onPoint}:{province:string;area:XY[];points:XY[];onPoint:(point:XY)=>void}){
  const [available]=useState(supportsWebGL);
  const [message,setMessage]=useState("");
  const [reset,setReset]=useState(0);
  const path=points.map(([x,y])=>Cartesian3.fromDegrees(x,y));
  if(!available)return <p className="msg warning">Cần WebGL để vẽ trên bản đồ. Bạn vẫn có thể nhập tệp XML hoặc DXF.</p>;
  return <div className="drawing-map site-map">
    <Viewer full sceneMode={SceneMode.SCENE2D} baseLayer={false} baseLayerPicker={false}
      animation={false} timeline={false} geocoder={false} homeButton={false} navigationHelpButton={false}
      sceneModePicker={false} selectionIndicator={false} infoBox={false} fullscreenButton={false}>
      <Background onWarning={setMessage}/>
      <Picker province={province} onPoint={onPoint} reset={reset}/>
      <Boundary area={area}/>
      {path.length>1&&<Entity polyline={{positions:path,material:Color.DEEPSKYBLUE,width:5,clampToGround:true}}/>}
      {path.map((p,i)=><Entity key={i} position={p} point={{color:Color.DEEPSKYBLUE,pixelSize:9,outlineWidth:2,outlineColor:Color.WHITE}}/>)}
    </Viewer>
    <div className="drawing-controls"><button className="s" onClick={()=>setReset(n=>n+1)}>Về {province}</button></div>
    {message&&<div className="drawing-map-status"><span className="msg warning">{message}</span></div>}
  </div>;
}
