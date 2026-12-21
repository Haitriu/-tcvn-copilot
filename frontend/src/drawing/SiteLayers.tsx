import { Cartesian3, Color, HeightReference } from "cesium";
import { Entity } from "resium";

const origin = [105.82,21.004] as const;
const ring = (x: number, y: number) =>
  Cartesian3.fromDegreesArray([x,y,x+.00016,y,x+.00016,y+.00012,x,y+.00012]);
const block = ring(origin[0],origin[1]);
const unknown = ring(origin[0]+.00022,origin[1]);
const rail = Cartesian3.fromDegreesArray([105.81965,21.00392,105.8201,21.0039,105.82062,21.00401]);
export const demoLayerBounds = [...block,...unknown,...rail];
export type SiteLayerState = { buildings:boolean; metro:boolean };

export function DemoSiteLayers({ buildings, metro }: SiteLayerState) {
  return <>
    {buildings && <>
      <Entity name="Khối nhà tổng hợp" polygon={{hierarchy:block, material:Color.ORANGE.withAlpha(.7),
        height:0, extrudedHeight:12, heightReference:HeightReference.RELATIVE_TO_GROUND,
        extrudedHeightReference:HeightReference.RELATIVE_TO_GROUND}}/>
      <Entity name="Đường bao tổng hợp, thiếu chiều cao" polyline={{
        positions:[...unknown,unknown[0]],width:3,clampToGround:true,material:Color.YELLOW,
      }}/>
    </>}
    {metro && <Entity name="Metro minh họa, không phải tim tuyến thật"
      polyline={{positions:rail,width:4,clampToGround:true,material:Color.MAGENTA}}/>}
  </>;
}

export function DemoSiteControls({ state, onChange }: {
  state:SiteLayerState; onChange:(next:SiteLayerState)=>void;
}) {
  return <details className="site-demo-controls">
    <summary>Lớp hiện trạng thử nghiệm</summary>
    <label><input type="checkbox" checked={state.buildings}
      onChange={e=>onChange({...state,buildings:e.target.checked})}/> Nhà 3D mẫu</label>
    <label><input type="checkbox" checked={state.metro}
      onChange={e=>onChange({...state,metro:e.target.checked})}/> Metro mẫu</label>
    <small>Nguồn: dữ liệu tổng hợp · Tạo 19/12/2026 · Không dùng để kiểm tĩnh không.</small>
    {state.buildings && <small>1 khối có chiều cao mẫu; 1 đường bao thiếu chiều cao.</small>}
    {state.metro && <small>Metro minh họa, không phải tim tuyến thật.</small>}
  </details>;
}
