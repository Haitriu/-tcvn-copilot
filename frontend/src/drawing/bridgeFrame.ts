import { BoundingSphere, Cartesian3, type Camera } from "cesium";
import type { Drawing } from "./api";
import type { BridgeFile } from "./bridge";
import { spansOf, widthsAt } from "./CadSheet";

export type Frame = { points: Cartesian3[]; bounds: BoundingSphere; along: number };

/**
 * X-Bridge-Line lấy mẫu cách đều theo lý trình (infra/declare.centerline).
 * Chỉ dùng nội suy để định vị camera, không phát sinh hình học hay số đo.
 */
export function frameBridge(drawing: Drawing, bridge: BridgeFile | null, index: number | null): Frame | undefined {
  if (!bridge || bridge.line.length < 2) return;
  const spans = spansOf(bridge);
  if (!spans.length) return;
  const start = spans[0].from, end = spans[spans.length - 1].to;
  const from = index === null ? start : spans[index]?.from;
  const to = index === null ? end : spans[index]?.to;
  if (!(to > from)) return;
  const line = bridge.line.map(([x,y,z]) => Cartesian3.fromDegrees(x,y,z));
  const step = (end - start) / (line.length - 1);
  const stations = [from, ...line.map((_,i) => start + i * step).filter(s => s > from && s < to), to];
  const points: Cartesian3[] = [];
  for (const sta of stations) {
    const f = (sta-start)/step;
    const i = Math.min(Math.floor(f),line.length-2);
    const p = Cartesian3.lerp(line[i],line[i+1],f-i,new Cartesian3());
    const up = Cartesian3.normalize(p,new Cartesian3());
    const tangent = Cartesian3.subtract(line[i+1],line[i],new Cartesian3());
    const across = Cartesian3.cross(tangent,up,new Cartesian3());
    if (!Cartesian3.magnitudeSquared(across)) return;
    Cartesian3.normalize(across,across);
    const width = widthsAt(drawing,sta);
    if (!width) return;
    const z = bridge.line[i][2], next = bridge.line[i+1][2];
    const drop = bridge.ground !== undefined && z !== undefined && next !== undefined
      ? Math.max(0,z+(next-z)*(f-i)-bridge.ground) : 0;
    const depth = Math.max(drop,...spans.filter(s=>s.from<=sta && sta<=s.to).map(s=>s.deck_depth??0));
    for (const offset of [-width.left,width.right]) {
      const edge = Cartesian3.add(p,Cartesian3.multiplyByScalar(across,offset,new Cartesian3()),new Cartesian3());
      points.push(edge,Cartesian3.subtract(edge,Cartesian3.multiplyByScalar(up,depth,new Cartesian3()),new Cartesian3()));
    }
  }
  const a = bridge.line[0], b = bridge.line[bridge.line.length-1];
  const along = Math.atan2((b[0]-a[0])*Math.cos(a[1]*Math.PI/180),b[1]-a[1]);
  const bounds = BoundingSphere.fromPoints(points);
  return { points, bounds, along };
}

// Chiếu bao nhìn lên các trục camera. Góc mở 60° của Cesium ứng với cạnh dài.
// Chừa lề hiển thị cho hai đầu cầu, gồm cả phần ở gần camera hơn tâm.
export function fitProjection(camera: Camera, frame: Frame, aspect: number) {
  const tanX = Math.min(1,aspect)/Math.sqrt(3);
  const tanY = tanX/aspect;
  let range=0, width=0;
  for (const point of frame.points) {
    const d=Cartesian3.subtract(point,frame.bounds.center,new Cartesian3());
    const x=Math.abs(Cartesian3.dot(camera.rightWC,d)), y=Math.abs(Cartesian3.dot(camera.upWC,d));
    const forward=Cartesian3.dot(camera.directionWC,d);
    range=Math.max(range,1.10*Math.max(x/tanX,y/tanY)-forward,2-forward);
    width=Math.max(width,2.2*Math.max(x,y*aspect));
  }
  return { range, width };
}
