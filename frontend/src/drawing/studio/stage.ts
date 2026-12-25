// Sân khấu 3D của xưởng: dựng hình, chọn, kéo, cắt, đo, phân rã, tô màu và lái thử. Không biết gì về React.
// Trục X là Đông, Y là Bắc, Z hướng lên (m), gốc ở đầu tuyến, đúng như máy chủ gửi.
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { toCreasedNormals } from "three/addons/utils/BufferGeometryUtils.js";
import { boxUv, heat, makeMaterials, vehicle, type Materials } from "./look";
import { floats, indices, vn, type PathPoint, type Piece, type StudioModel, type XYZ } from "./model";

export type Handle = { type: "joint"; index: number } | { type: "depth"; index: number };
export type Cut = { axis: "across" | "along" | "level"; at: number; flip: boolean };
export type Field = {
  sta: number[]; sag: number[]; value: number[]; top: number; scale: number; truck: number | null;
};
export type View = "iso" | "top" | "bottom" | "left" | "right" | "start" | "end";
type Hooks = {
  onPick: (id: string | null) => void;
  onHandle: (handle: Handle, value: number, phase: "move" | "end") => void;
  onMeasure: (points: XYZ[]) => void;
  onDrive: (station: number) => void;
};
type Part = {
  piece?: Piece; id: string; source: string; group: THREE.Group; mesh: THREE.Mesh; cut?: THREE.Mesh; edges?: THREE.LineSegments;
  look: THREE.Material; stations: Float32Array; edgeStations?: Float32Array; base: Float32Array; edgeBase?: Float32Array; bent: boolean;
};

const UP = new THREE.Vector3(0, 0, 1);
const LIFT: Record<string, number> = { deck: 7, cap: 3.5, stem: 0, abutment: 0, approach: 0, barrier: 11, footing: -5, pile: -11 };
const vec = (p: XYZ) => new THREE.Vector3(...p);
const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

function release(root: THREE.Object3D, materials = false) {
  root.traverse(o => {
    const mesh = o as THREE.Mesh;
    mesh.geometry?.dispose();
    if (materials) for (const m of [mesh.material].flat()) { (m as THREE.MeshBasicMaterial)?.map?.dispose(); m?.dispose(); }
  });
}

export class Stage {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(42, 1, .5, 6000);
  private controls: OrbitControls;
  private clips: THREE.Plane[] = [];
  private materials: Materials;
  private sun = new THREE.DirectionalLight(0xfff1da, 3.3);
  private parts = new Map<string, Part>();
  private world = new THREE.Group();     // các bộ phận cầu
  private ground = new THREE.Group();
  private tiles = new THREE.Group();
  private handles = new THREE.Group();
  private marks = new THREE.Group();     // thước đo
  private cars = new THREE.Group();
  private reference?: THREE.Object3D;
  private labels: { el: HTMLElement; at: THREE.Vector3; mode: "span" | "measure" | "drag" }[] = [];
  private overlay = document.createElement("div");
  private tip = document.createElement("div");
  private cube: { el: HTMLElement; right: THREE.Vector3; up: THREE.Vector3; out: THREE.Vector3; view: View }[] = [];
  private model?: StudioModel;
  private frame = 0;
  private last = 0;
  private flight?: { from: THREE.Vector3; to: THREE.Vector3; look: THREE.Vector3; gaze: THREE.Vector3; t: number };
  private watch: ResizeObserver;
  private stop = new AbortController();
  private selected: string | null = null;
  private hovered: string | null = null;
  private hidden = new Set<string>();
  private built: Set<string> | null = null;
  private xray = false;
  private exploded = 0;
  private editing = false;
  private measuring = false;
  private points: THREE.Vector3[] = [];
  private field: Field | null = null;
  private groundMode: "map" | "plain" | "clear" = "map";
  private tilesKey = "";
  private drive: { at: number; speed: number; lane: number; inside: boolean } | null = null;
  private truck?: THREE.Group;
  private glow = new THREE.MeshStandardMaterial();
  private warm = new THREE.MeshStandardMaterial();
  private depths: (number | null)[] = [];
  private disposed = false;

  constructor(private host: HTMLElement, private hooks: Hooks) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    const r = this.renderer;
    r.shadowMap.enabled = true;
    r.shadowMap.type = THREE.PCFSoftShadowMap;
    r.shadowMap.autoUpdate = false;
    r.toneMapping = THREE.ACESFilmicToneMapping;
    r.toneMappingExposure = 1.05;
    r.localClippingEnabled = true;
    r.domElement.setAttribute("aria-label", "Mô hình cầu 3D. Kéo để xoay, chụm hai ngón để phóng, chạm để chọn bộ phận.");
    r.domElement.tabIndex = 0;
    this.overlay.className = "studio-labels";
    this.tip.className = "studio-tip";
    this.tip.hidden = true;
    host.append(r.domElement, this.overlay);
    this.overlay.append(this.tip);
    this.materials = makeMaterials(this.clips);
    this.camera.up.copy(UP);
    this.controls = new OrbitControls(this.camera, r.domElement);
    Object.assign(this.controls, { enableDamping: !still(), dampingFactor: .12, maxPolarAngle: Math.PI * .93, minDistance: 3, maxDistance: 2500, zoomToCursor: true });
    this.controls.addEventListener("change", () => this.wake());
    this.controls.addEventListener("start", () => { this.flight = undefined; });
    this.scene.background = this.sky();
    this.scene.fog = new THREE.Fog(0xdde8ef, 700, 2600);
    const pmrem = new THREE.PMREMGenerator(r);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), .04).texture;
    this.scene.environmentIntensity = .42;
    pmrem.dispose();
    this.sun.castShadow = true;
    this.sun.shadow.bias = -.0004;
    this.sun.shadow.normalBias = .12;
    this.scene.add(new THREE.HemisphereLight(0xdcecff, 0x8a8674, .55), this.sun, this.sun.target, this.world, this.ground, this.handles, this.marks, this.cars);
    this.ground.add(this.tiles);
    this.listen();
    this.watch = new ResizeObserver(() => this.resize());
    this.watch.observe(host);
    this.resize();
  }

  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.frame);
    this.stop.abort();
    this.watch.disconnect();
    this.controls.dispose();
    release(this.scene, true);
    Object.values(this.materials).forEach(m => m.dispose());
    [this.glow, this.warm, ...this.ghosts.values()].forEach(m => m.dispose());
    this.scene.environment?.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.host.replaceChildren();
  }

  private sky() {
    const canvas = document.createElement("canvas");
    canvas.width = 2; canvas.height = 256;
    const c = canvas.getContext("2d")!, g = c.createLinearGradient(0, 0, 0, 256);
    g.addColorStop(0, "#8fbbdd"); g.addColorStop(.6, "#dbe8f0"); g.addColorStop(1, "#eef2f3");
    c.fillStyle = g; c.fillRect(0, 0, 2, 256);
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    return texture;
  }

  // --- Vẽ -----------------------------------------------------------------------------------------

  wake = () => { if (!this.frame && !this.disposed) this.frame = requestAnimationFrame(this.draw); };
  private shade() { this.renderer.shadowMap.needsUpdate = true; this.wake(); }

  private resize() {
    const { clientWidth: w, clientHeight: h } = this.host;
    if (!w || !h) return;
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.renderer.setSize(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.wake();
  }

  private draw = (now: number) => {
    this.frame = 0;
    const dt = Math.min(.1, (now - (this.last || now)) / 1000);
    this.last = now;
    let more = false;
    if (this.drive) { this.steer(dt); more = true; }
    else if (this.flight) {
      const f = this.flight;
      f.t = Math.min(1, f.t + (dt || .016) / .45);
      const k = 1 - (1 - f.t) ** 3;
      this.camera.position.lerpVectors(f.from, f.to, k);
      this.controls.target.lerpVectors(f.gaze, f.look, k);
      if (f.t >= 1) this.flight = undefined;
      this.controls.update();
      more = !!this.flight;
    } else more = this.controls.update(dt || .016);
    for (const h of this.handles.children) h.scale.setScalar(Math.max(.2, this.camera.position.distanceTo(h.position) * .0085));
    this.renderer.render(this.scene, this.camera);
    this.place();
    if (more) this.wake(); else this.last = 0;
  };

  /** Đưa nhãn và khối định hướng theo máy ảnh. */
  private place() {
    const { clientWidth: w, clientHeight: h } = this.host, p = new THREE.Vector3();
    const used: [number, number][] = [];
    for (const { el, at, mode } of this.labels) {
      p.copy(at).project(this.camera);
      const x = (p.x + 1) / 2 * w, y = (1 - p.y) / 2 * h;
      // Nhãn nhịp chồng lên nhau thì bỏ bớt, số đo thì luôn hiện.
      const crowded = mode === "span" && used.some(([a, b]) => Math.abs(a - x) < 58 && Math.abs(b - y) < 22);
      el.hidden = p.z > 1 || crowded;
      if (el.hidden) continue;
      used.push([x, y]);
      el.style.transform = `translate(-50%,-50%) translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`;
    }
    const [right, up, back] = [0, 1, 2].map(i => new THREE.Vector3().setFromMatrixColumn(this.camera.matrixWorld, i));
    const css = (v: THREE.Vector3) => [v.dot(right), -v.dot(up), v.dot(back)];
    for (const face of this.cube) {
      const a = css(face.right), b = css(face.up).map(n => -n), c = css(face.out);
      face.el.style.transform = `matrix3d(${[...a, 0, ...b, 0, ...c, 0, ...c.map(n => n * 32), 1].map(n => n.toFixed(5)).join(",")})`;
    }
  }

  // --- Mô hình ------------------------------------------------------------------------------------

  setModel(model: StudioModel) {
    const first = !this.model;
    this.model = model;
    const keep = new Set<string>();
    for (const piece of model.pieces) { keep.add(piece.id); this.put(piece.id, piece.positions + piece.indices, piece, this.materials[piece.material as "concrete"] ?? this.materials.concrete, piece); }
    for (const layer of model.layers) { keep.add("layer/" + layer.name); this.put("layer/" + layer.name, layer.positions + layer.indices, layer, this.materials[layer.name]); }
    for (const [id, part] of this.parts) if (!keep.has(id)) { this.world.remove(part.group); release(part.group); this.parts.delete(id); }
    if (this.selected && !keep.has(this.selected)) this.selected = null;
    this.floor();
    this.light();
    this.apply();
    if (first) { this.compass(); this.look("iso", null, false); }
  }

  private put(id: string, source: string, data: { positions: string; indices: string }, look: THREE.Material, piece?: Piece) {
    const old = this.parts.get(id);
    if (old?.source === source) { old.piece = piece; return; }
    if (old) { this.world.remove(old.group); release(old.group); }
    const raw = new THREE.BufferGeometry();
    raw.setAttribute("position", new THREE.BufferAttribute(floats(data.positions), 3));
    raw.setIndex(new THREE.BufferAttribute(indices(data.indices), 1));
    const geometry = toCreasedNormals(raw, .6);
    boxUv(geometry);
    const group = new THREE.Group(), mesh = new THREE.Mesh(geometry, look);
    mesh.castShadow = !!piece; mesh.receiveShadow = true; mesh.userData.id = id;
    group.add(mesh);
    const position = geometry.getAttribute("position") as THREE.BufferAttribute;
    const part: Part = { piece, id, source, group, mesh, look, stations: this.stationsOf(position), base: position.array.slice() as Float32Array, bent: false };
    if (piece) {
      part.cut = new THREE.Mesh(geometry, this.materials.cut);
      part.edges = new THREE.LineSegments(new THREE.EdgesGeometry(raw, 24), this.materials.edge);
      const lines = part.edges.geometry.getAttribute("position") as THREE.BufferAttribute;
      part.edgeStations = this.stationsOf(lines);
      part.edgeBase = lines.array.slice() as Float32Array;
      group.add(part.cut, part.edges);
    }
    raw.dispose();
    this.parts.set(id, part);
    this.world.add(group);
  }

  /** Lý trình của từng đỉnh: chân đường vuông góc xuống tim tuyến. */
  private stationsOf(points: THREE.BufferAttribute) {
    const path = this.model!.path, out = new Float32Array(points.count), seen = new Map<string, number>();
    for (let i = 0; i < points.count; i++) {
      const x = points.getX(i), y = points.getY(i), key = x.toFixed(2) + "," + y.toFixed(2);
      let sta = seen.get(key);
      if (sta === undefined) {
        let best = Infinity;
        sta = 0;
        for (let k = 1; k < path.length; k++) {
          const [ax, ay] = path[k - 1].at, [bx, by] = path[k].at, dx = bx - ax, dy = by - ay;
          const t = Math.min(1, Math.max(0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1)));
          const d = (x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2;
          if (d < best) { best = d; sta = path[k - 1].sta + t * (path[k].sta - path[k - 1].sta); }
        }
        seen.set(key, sta);
      }
      out[i] = sta;
    }
    return out;
  }

  private at(sta: number): PathPoint & { point: THREE.Vector3; along: THREE.Vector3; right: THREE.Vector3 } {
    const path = this.model!.path;
    let i = path.findIndex(p => p.sta >= sta);
    i = i < 0 ? path.length - 1 : Math.max(1, i);
    const a = path[i - 1] ?? path[0], b = path[i] ?? a, t = b.sta > a.sta ? Math.min(1, Math.max(0, (sta - a.sta) / (b.sta - a.sta))) : 0;
    const angle = THREE.MathUtils.degToRad(a.bearing + (((b.bearing - a.bearing + 540) % 360) - 180) * t);
    return {
      sta, bearing: THREE.MathUtils.radToDeg(angle), at: b.at, point: vec(a.at).lerp(vec(b.at), t),
      along: new THREE.Vector3(Math.sin(angle), Math.cos(angle), 0), right: new THREE.Vector3(Math.cos(angle), -Math.sin(angle), 0),
    };
  }

  private frameAxes() {
    const { joints } = this.model!, a = vec(joints[0].at), b = vec(joints[joints.length - 1].at);
    const along = b.clone().sub(a).setZ(0).normalize();
    return { middle: a.add(b).multiplyScalar(.5), along, right: new THREE.Vector3(along.y, -along.x, 0) };
  }

  /** Các đỉnh đang thấy, để đưa máy ảnh vừa khít. */
  private cloud(ids: string[] | null) {
    const out: THREE.Vector3[] = [];
    for (const { id, piece, group, base } of this.parts.values()) {
      if (!piece || !group.visible || (ids ? !ids.includes(id) : piece.kind === "pile" && this.groundMode !== "clear" && !this.exploded)) continue;
      const step = 3 * Math.max(1, Math.floor(base.length / 3 / 600));
      for (let i = 0; i < base.length; i += step) out.push(new THREE.Vector3(base[i], base[i + 1], base[i + 2]).add(group.position));
    }
    if (this.reference && !ids) {
      const { min, max } = new THREE.Box3().setFromObject(this.reference);
      for (let i = 0; i < 8; i++) out.push(new THREE.Vector3(i & 1 ? max.x : min.x, i & 2 ? max.y : min.y, i & 4 ? max.z : min.z));
    }
    return out;
  }

  private light() {
    const box = new THREE.Box3();
    for (const part of this.parts.values()) if (part.piece) box.expandByObject(part.mesh);
    if (box.isEmpty()) return;
    const sphere = box.getBoundingSphere(new THREE.Sphere()), r = sphere.radius + 25;
    const { along, right } = this.frameAxes();
    this.sun.target.position.copy(sphere.center);
    this.sun.position.copy(sphere.center).addScaledVector(right, r * .75).addScaledVector(along, -r * .45).addScaledVector(UP, r * 1.15);
    const s = this.sun.shadow;
    s.mapSize.setScalar(matchMedia("(max-width: 800px)").matches ? 2048 : 4096);
    Object.assign(s.camera, { left: -r, right: r, top: r, bottom: -r, near: 1, far: r * 3.2 });
    s.camera.updateProjectionMatrix();
    this.shade();
  }

  // --- Nền và bản đồ ------------------------------------------------------------------------------

  private floorLevel() {
    if (this.model!.ground !== null) return this.model!.ground;
    let low = Infinity;
    for (const { piece, base } of this.parts.values())
      if (piece && piece.kind !== "pile" && piece.kind !== "footing") for (let i = 2; i < base.length; i += 3) low = Math.min(low, base[i]);
    return Number.isFinite(low) ? low : 0;
  }

  private floor() {
    const { middle } = this.frameAxes(), z = this.floorLevel();
    let plain = this.ground.getObjectByName("plain") as THREE.Mesh | undefined;
    if (!plain) {
      plain = new THREE.Mesh(new THREE.CircleGeometry(2600, 48), new THREE.MeshStandardMaterial({ color: 0x93a583, roughness: 1 }));
      plain.name = "plain"; plain.receiveShadow = true;
      this.ground.add(plain);
    }
    plain.position.set(middle.x, middle.y, z - .06);
    this.tiles.position.z = z - .02;
    this.map();
  }

  setGround(mode: "map" | "plain" | "clear") {
    this.groundMode = mode;
    this.apply();
    this.map();
  }

  /** Ảnh nền OpenStreetMap quanh cầu, xoay theo trục Bắc lưới chiếu như mô hình. Không tải được thì còn nền trơn. */
  private map() {
    if (this.groundMode !== "map" || !this.model) return;
    const [lon0, lat0] = this.model.origin, phi = THREE.MathUtils.degToRad(lat0), c = THREE.MathUtils.degToRad(this.model.convergence);
    const perLat = 111132.92 - 559.82 * Math.cos(2 * phi) + 1.175 * Math.cos(4 * phi), perLon = 111412.84 * Math.cos(phi) - 93.5 * Math.cos(3 * phi);
    const local = (lon: number, lat: number) => {
      const e = (lon - lon0) * perLon, n = (lat - lat0) * perLat;
      return [e * Math.cos(c) - n * Math.sin(c), e * Math.sin(c) + n * Math.cos(c)];
    };
    const { middle } = this.frameAxes(), joints = this.model.joints;
    const reach = vec(joints[0].at).distanceTo(vec(joints[joints.length - 1].at)) / 2 + 160;
    const east = middle.x * Math.cos(c) + middle.y * Math.sin(c), north = -middle.x * Math.sin(c) + middle.y * Math.cos(c);
    const lon = lon0 + east / perLon, lat = lat0 + north / perLat;
    const zoom = reach < 400 ? 18 : reach < 900 ? 17 : 16, n = 2 ** zoom;
    const tx = (l: number) => (l + 180) / 360 * n;
    const ty = (l: number) => (1 - Math.asinh(Math.tan(THREE.MathUtils.degToRad(l))) / Math.PI) / 2 * n;
    const lonOf = (x: number) => x / n * 360 - 180, latOf = (y: number) => THREE.MathUtils.radToDeg(Math.atan(Math.sinh(Math.PI * (1 - 2 * y / n))));
    const x0 = Math.floor(tx(lon - reach / perLon)), x1 = Math.floor(tx(lon + reach / perLon));
    const y0 = Math.floor(ty(lat + reach / perLat)), y1 = Math.floor(ty(lat - reach / perLat));
    const key = [zoom, x0, x1, y0, y1, lon0, lat0].join();
    if (key === this.tilesKey) return;
    this.tilesKey = key;
    release(this.tiles, true); this.tiles.clear();
    const loader = new THREE.TextureLoader().setCrossOrigin("anonymous");
    for (let x = x0; x <= x1; x++) for (let y = y0; y <= y1; y++) loader.load(`https://tile.openstreetmap.org/${zoom}/${x}/${y}.png`, texture => {
      if (this.disposed || this.tilesKey !== key) { texture.dispose(); return; }
      texture.colorSpace = THREE.SRGBColorSpace; texture.anisotropy = 8;
      const g = new THREE.BufferGeometry();
      const corners = [[x, y + 1], [x + 1, y + 1], [x + 1, y], [x, y]].flatMap(([a, b]) => [...local(lonOf(a), latOf(b)), 0]);
      g.setAttribute("position", new THREE.Float32BufferAttribute(corners, 3));
      g.setAttribute("normal", new THREE.Float32BufferAttribute([0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1], 3));
      g.setAttribute("uv", new THREE.Float32BufferAttribute([0, 0, 1, 0, 1, 1, 0, 1], 2));
      g.setIndex([0, 1, 2, 0, 2, 3]);
      const mesh = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ map: texture, roughness: 1, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1 }));
      mesh.receiveShadow = true;
      this.tiles.add(mesh);
      this.wake();
    }, undefined, () => undefined);
  }

  // --- Trạng thái hiển thị --------------------------------------------------------------------------

  private apply() {
    if (!this.model) return;
    const { along, middle } = this.frameAxes(), k = this.exploded;
    for (const part of this.parts.values()) {
      const { piece, group, mesh } = part;
      // Đang tô màu thì bỏ lớp mặt đường để thấy mặt dầm.
      group.visible = !this.hidden.has(part.id) && (!this.built || this.built.has(part.id)) && !(this.field && !piece);
      const key = piece ? piece.kind === "pier" ? piece.part || "stem" : piece.kind : "barrier";
      group.position.set(0, 0, k * (LIFT[key] ?? 0) - (piece ? 0 : k * 1.5));
      if (piece && (piece.kind === "approach" || piece.kind === "abutment")) {
        const side = Math.sign(mesh.geometry.boundingSphere?.center.clone().sub(middle).dot(along) ?? (mesh.geometry.computeBoundingSphere(), mesh.geometry.boundingSphere!.center.clone().sub(middle).dot(along)));
        group.position.addScaledVector(along, side * k * (piece.kind === "approach" ? 14 : 5));
      }
      if (part.cut) part.cut.visible = this.clips.length > 0;
      this.bend(part);
    }
    this.ground.visible = k === 0;
    this.tiles.visible = this.groundMode === "map";
    const plain = this.ground.getObjectByName("plain") as THREE.Mesh | undefined;
    for (const mesh of [plain, ...this.tiles.children as THREE.Mesh[]]) if (mesh) {
      const m = mesh.material as THREE.MeshStandardMaterial;
      const clear = this.groundMode === "clear";
      if (m.transparent !== clear) m.needsUpdate = true; // không biên dịch lại thì nền vẫn đặc
      m.transparent = clear; m.opacity = m.transparent ? .22 : 1; m.depthWrite = !m.transparent;
    }
    this.paint();
    this.grips();
    this.shade();
  }

  /** Chỉ đổi vật liệu: chọn hay rê chuột không phải tính lại bóng. */
  private paint() {
    for (const { id, piece, mesh, look } of this.parts.values()) {
      mesh.material = look;
      // Màu ứng suất phải khớp thang màu nên không pha thêm màu chọn hay bóng đổ.
      if (piece?.kind === "deck" && this.field) mesh.material = this.materials.heat;
      else if (this.xray && piece && id !== this.selected) mesh.material = this.ghost(mesh.material as THREE.MeshStandardMaterial);
      if (mesh.material !== this.materials.heat && (id === this.selected || id === this.hovered)) mesh.material = this.lit(mesh.material as THREE.MeshStandardMaterial, id === this.selected);
    }
    this.wake();
  }

  private ghosts = new Map<string, THREE.MeshStandardMaterial>();
  private ghost(from: THREE.MeshStandardMaterial) {
    let m = this.ghosts.get(from.uuid);
    if (!m) { m = from.clone(); Object.assign(m, { transparent: true, opacity: .2, depthWrite: false, clippingPlanes: this.clips }); this.ghosts.set(from.uuid, m); }
    return m;
  }
  private lit(from: THREE.MeshStandardMaterial, chosen: boolean) {
    const m = (chosen ? this.glow : this.warm).copy(from);
    m.clippingPlanes = this.clips; m.needsUpdate = true;
    m.emissive.setHex(chosen ? 0x0b7fa0 : 0x2d5a6b); m.emissiveIntensity = chosen ? .55 : .3;
    return m;
  }

  setHidden(ids: Set<string>) { this.hidden = ids; this.apply(); }
  setXray(on: boolean) { this.xray = on; this.apply(); }
  setExplode(amount: number) { this.exploded = amount; this.apply(); }
  setBuilt(ids: Set<string> | null) { this.built = ids; this.apply(); }
  setSelected(id: string | null) { this.selected = id; this.paint(); this.grips(); }

  setCut(cut: Cut | null) {
    this.clips.length = 0;
    if (cut && this.model) {
      const { middle, right } = this.frameAxes(), sign = cut.flip ? -1 : 1;
      const p = cut.axis === "across" ? this.at(cut.at) : null;
      const normal = p ? p.along.clone() : cut.axis === "along" ? right : UP.clone().negate();
      const through = p ? p.point : cut.axis === "along" ? middle.clone().addScaledVector(right, cut.at) : new THREE.Vector3(0, 0, cut.at);
      this.clips.push(new THREE.Plane().setFromNormalAndCoplanarPoint(normal.clone().multiplyScalar(sign), through));
    }
    this.apply();
  }

  // --- Tô màu và uốn phóng đại ----------------------------------------------------------------------

  setField(field: Field | null) {
    this.field = field;
    if (this.truck) { this.cars.remove(this.truck); }
    if (field?.truck != null && this.model) {
      this.truck ??= vehicle(0xc2410c, true);
      const p = this.at(field.truck);
      this.truck.position.copy(p.point).addScaledVector(p.right, this.model.width[1] > 3 ? 1.75 : 0);
      this.truck.position.z -= this.sample(field.sag, field.truck) / 1000 * field.scale;
      this.truck.rotation.z = -THREE.MathUtils.degToRad(p.bearing);
      this.cars.add(this.truck);
    }
    this.apply();
  }

  private sample(values: number[], sta: number) {
    const s = this.field!.sta;
    if (sta <= s[0] || sta >= s[s.length - 1]) return 0;
    let lo = 0, hi = s.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (s[mid] <= sta) lo = mid; else hi = mid; }
    return values[lo] + (values[hi] - values[lo]) * (sta - s[lo]) / (s[hi] - s[lo]);
  }

  private bend(part: Part) {
    const moves = !part.piece || part.piece.kind === "deck" || part.piece.kind === "barrier", f = this.field;
    if (!moves || (!f && !part.bent)) return;
    const shift = (geometry: THREE.BufferGeometry, base: Float32Array, stations: Float32Array) => {
      const p = geometry.getAttribute("position") as THREE.BufferAttribute;
      for (let i = 0; i < p.count; i++) p.setZ(i, base[3 * i + 2] - (f ? this.sample(f.sag, stations[i]) / 1000 * f.scale : 0));
      p.needsUpdate = true;
    };
    shift(part.mesh.geometry, part.base, part.stations);
    if (part.edges) shift(part.edges.geometry, part.edgeBase!, part.edgeStations!);
    if (f && part.piece?.kind === "deck") {
      const colors = new Float32Array(part.stations.length * 3), c = new THREE.Color();
      for (let i = 0; i < part.stations.length; i++) heat(this.sample(f.value, part.stations[i]) / (f.top || 1), c).toArray(colors, 3 * i);
      part.mesh.geometry.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    }
    part.bent = !!f;
  }

  // --- Góc nhìn -----------------------------------------------------------------------------------

  look(view: View | null, ids: string[] | null = null, animate = true, points = this.model ? this.cloud(ids) : []) {
    if (!points.length) return;
    const { along, right } = this.frameAxes();
    const back = view === null ? this.camera.position.clone().sub(this.controls.target).normalize() : {
      iso: right.clone().addScaledVector(along, -.72).addScaledVector(UP, .4),
      top: UP.clone().addScaledVector(right, .001), bottom: UP.clone().negate().addScaledVector(right, .42),
      left: right.clone().negate().addScaledVector(UP, .04), right: right.clone().addScaledVector(UP, .04),
      start: along.clone().negate().addScaledVector(UP, .12), end: along.clone().addScaledVector(UP, .12),
    }[view].normalize();
    const side = new THREE.Vector3().crossVectors(UP, back).normalize(), top = new THREE.Vector3().crossVectors(back, side);
    // Bốn mặt bên của khối nhìn đều chạm mô hình: tìm được thẳng vị trí máy ảnh, không phải dò.
    const v = Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)) * .86, h = v * this.camera.aspect;
    let [a, b, c, d, near, far] = [-Infinity, -Infinity, -Infinity, -Infinity, -Infinity, Infinity];
    for (const p of points) {
      const x = p.dot(side), y = p.dot(top), z = p.dot(back);
      a = Math.max(a, x + h * z); b = Math.max(b, -x + h * z); c = Math.max(c, y + v * z); d = Math.max(d, -y + v * z);
      near = Math.max(near, z); far = Math.min(far, z);
    }
    const middle = (near + far) / 2, eye = Math.max((a + b) / 2 / h, (c + d) / 2 / v, near + 4);
    let [cx, cy] = [(a - b) / 2, (c - d) / 2];
    // Phần gần trông to hơn phần xa nên phải cân lại theo ảnh chiếu, không theo mét.
    for (let i = 0; i < 4; i++) {
      let [l, r, lo, hi] = [Infinity, -Infinity, Infinity, -Infinity];
      for (const p of points) {
        const depth = eye - p.dot(back), x = (p.dot(side) - cx) / depth, y = (p.dot(top) - cy) / depth;
        l = Math.min(l, x); r = Math.max(r, x); lo = Math.min(lo, y); hi = Math.max(hi, y);
      }
      cx += (l + r) / 2 * (eye - middle); cy += (lo + hi) / 2 * (eye - middle);
    }
    const gaze = side.clone().multiplyScalar(cx).addScaledVector(top, cy).addScaledVector(back, middle);
    this.fly(gaze, gaze.clone().addScaledVector(back, eye - middle), animate);
  }

  private fly(look: THREE.Vector3, to: THREE.Vector3, animate = true) {
    if (animate && !still()) this.flight = { from: this.camera.position.clone(), to, look, gaze: this.controls.target.clone(), t: 0 };
    else { this.camera.position.copy(to); this.controls.target.copy(look); this.controls.update(); }
    this.wake();
  }

  /** Nhìn thẳng vào chỗ vừa cắt ngang. */
  lookAtCut(cut: Cut) {
    if (!this.model) return;
    // Nửa còn lại nằm phía sau mặt cắt, nên đứng ở phía đã cắt bỏ mà nhìn.
    if (cut.axis !== "across") { this.look(cut.axis === "along" ? cut.flip ? "right" : "left" : cut.flip ? "bottom" : "iso"); return; }
    const p = this.at(cut.at), wide = this.model.width, z = Math.max(this.floorLevel(), p.point.z - 14), points: THREE.Vector3[] = [];
    for (const u of [-wide[0] - 1, wide[1] + 1]) for (const h of [z, p.point.z + 1.5]) points.push(p.point.clone().addScaledVector(p.right, u).setZ(h));
    this.look(cut.flip ? "end" : "start", null, true, points);
  }

  private compass() {
    const { along, right } = this.frameAxes(), box = document.createElement("div");
    box.className = "studio-cube";
    const faces: [View, string, string, THREE.Vector3, THREE.Vector3, THREE.Vector3][] = [
      ["top", "Trên", "Nhìn từ trên", along, right.clone().negate(), UP],
      ["bottom", "Dưới", "Nhìn từ dưới", along.clone().negate(), right.clone().negate(), UP.clone().negate()],
      ["right", "Phải", "Nhìn từ bên phải tuyến", along, UP, right],
      ["left", "Trái", "Nhìn từ bên trái tuyến", along.clone().negate(), UP, right.clone().negate()],
      ["start", "Đầu", "Nhìn từ đầu cầu", right, UP, along.clone().negate()],
      ["end", "Cuối", "Nhìn từ cuối cầu", right.clone().negate(), UP, along],
    ];
    this.cube = faces.map(([view, text, title, r, up, out]) => {
      const el = document.createElement("button");
      el.type = "button"; el.textContent = text; el.setAttribute("aria-label", title);
      el.addEventListener("click", () => this.look(view));
      box.append(el);
      return { el, right: r, up, out, view };
    });
    this.host.append(box);
  }

  // --- Chạm, kéo, đo --------------------------------------------------------------------------------

  private ray(e: PointerEvent) {
    const r = this.renderer.domElement.getBoundingClientRect(), ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2), this.camera);
    return ray;
  }

  private hit(e: PointerEvent, layers = false) {
    const meshes = [...this.parts.values()].filter(p => p.group.visible && (layers || p.piece)).map(p => p.mesh);
    return this.ray(e).intersectObjects(meshes, false).find(h => this.clips.every(c => c.distanceToPoint(h.point) > -1e-3));
  }

  private grip(e: PointerEvent) {
    const r = this.renderer.domElement.getBoundingClientRect(), p = new THREE.Vector3(), reach = e.pointerType === "mouse" ? 16 : 26;
    let best: THREE.Object3D | undefined, near = reach;
    for (const h of this.handles.children) {
      p.copy(h.position).project(this.camera);
      if (p.z > 1) continue;
      const d = Math.hypot((p.x + 1) / 2 * r.width - (e.clientX - r.left), (1 - p.y) / 2 * r.height - (e.clientY - r.top));
      if (d < near) { near = d; best = h; }
    }
    return best?.userData as { handle: Handle; value: number; at: THREE.Vector3 } | undefined;
  }

  private listen() {
    const canvas = this.renderer.domElement, on = { signal: this.stop.signal };
    let down: { x: number; y: number; t: number } | null = null, drag: { handle: Handle; value: number; at: THREE.Vector3; y: number; now: number } | null = null, tapped = 0;
    // Bắt trước OrbitControls để kéo tay nắm không làm xoay hình.
    canvas.addEventListener("pointerdown", e => {
      if (this.drive || !e.isPrimary) { down = null; return; }
      const grip = this.grip(e);
      if (grip) {
        e.stopImmediatePropagation();
        canvas.setPointerCapture(e.pointerId);
        drag = { ...grip, y: e.clientY, now: grip.value };
        return;
      }
      down = { x: e.clientX, y: e.clientY, t: performance.now() };
    }, { ...on, capture: true });
    canvas.addEventListener("pointermove", e => {
      if (drag) { drag.now = this.dragValue(e, drag); this.hooks.onHandle(drag.handle, drag.now, "move"); return; }
      if (e.pointerType !== "mouse" || e.buttons || this.drive) return;
      const grip = this.grip(e), hit = grip ? undefined : this.hit(e), id = hit?.object.userData.id as string | undefined ?? null;
      canvas.style.cursor = grip ? "grab" : this.measuring ? "crosshair" : id ? "pointer" : "";
      this.tip.hidden = !id || this.measuring;
      if (id) {
        const box = canvas.getBoundingClientRect();
        this.tip.textContent = this.parts.get(id)!.piece!.label;
        this.tip.style.transform = `translate(${e.clientX - box.left + 14}px,${e.clientY - box.top + 14}px)`;
      }
      if (id !== this.hovered) { this.hovered = id; this.paint(); }
    }, on);
    canvas.addEventListener("pointerleave", () => { this.tip.hidden = true; if (this.hovered) { this.hovered = null; this.paint(); } }, on);
    canvas.addEventListener("pointerup", e => {
      if (drag) { this.hooks.onHandle(drag.handle, drag.now, "end"); drag = null; return; }
      if (!down || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 7 || performance.now() - down.t > 600) return;
      down = null;
      const hit = this.hit(e, this.measuring);
      if (this.measuring) { if (hit) this.measureAt(e, hit); return; }
      const id = hit?.object.userData.id as string | undefined ?? null, again = performance.now() - tapped < 350 && id === this.selected;
      tapped = performance.now();
      if (again && id) this.look(null, [id]); else this.hooks.onPick(id);
    }, on);
    canvas.addEventListener("pointercancel", () => { if (drag) this.hooks.onHandle(drag.handle, drag.now, "end"); drag = down = null; }, on);
  }

  private dragValue(e: PointerEvent, drag: { handle: Handle; value: number; at: THREE.Vector3; y: number }) {
    const r = this.renderer.domElement.getBoundingClientRect();
    if (drag.handle.type === "depth") {
      const metre = 2 * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)) * this.camera.position.distanceTo(drag.at) / r.height;
      return Math.max(.3, Math.round((drag.value + (e.clientY - drag.y) * metre) * 20) / 20);
    }
    const p = new THREE.Vector3(), x = e.clientX - r.left, y = e.clientY - r.top;
    let best = Infinity, sta = drag.value, before: [number, number] | null = null;
    for (const [i, point] of this.model!.path.entries()) {
      p.set(...point.at).project(this.camera);
      const now: [number, number] | null = p.z > 1 ? null : [(p.x + 1) / 2 * r.width, (1 - p.y) / 2 * r.height];
      if (now && before) {
        const [dx, dy] = [now[0] - before[0], now[1] - before[1]], t = Math.min(1, Math.max(0, ((x - before[0]) * dx + (y - before[1]) * dy) / (dx * dx + dy * dy || 1)));
        const d = Math.hypot(before[0] + t * dx - x, before[1] + t * dy - y);
        if (d < best) { best = d; const last = this.model!.path[i - 1].sta; sta = last + t * (point.sta - last); }
      }
      before = now;
    }
    return Math.round(sta * 2) / 2;
  }

  /** `depths`: chiều cao kết cấu từng nhịp, để đặt tay nắm ở đáy dầm. */
  setEditing(on: boolean, depths: (number | null)[]) { this.editing = on; this.depths = depths; this.grips(); this.wake(); }

  private grips() {
    release(this.handles); this.handles.clear();
    this.labels = this.labels.filter(l => { if (l.mode === "span") l.el.remove(); return l.mode !== "span"; });
    if (!this.editing || !this.model || this.exploded || this.built || this.field || this.drive) return;
    const ball = new THREE.SphereGeometry(1, 20, 14), { joints } = this.model;
    const add = (handle: Handle, value: number, at: THREE.Vector3, color: number) => {
      const mesh = new THREE.Mesh(ball, new THREE.MeshBasicMaterial({ color, depthTest: false, transparent: true, opacity: .95 }));
      mesh.position.copy(at); mesh.renderOrder = 10; mesh.userData = { handle, value, at };
      this.handles.add(mesh);
    };
    joints.forEach((j, index) => add({ type: "joint", index }, j.sta, vec(j.at).addScaledVector(UP, 1.6), 0xf97316));
    for (let i = 1; i < joints.length; i++) {
      const middle = this.at((joints[i - 1].sta + joints[i].sta) / 2);
      this.label(`${vn(joints[i].sta - joints[i - 1].sta)} m`, middle.point.addScaledVector(UP, 2.4), "span");
    }
    const chosen = this.selected ? this.parts.get(this.selected)?.piece : undefined;
    const depth = chosen?.kind === "deck" ? this.depths[chosen.index] : null;
    if (chosen && depth) {
      const middle = this.at((joints[chosen.index].sta + joints[chosen.index + 1].sta) / 2);
      add({ type: "depth", index: chosen.index }, depth, middle.point.addScaledVector(UP, -depth - .4), 0x0e7490);
    }
  }

  private label(text: string, at: THREE.Vector3, mode: "span" | "measure" | "drag") {
    const el = document.createElement("span");
    el.className = "studio-label " + mode; el.textContent = text;
    this.overlay.append(el);
    this.labels.push({ el, at, mode });
  }

  setMeasuring(on: boolean) { this.measuring = on; if (!on) this.clearMeasure(); this.wake(); }

  private clearMeasure() {
    this.points = [];
    release(this.marks, true); this.marks.clear();
    this.labels = this.labels.filter(l => { if (l.mode === "measure") l.el.remove(); return l.mode !== "measure"; });
  }

  private measureAt(e: PointerEvent, hit: THREE.Intersection) {
    const r = this.renderer.domElement.getBoundingClientRect(), mesh = hit.object as THREE.Mesh, p = mesh.geometry.getAttribute("position");
    let at = hit.point.clone(), near = e.pointerType === "mouse" ? 14 : 24;
    for (const i of [hit.face!.a, hit.face!.b, hit.face!.c]) {
      const corner = mesh.localToWorld(new THREE.Vector3().fromBufferAttribute(p, i)), s = corner.clone().project(this.camera);
      const d = Math.hypot((s.x + 1) / 2 * r.width - (e.clientX - r.left), (1 - s.y) / 2 * r.height - (e.clientY - r.top));
      if (d < near) { near = d; at = corner; }
    }
    if (this.points.length === 2) this.clearMeasure();
    this.points.push(at);
    const material = () => new THREE.MeshBasicMaterial({ color: 0xbe123c, depthTest: false, transparent: true });
    const dot = new THREE.Mesh(new THREE.SphereGeometry(this.camera.position.distanceTo(at) * .006, 14, 10), material());
    dot.position.copy(at); dot.renderOrder = 11; this.marks.add(dot);
    if (this.points.length === 2) {
      const [a, b] = this.points;
      const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]), new THREE.LineBasicMaterial({ color: 0xbe123c, depthTest: false, transparent: true }));
      line.renderOrder = 11; this.marks.add(line);
      this.label(`${vn(a.distanceTo(b), 3)} m`, a.clone().add(b).multiplyScalar(.5), "measure");
    }
    this.hooks.onMeasure(this.points.map(q => q.toArray() as XYZ));
    this.wake();
  }

  // --- Lái thử ------------------------------------------------------------------------------------

  setDrive(options: { speed: number; lane: number; inside: boolean } | null) {
    if (!options) {
      this.drive = null; this.controls.enabled = true;
      release(this.cars, true); this.cars.clear();
      this.apply(); this.look("iso", null, false);
      return;
    }
    if (!this.drive) {
      const path = this.model!.path;
      this.clearMeasure(); this.flight = undefined; this.controls.enabled = false;
      release(this.cars, true); this.cars.clear();
      const colors = [0x2563a8, 0xb3261e, 0xe5e7eb, 0x374151, 0x0f766e];
      colors.forEach((color, i) => {
        const car = vehicle(color, i === 2);
        // Xe đầu là xe người dùng, còn lại chạy cho có dòng xe.
        Object.assign(car.userData, { at: path[0].sta + (path[path.length - 1].sta - path[0].sta) * i / colors.length, back: i % 2 === 1 });
        this.cars.add(car);
      });
      this.drive = { at: path[0].sta, ...options };
      this.apply();
    } else Object.assign(this.drive, options);
    this.wake();
  }

  private steer(dt: number) {
    const d = this.drive!, { path, width, one_way } = this.model!, first = path[0].sta, last = path[path.length - 1].sta, span = last - first;
    d.at += d.speed / 3.6 * dt;
    if (d.at > last) d.at = first;
    // Cầu một chiều thì làn trải suốt bề rộng, tính từ mép trái; hai chiều thì chỉ nửa bên phải tim.
    const room = width[1] + (one_way ? width[0] : 0), lanes = Math.max(1, Math.floor(room / 3.2));
    const offset = (lane: number) => room >= 3 ? room / lanes * (Math.min(lane, lanes - 1) + .5) - (one_way ? width[0] : 0) : 0;
    this.cars.children.forEach((car, i) => {
      const u = car.userData as { at: number; back: boolean; side?: number }, back = u.back && !one_way;
      u.at = i === 0 ? d.at : first + (((u.at - first + (back ? -1 : 1) * 11 * dt) % span) + span) % span;
      const p = this.at(u.at), want = i === 0 ? offset(d.lane) : (back ? -1 : 1) * (back && width[0] < 3 ? 0 : offset(i % 2 ? 0 : 1));
      u.side = u.side === undefined ? want : u.side + (want - u.side) * Math.min(1, dt * 2.5);
      car.position.copy(p.point).addScaledVector(p.right, u.side);
      car.rotation.z = -THREE.MathUtils.degToRad(p.bearing) + (back ? Math.PI : 0);
    });
    this.cars.children[0].visible = !d.inside;
    const me = this.at(d.at), ahead = this.at(Math.min(last, d.at + 25)), side = (this.cars.children[0].userData as { side: number }).side;
    this.camera.position.copy(me.point).addScaledVector(me.right, side).addScaledVector(me.along, d.inside ? .4 : -13).addScaledVector(UP, d.inside ? 1.35 : 4.6);
    this.controls.target.copy(ahead.point).addScaledVector(ahead.right, side).addScaledVector(UP, 1.1);
    this.camera.lookAt(this.controls.target);
    this.renderer.shadowMap.needsUpdate = true;
    this.hooks.onDrive(d.at);
  }

  // --- Mô hình tham chiếu và ảnh -------------------------------------------------------------------

  setReference(object: THREE.Object3D | null) {
    if (this.reference) { this.scene.remove(this.reference); release(this.reference, true); }
    this.reference = object ?? undefined;
    if (object) this.scene.add(object);
    this.shade();
  }

  /** Đặt mô hình tham chiếu: đáy chạm nền, lệch khỏi tim cầu tại một lý trình. */
  moveReference(o: { unit: number; turn: number; sta: number; side: number; up: number; standing: boolean }): XYZ | null {
    const ref = this.reference;
    if (!ref || !this.model) return null;
    ref.position.set(0, 0, 0); ref.scale.setScalar(o.unit);
    ref.rotation.set(o.standing ? Math.PI / 2 : 0, 0, 0); ref.updateMatrixWorld(true);
    const size = new THREE.Box3().setFromObject(ref).getSize(new THREE.Vector3()); // đo trước khi xoay theo hướng cầu
    const p = this.at(o.sta), spin = new THREE.Quaternion().setFromAxisAngle(UP, THREE.MathUtils.degToRad(o.turn - p.bearing));
    ref.quaternion.premultiply(spin); ref.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(ref), center = box.getCenter(new THREE.Vector3());
    ref.position.copy(p.point).addScaledVector(p.right, o.side).sub(center);
    ref.position.z = this.floorLevel() + o.up - box.min.z;
    this.shade();
    return size.toArray() as XYZ;
  }

  lookAtReference() { if (this.reference) this.look(null); }

  picture(): Promise<Blob | null> {
    this.renderer.render(this.scene, this.camera);
    return new Promise(done => this.renderer.domElement.toBlob(done, "image/png"));
  }

  /** Số liệu cho kiểm thử trên trình duyệt. */
  stats() {
    const { calls, triangles } = this.renderer.info.render;
    return { calls, triangles, visible: [...this.parts.values()].filter(p => p.group.visible).length, handles: this.handles.children.length, clips: this.clips.length };
  }

  /** Vị trí tay nắm trên màn hình, để bài kiểm thử kéo đúng chỗ. */
  handlePoint(index: number): [number, number] | null {
    const h = this.handles.children[index];
    if (!h) return null;
    const r = this.renderer.domElement.getBoundingClientRect(), p = h.position.clone().project(this.camera);
    return [r.left + (p.x + 1) / 2 * r.width, r.top + (1 - p.y) / 2 * r.height];
  }
}
