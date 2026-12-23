import { useEffect, useRef, type RefObject } from "react";
import { BoundingSphere, Cartesian3, Color, HeadingPitchRange, Matrix4, OrthographicFrustum, SceneMode } from "cesium";
import { useCesium } from "resium";

import { fitProjection, type Frame } from "./bridgeFrame";

const pole = Math.PI / 2 - 0.00001;
export const faces = {
  Trên: [0, -pole], Dưới: [0, pole], Trước: [0, 0], Sau: [Math.PI, 0],
  Trái: [Math.PI / 2, 0], Phải: [-Math.PI / 2, 0],
};
export type Command = { face?: keyof typeof faces; fit?: "bridge" | "road"; angle?: "quarter" | "side" };
type Pose = { center: Cartesian3; yaw: number; pitch: number; radius: number; zoom: number; projection?: {range: number; width: number}; ratio?: number; adjusted?: boolean };
const clamp = (x: number, a: number, b: number) => Math.max(a, Math.min(b, x));

/** Tâm trong hệ ECEF. Giữ hướng, độ phóng và tâm khi đổi phép chiếu. */
export function Orbit({ cube, active, technical, points, heading, command, bounds, selection, frame }: {
  cube: RefObject<HTMLDivElement>; active: boolean; technical: boolean; points: Cartesian3[]; heading?: number;
  frame?: Frame; command: Command; bounds?: BoundingSphere; selection: object;
}) {
  const { viewer } = useCesium();
  const state = useRef<{ pose: Pose; points: Cartesian3[]; selection: object; command: Command; bounds?: BoundingSphere }>();
  useEffect(() => {
    if (!viewer || !active || !points.length) return;
    const { scene, camera } = viewer;
    const canvas = scene.canvas;
    camera.cancelFlight();
    if (scene.mode !== SceneMode.SCENE3D) scene.morphTo3D(0);
    const control = scene.screenSpaceCameraController;
    const collision = control.enableCollisionDetection;
    control.enableInputs = false;
    control.enableCollisionDetection = false;
    scene.globe.show = !technical;
    const sky = [scene.skyAtmosphere, scene.skyBox, scene.sun, scene.moon];
    const visible = sky.map(item=>item?.show);
    const bg = scene.backgroundColor;
    if (technical) {
      sky.forEach(item=>{if(item) item.show=false;});
      scene.backgroundColor = Color.fromBytes(29,47,62);
    }
    // Kích thước được tính từ mô hình. Không cần đọc ngược bộ đệm độ sâu.
    if (technical) camera.frustum = new OrthographicFrustum({
      aspectRatio: canvas.clientWidth / Math.max(1,canvas.clientHeight), width: 1,
    });
    else camera.switchToPerspectiveFrustum();

    const old = state.current;
    const reset = !old || old.points !== points || old.selection !== selection || old.bounds !== bounds
      || (old.command !== command && command.fit);
    const sphere = bounds ?? BoundingSphere.fromPoints(points);
    const pose: Pose = reset ? {
      center: Cartesian3.clone(sphere.center), radius: Math.max(30, sphere.radius),
      yaw: heading ?? 0, pitch: heading === undefined ? -.85 : -.34, zoom: 1,
    } : old.pose;
    if (old?.command !== command && command.face) [pose.yaw, pose.pitch] = faces[command.face];
    if (old?.command !== command && command.face) {
      pose.adjusted = false;
      pose.projection = undefined;
    }
    if (frame && reset && command.angle) {
      pose.yaw = frame.along - (command.angle === "side" ? Math.PI/2 : .88);
      pose.pitch = command.angle === "side" ? 0 : -.46;
    }
    state.current = { pose, points, selection, command, bounds };
    const size = () => Math.max(1, Math.min(canvas.clientHeight, canvas.clientWidth));
    let fit = reset;
    function apply() {
      // Góc mở lớn nhất 60°. Tính theo cạnh ngắn để thấy cả hình cầu bao.
      if (!canvas.clientHeight || !canvas.clientWidth) return;
      // Giữ khoảng cách khi thanh công cụ đổi chiều cao sau lúc người dùng đã chỉnh góc.
      if (!pose.ratio || !pose.adjusted)
        pose.ratio = Math.max(canvas.clientHeight, canvas.clientWidth) / size();
      const ratio = pose.ratio;
      if (frame && !pose.adjusted) {
        camera.lookAt(pose.center, new HeadingPitchRange(pose.yaw,pose.pitch,pose.radius*3));
        camera.lookAtTransform(Matrix4.IDENTITY);
        pose.projection = fitProjection(camera,frame,canvas.clientWidth/canvas.clientHeight);
      }
      const distance = (pose.projection?.range ?? 1.08 * pose.radius * Math.hypot(1, ratio * Math.sqrt(3))) * pose.zoom;
      if (cube.current) cube.current.style.transform = `rotateX(${pose.pitch}rad) rotateY(${pose.yaw}rad)`;
      scene.globe.show = !technical && pose.pitch < 0;
      const offset = new HeadingPitchRange(pose.yaw, pose.pitch, distance);
      if (fit && !technical) {
        camera.flyToBoundingSphere(sphere, { duration: 0, offset });
      } else {
        camera.lookAt(pose.center, offset);
        camera.lookAtTransform(Matrix4.IDENTITY);
      }
      fit = false;
      if (camera.frustum instanceof OrthographicFrustum)
        camera.frustum.width = (pose.projection?.width ?? 2.16 * pose.radius * canvas.clientWidth / size()) * pose.zoom;
      scene.requestRender();
    }
    apply();
    const watch = new ResizeObserver(apply);
    watch.observe(canvas);
    // Khử răng cưa chiếm khoảng 40% thời gian vẽ. Đang kéo hoặc đang tải bản đồ thì tạm tắt, đứng yên thì vẽ lại cho nét.
    const samples = scene.msaaSamples;
    let settle = 0;
    const sharpen = () => {
      window.clearTimeout(settle);
      settle = 0;
      if (viewer.isDestroyed()) return;
      scene.msaaSamples = samples;
      scene.requestRender();
    };
    const busy = () => {
      window.clearTimeout(settle);
      scene.msaaSamples = 1;
      // Máy chậm vẽ một khung lâu hơn 250 ms: còn giữ chuột hoặc ngón tay thì chưa vẽ nét.
      settle = window.setTimeout(() => (pointers.size ? busy() : sharpen()), 250);
    };
    const stopTiles = scene.globe.tileLoadProgressEvent.addEventListener((waiting: number) => { if (waiting) busy(); });
    const pointers = new Map<number, PointerEvent>();
    const down = (e: PointerEvent) => {
      if (e.button !== 0 && e.button !== 2) return;
      pointers.set(e.pointerId, e);
      canvas.setPointerCapture(e.pointerId);
    };
    const end = (e: PointerEvent) => pointers.delete(e.pointerId);
    const move = (e: PointerEvent) => {
      const prev = pointers.get(e.pointerId);
      if (!prev) return;
      busy();
      pose.adjusted = true;
      pointers.set(e.pointerId, e);
      const second = [...pointers.values()].find(p => p.pointerId !== e.pointerId);
      const dx = e.clientX - prev.clientX, dy = e.clientY - prev.clientY;
      if (second || (e.buttons & 2)) {
        if (second) {
          const gap = (p: PointerEvent) => Math.max(1, Math.hypot(second.clientX-p.clientX, second.clientY-p.clientY));
          pose.zoom = clamp(pose.zoom * gap(prev) / gap(e), .015, 40);
        }
        const k = (camera.frustum instanceof OrthographicFrustum
          ? (camera.frustum.width ?? pose.radius*2) / canvas.clientWidth
          : 2*Cartesian3.distance(camera.positionWC,pose.center) / Math.sqrt(3) / Math.max(canvas.clientWidth,canvas.clientHeight)) / (second ? 2 : 1);
        for (const [axis, d] of [[camera.rightWC, -dx], [camera.upWC, dy]] as const)
          Cartesian3.add(pose.center, Cartesian3.multiplyByScalar(axis, k*d, new Cartesian3()), pose.center);
      } else {
        pose.yaw -= dx * .008;
        pose.pitch = clamp(pose.pitch + dy * .008, -pole, technical ? pole : -.04);
      }
      apply();
    };
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      busy();
      pose.adjusted = true;
      pose.zoom = clamp(pose.zoom * Math.exp(clamp(e.deltaY * (e.deltaMode ? .04 : .0014), -.65, .65)), .015, 40);
      apply();
    };
    const menu = (e: Event) => e.preventDefault();
    canvas.addEventListener("pointerdown", down);
    canvas.addEventListener("pointermove", move);
    canvas.addEventListener("lostpointercapture", end);
    canvas.addEventListener("wheel", wheel, { passive: false });
    canvas.addEventListener("contextmenu", menu);
    return () => {
      watch.disconnect();
      stopTiles();
      if (settle) sharpen();
      canvas.removeEventListener("pointerdown", down);
      canvas.removeEventListener("pointermove", move);
      canvas.removeEventListener("lostpointercapture", end);
      canvas.removeEventListener("wheel", wheel);
      canvas.removeEventListener("contextmenu", menu);
      if (viewer.isDestroyed()) return;
      control.enableInputs = true;
      control.enableCollisionDetection = collision;
      scene.globe.show = true;
      sky.forEach((item,i)=>{ if(item) item.show=visible[i] ?? true; });
      scene.backgroundColor = bg;
      camera.switchToPerspectiveFrustum();
    };
  }, [viewer, cube, frame, active, technical, points, heading, command, bounds, selection]);
  return null;
}
