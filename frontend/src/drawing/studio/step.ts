import * as THREE from "three";

export type StepReply = { error: string } | {
  solids: number;
  groups: { color: [number, number, number] | null; positions: Float32Array; normals: Float32Array | null; indices: Uint32Array }[];
};

/** Đọc tệp STEP ngay trong trình duyệt. Hủy `signal` thì dừng hẳn luồng đọc. */
export async function readStep(data: ArrayBuffer, signal: AbortSignal): Promise<{ object: THREE.Object3D; solids: number }> {
  signal.throwIfAborted();
  const worker = new Worker(new URL("./step.worker.ts", import.meta.url), { type: "module" });
  try {
    const reply = await new Promise<StepReply>((done, fail) => {
      signal.addEventListener("abort", () => fail(signal.reason), { once: true });
      worker.onmessage = e => done(e.data as StepReply);
      worker.onerror = () => done({ error: "Không chạy được bộ đọc STEP trên trình duyệt này." });
      worker.postMessage(data, [data]);
    });
    if ("error" in reply) throw new StepError(reply.error);
    const object = new THREE.Group();
    for (const g of reply.groups) {
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute("position", new THREE.BufferAttribute(g.positions, 3));
      geometry.setIndex(new THREE.BufferAttribute(g.indices, 1));
      if (g.normals) geometry.setAttribute("normal", new THREE.BufferAttribute(g.normals, 3)); else geometry.computeVertexNormals();
      const color = g.color ? new THREE.Color().setRGB(...g.color, THREE.SRGBColorSpace) : new THREE.Color(0x7ba7c7);
      object.add(new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color, roughness: .7, side: THREE.DoubleSide })));
    }
    return { object, solids: reply.solids };
  } finally { worker.terminate(); }
}

export class StepError extends Error {}
