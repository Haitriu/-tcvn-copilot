// Vật liệu, hoa văn và xe vẽ bằng mã, không cần tải tệp ảnh nào.
import * as THREE from "three";

function noise(size: number, base: number, spread: number, joints: number) {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const c = canvas.getContext("2d")!;
  const image = c.createImageData(size, size);
  let seed = 7;
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < image.data.length; i += 4) {
    const v = base + (random() - .5) * spread;
    image.data[i] = image.data[i + 1] = image.data[i + 2] = v;
    image.data[i + 3] = 255;
  }
  c.putImageData(image, 0, 0);
  for (let i = 0; i < 26; i++) { // vệt loang rộng để mặt bê tông không phẳng lì
    const x = random() * size, y = random() * size, r = size * (.08 + random() * .2);
    const g = c.createRadialGradient(x, y, 0, x, y, r), tone = random() > .5 ? 255 : 0;
    g.addColorStop(0, `rgba(${tone},${tone},${tone},.05)`); g.addColorStop(1, `rgba(${tone},${tone},${tone},0)`);
    c.fillStyle = g; c.fillRect(0, 0, size, size);
  }
  if (joints) { c.strokeStyle = `rgba(0,0,0,${joints})`; c.lineWidth = 2; c.strokeRect(0, 0, size, size); }
  const texture = new THREE.CanvasTexture(canvas);
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 4;
  return texture;
}

export function makeMaterials(clips: THREE.Plane[]) {
  const smooth = noise(256, 236, 26, .22), rough = noise(256, 225, 60, 0);
  const solid = (color: number, map: THREE.Texture, roughness = .9) =>
    new THREE.MeshStandardMaterial({ color, map, roughness, metalness: 0, clippingPlanes: clips });
  const flat = (color: number, roughness = .95, offset = 0) => new THREE.MeshStandardMaterial({
    color, map: rough, roughness, clippingPlanes: clips, polygonOffset: offset !== 0, polygonOffsetFactor: offset, polygonOffsetUnits: offset,
  });
  return {
    concrete: solid(0xc9c8c2, smooth), concrete_light: solid(0xe0dfd9, smooth), concrete_dark: solid(0xa8a59c, smooth),
    soil: solid(0xbdb39d, smooth), mat_duong: flat(0x4b4f55, .95, -1), le: flat(0x5b6066, .95, -1),
    dai_phan_cach: flat(0x7c9a62, 1, -1), vach: flat(0xffffff, .7, -2),
    heat: new THREE.MeshBasicMaterial({ vertexColors: true, toneMapped: false, clippingPlanes: clips }),
    // Nhìn vào mặt trong của khối đặc bị cắt thì thấy một màu phẳng, trông như mặt cắt đặc.
    cut: new THREE.MeshBasicMaterial({ color: 0xd9703a, side: THREE.BackSide, clippingPlanes: clips }),
    edge: new THREE.LineBasicMaterial({ color: 0x2b3b47, transparent: true, opacity: .38, clippingPlanes: clips }),
  };
}
export type Materials = ReturnType<typeof makeMaterials>;

/** Chiếu hoa văn theo hướng mặt, 4 m một ô. Hình phải không dùng chỉ số đỉnh. */
export function boxUv(geometry: THREE.BufferGeometry) {
  const p = geometry.getAttribute("position"), n = geometry.getAttribute("normal"), uv = new Float32Array(p.count * 2);
  for (let i = 0; i < p.count; i++) {
    const [x, y, z] = [Math.abs(n.getX(i)), Math.abs(n.getY(i)), Math.abs(n.getZ(i))];
    if (z > x && z > y) { uv[2 * i] = p.getX(i) / 4; uv[2 * i + 1] = p.getY(i) / 4; }
    else { uv[2 * i] = (x > y ? p.getY(i) : p.getX(i)) / 4; uv[2 * i + 1] = p.getZ(i) / 4; }
  }
  geometry.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
}

/** Xe đơn giản, đầu xe hướng trục +Y, bánh chạm z = 0. */
export function vehicle(color: number, truck = false) {
  const group = new THREE.Group();
  const paint = new THREE.MeshStandardMaterial({ color, roughness: .35, metalness: .2 });
  const glass = new THREE.MeshStandardMaterial({ color: 0x18242e, roughness: .15, metalness: .4 });
  const rubber = new THREE.MeshStandardMaterial({ color: 0x17191b, roughness: .9 });
  const box = (w: number, l: number, h: number, y: number, z: number, material: THREE.Material) => {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, l, h), material);
    mesh.position.set(0, y, z); mesh.castShadow = true; group.add(mesh);
  };
  if (truck) {
    box(2.4, 2.1, 2.2, 3.6, 1.75, paint); box(2.42, .5, .8, 4.45, 2.2, glass);
    box(2.45, 6.6, 2.5, -.9, 2.1, new THREE.MeshStandardMaterial({ color: 0xe8eaec, roughness: .6 }));
    box(1, 9, .3, .1, .75, rubber);
  } else {
    box(1.75, 4.3, .65, 0, .62, paint); box(1.55, 2.2, .55, -.25, 1.2, glass); box(1.45, 1.7, .06, -.25, 1.5, paint);
  }
  const wheel = new THREE.CylinderGeometry(truck ? .5 : .33, truck ? .5 : .33, .25, 18);
  wheel.rotateZ(Math.PI / 2);
  for (const y of truck ? [3.4, -1.9, -3.2] : [1.35, -1.35]) for (const side of [-1, 1]) {
    const mesh = new THREE.Mesh(wheel, rubber);
    mesh.position.set(side * (truck ? 1.1 : .8), y, truck ? .5 : .33); mesh.castShadow = true; group.add(mesh);
  }
  return group;
}

/** Một sắc cam, nhạt đến đậm theo độ lớn. */
const ramp = [0xfdf1e4, 0xf8c79b, 0xeb8f4d, 0xc25a1c, 0x7a2f0a].map(c => new THREE.Color(c));
export function heat(t: number, out: THREE.Color) {
  const at = Math.min(.9999, Math.max(0, t)) * (ramp.length - 1), i = Math.floor(at);
  return out.copy(ramp[i]).lerp(ramp[i + 1], at - i);
}
export const heatCss = "linear-gradient(90deg,#fdf1e4,#f8c79b,#eb8f4d,#c25a1c,#7a2f0a)";
