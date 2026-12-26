import { postJson, request } from "../api";
import type { BoxShape, BridgeDeclaration, Piles } from "./bridge";
import { createProject, processProject, sendSketch, uploadFile } from "./api";

/** Dự án mẫu dựng bằng đúng các API mà người dùng bấm trên giao diện. Mọi số liệu là giả định. */
export type Sample = {
  key: "flyover" | "highway"; title: string; note: string;
  name: string; crs: string; speed: number; roadClass: string;
};
export const samples: Sample[] = [
  { key: "flyover", title: "Cầu vượt gần Ngã Tư Sở", name: "Mẫu: cầu vượt gần Ngã Tư Sở (số liệu giả định)",
    note: "Tuyến 490 m trên bản đồ, cầu 5 nhịp dựng 3D. Dùng để thử đặt cầu, kiểm giao cắt, tầm nhìn và kiểm theo quy chuẩn đường đô thị.",
    crs: "EPSG:5897", speed: 40, roadClass: "do_thi" },
  { key: "highway", title: "Tuyến cao tốc có lỗi", name: "Mẫu: tuyến cao tốc có lỗi cài sẵn",
    note: "Bản vẽ LandXML 5 km với 8 lỗi cài sẵn. Dùng để thử kiểm tiêu chuẩn và tìm phương án tốt hơn.",
    crs: "EPSG:5897", speed: 100, roadClass: "cao_toc" },
];

// Vị trí gần đúng của nút, không phải số đo thực địa.
const points = [[105.8186, 21.0047], [105.8205, 21.0033], [105.8222, 21.0019]];
const profile = [
  { sta: 100, elev: 6.5, curve_length: 50 }, { sta: 250, elev: 14, curve_length: 110 }, { sta: 400, elev: 6.5, curve_length: 50 },
];
const shape: BoxShape = { kind: "box", top_width: 8, bottom_width: 6, top_slab: 0.25, edge_slab: 0.2, bottom_slab: 0.22, web: 0.4, cells: 2 };
const girder = (length: number, deck_depth: number) => ({ length, deck_depth, girder_type: "Dầm hộp bê tông", shape });
const piles = (columns: number, spacing: number): Piles => ({ rows: 2, columns, spacing, diameter: 1, length: 25 });
export const bridge: BridgeDeclaration = {
  id: "C1", sta_from: 165, ground_m: 6, assumed: true,
  spans: [girder(30, 1.5), girder(30, 1.5), girder(50, 1.9), girder(30, 1.5), girder(30, 1.5)],
  pier: { type: "Trụ đặc có xà mũ", along: 1.8, across: 5, cap: { along: 2.2, across: 7, depth: 1.2 },
    foundation: { along: 5.2, across: 7.6, depth: 1.8, cover: 0.8, piles: piles(3, 2.5) } },
  abutment: { type: "Mố chữ U", length: 3, foundation: { along: 4.8, across: 12, depth: 1.5, cover: 0.8, piles: piles(4, 2.8) } },
  barrier: { height: 0.8, width: 0.4, rail: { height: 0.3, diameter: 0.1, post_spacing: 2 } },
  approach_start: { type: "Tường chắn có cốt", length: 45 }, approach_end: { type: "Tường chắn có cốt", length: 45 },
};

export async function buildSample(sample: Sample, signal: AbortSignal, onStatus: (text: string) => void) {
  const { id } = await createProject(sample.name, sample.crs, sample.speed, "dong_bang", sample.roadClass, sample.roadClass === "do_thi" ? "be_tong" : "");
  if (sample.key === "highway") {
    const file = await request<Blob>("/drawing/samples/tuyen_mau.xml", { signal });
    await uploadFile(id, new File([file], "tuyen_mau.xml", { type: "application/xml" }));
  } else {
    await sendSketch(id, { source: "map", points, lanes: 2, lane_width: 3.5, z_start: 6.5, z_end: 6.5, profile,
      curves: [{ point: 1, radius: 600 }], confirmed: true });
  }
  await processProject(id, signal, onStatus);
  if (sample.key === "flyover") {
    onStatus("Đang dựng cầu…");
    await postJson(`/drawing/projects/${encodeURIComponent(id)}/infra/bridge`, bridge);
  }
  return id;
}
