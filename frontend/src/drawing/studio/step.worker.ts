// Đọc STEP bằng OpenCascade (occt-import-js, LGPL-2.1) trong luồng riêng: tệp lớn mất vài chục giây, không được làm đứng trang.
import occt from "occt-import-js";
import wasm from "occt-import-js/dist/occt-import-js.wasm?url";
import type { StepReply } from "./step";

const MAX_TRIANGLES = 3_000_000;
const post = (reply: StepReply, transfer: Transferable[] = []) => (self as unknown as Worker).postMessage(reply, transfer);

self.onmessage = async ({ data }: MessageEvent<ArrayBuffer>) => {
  let reader: Awaited<ReturnType<typeof occt>>;
  try { reader = await occt({ locateFile: () => wasm }); }
  catch { post({ error: "Không tải được bộ đọc STEP. Kiểm tra mạng rồi thử lại." }); return; }
  try {
    // Máy đọc tự đổi đơn vị ghi trong tệp sang mét.
    const result = reader.ReadStepFile(new Uint8Array(data), { linearUnit: "meter" });
    const meshes = result.success ? result.meshes.filter(m => m.index.array.length > 0) : [];
    if (!meshes.length) { post({ error: result.success ? "Tệp STEP này không có khối 3D nào." : "Không đọc được tệp STEP này. Tệp có thể bị hỏng." }); return; }
    if (meshes.reduce((t, m) => t + m.index.array.length / 3, 0) > MAX_TRIANGLES) { post({ error: "Tệp STEP này quá chi tiết để hiện trong trình duyệt." }); return; }
    // Dời về gần gốc khi còn là số 64 bit: tọa độ VN-2000 hàng triệu mét mất độ chính xác ở 32 bit.
    const origin = meshes[0].attributes.position.array.slice(0, 3);
    // Gộp các khối cùng màu để điện thoại vẽ được cụm lắp ráp hàng nghìn chi tiết.
    const byColor = new Map<string, typeof meshes>();
    for (const m of meshes) {
      const key = m.color?.join() ?? "", list = byColor.get(key);
      if (list) list.push(m); else byColor.set(key, [m]);
    }
    const groups = [...byColor.values()].map(list => {
      const points = list.reduce((t, m) => t + m.attributes.position.array.length, 0), corners = list.reduce((t, m) => t + m.index.array.length, 0);
      const positions = new Float32Array(points), indices = new Uint32Array(corners), normals = list.every(m => m.attributes.normal) ? new Float32Array(points) : null;
      let p = 0, i = 0;
      for (const m of list) {
        const from = m.attributes.position.array, base = p / 3;
        normals?.set(m.attributes.normal!.array, p);
        for (const v of m.index.array) indices[i++] = v + base;
        for (let k = 0; k < from.length; k++) positions[p++] = from[k] - origin[k % 3];
      }
      return { color: list[0].color ?? null, positions, normals, indices };
    });
    post({ solids: meshes.length, groups }, groups.flatMap(g => [g.positions.buffer, g.indices.buffer, ...(g.normals ? [g.normals.buffer] : [])]));
  } catch { post({ error: "Máy không đủ bộ nhớ để đọc tệp STEP này, hoặc tệp bị hỏng." }); }
};
