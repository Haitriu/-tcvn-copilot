// Tải mô hình cầu và IFC, dùng chung cho biểu mẫu khai báo và phần đặt cầu từ tệp JSON.
import { download, requestResponse } from "../api";
import type { Position } from "./api";

// Cùng dạng với `BridgeForm` trong backend/app/infra/declare.py.
export type BoxShape = { kind: "box"; top_width: number; bottom_width: number; top_slab: number; edge_slab: number; bottom_slab: number; web: number; cells?: number };
export type BeamShape = {
  kind: "beams"; count: number; spacing: number; slab: number; top_flange: number; top_thick: number; web: number;
  bottom_flange: number; bottom_thick: number;
};
export type GirderShape = BoxShape | BeamShape;
export type Piles = { rows: number; columns: number; spacing: number; diameter: number; length: number };
export type Foundation = { along: number; across: number; depth: number; cover: number; piles?: Piles | null };
export type Barrier = { height: number; width: number; rail?: { height: number; diameter: number; post_spacing: number } | null };
export type BridgeEnd = { type: string; length: number | null; foundation?: Foundation | null };
export type BridgeDeclaration = {
  id: string; sta_from: number | null; ground_m: number | null;
  spans: { length: number | null; girder_type: string; deck_depth: number | null; shape?: GirderShape | null }[];
  pier: {
    type: string; along: number | null; across: number | null; columns?: number; spacing?: number | null; round?: boolean;
    cap?: { along: number; across: number; depth: number } | null; foundation?: Foundation | null;
  } | null;
  abutment: BridgeEnd | null; approach_start: BridgeEnd | null; approach_end: BridgeEnd | null;
  barrier?: Barrier | null;
  assumed?: boolean; // kích thước còn là số giả định
};
export type BridgeState = {
  bridges: string[]; placed: boolean; road_changed: boolean; note: string | null;
  declaration: { form: BridgeDeclaration; declared_by: string; road_file: string } | null;
};

export type BridgeFile = {
  id: string;
  declaration?: BridgeDeclaration;
  blob: Blob; lon: number; lat: number; height: number; warnings: string;
  convergence: number;    // phương vị thật của trục Bắc lưới chiếu (độ)
  line: Position[];       // tim cầu, để đưa khung nhìn tới đúng cầu
  ground?: number;        // cao độ nền giả định đã dùng khi dựng
  road?: Blob;            // thân đường không có mái đất dưới cầu
};

export const projectPath = (id: string) => "/drawing/projects/" + encodeURIComponent(id);

function buildWarnings(response: Response) {
  const raw = response.headers.get("X-Build-Warnings") ?? "";
  try { return decodeURIComponent(raw); } catch { return raw; }
}

const groundQuery = (ground?: number) => ground === undefined ? "" : "ground_m=" + encodeURIComponent(ground);

export async function loadBridge(id: string, bridge: string, ground: number | undefined, signal: AbortSignal): Promise<BridgeFile> {
  const query = groundQuery(ground);
  const response = await requestResponse(`${projectPath(id)}/structures/${encodeURIComponent(bridge)}/bridge.glb${query && "?" + query}`,
    { cache: "no-store", signal });
  const [lon, lat, height] = ["Lon", "Lat", "Height"].map(k => {
    const value = response.headers.get("X-Origin-" + k);
    if (!value?.trim() || !Number.isFinite(Number(value))) throw Error("Thiếu tọa độ gốc mô hình cầu.");
    return Number(value);
  });
  return {
    id: bridge, lon, lat, height, ground, blob: await response.blob(), warnings: buildWarnings(response),
    convergence: Number(response.headers.get("X-Grid-Convergence")) || 0,
    line: JSON.parse(response.headers.get("X-Bridge-Line") ?? "[]") as Position[],
  };
}

/** Tải tệp IFC, trả danh sách cảnh báo của lần xuất. */
export async function downloadIfc(id: string, ground?: number): Promise<string[]> {
  const query = ["placed=true", groundQuery(ground)].filter(Boolean).join("&");
  const response = await requestResponse(`${projectPath(id)}/infra.ifc?${query}`, { cache: "no-store" });
  const warnings = buildWarnings(response);
  download(await response.blob(), "cau.ifc");
  return warnings.split(" | ").filter(Boolean);
}
