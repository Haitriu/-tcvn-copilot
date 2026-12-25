// Kiểu dữ liệu và lời gọi máy chủ của Xưởng 3D. Cùng dạng với backend/app/infra/studio.py, strength.py và words.py.
import { postJson, request, requestResponse } from "../../api";
import { projectPath, type BridgeDeclaration, type BridgeState } from "../bridge";

export type XYZ = [number, number, number];
type Mesh = { positions: string; indices: string };
export type Kind = "deck" | "pier" | "abutment" | "approach" | "barrier" | "footing" | "pile";
export type Piece = Mesh & {
  id: string; kind: Kind; part: string; owner: string; index: number; label: string; material: string; volume_m3: number;
};
export type Layer = Mesh & { name: "mat_duong" | "le" | "dai_phan_cach" | "vach" };
export type PathPoint = { sta: number; at: XYZ; bearing: number };
export type StudioModel = {
  id: string; pieces: Piece[]; layers: Layer[]; path: PathPoint[]; joints: PathPoint[];
  one_way: boolean; width: [number, number]; ground: number | null; origin: XYZ; convergence: number; warnings: string[];
};
export type StrengthInput = {
  scheme: "simple" | "continuous"; e_mpa: number; density_kn_m3: number; dead_kn_m: number; live_kn_m: number; truck_kn: number;
};
export type StrengthResult = {
  sta: number[]; deflection_mm: number[]; tension_mpa: number[]; reactions_kn: number[];
  truck_sta: number[]; truck_deflection_mm: number[][]; notes: string[];
  spans: {
    index: number; length: number; self_weight_kn: number; deflection_mm: number; ratio: number | null;
    moment_max_knm: number; moment_min_knm: number; tension_mpa: number;
  }[];
};
export type CommandResult = {
  form: BridgeDeclaration; changes: { path: string; label: string; old: string; new: string }[]; unread: string[]; by: "rules" | "ai";
};
export type SpanLayout = { sta_from: number; approach_start_m: number | null; approach_end_m: number | null; wall_m: number; spans: number[]; depths: number[]; pier_pile_m: number | null; abutment_pile_m: number | null; volumes: Record<"deck" | "body" | "pile" | "barrier" | "approach", number> };
export type SpanOptions = { current: SpanLayout; options: SpanLayout[]; notes: string[] };
export type Version = { revision: string; current: boolean; declared_by: string; declared_at: string; form: BridgeDeclaration };

export const studioApi = (id: string) => {
  const base = projectPath(id) + "/infra/bridge";
  const post = <T,>(path: string, body: unknown, signal?: AbortSignal) =>
    request<T>(base + path, { method: "POST", body: JSON.stringify(body), signal });
  return {
    state: (signal: AbortSignal) => request<BridgeState>(base, { signal }),
    versions: (signal: AbortSignal) => request<Version[]>(base + "/versions", { signal }),
    preview: (form: BridgeDeclaration | null, signal: AbortSignal) => post<StudioModel>("/preview", form, signal),
    strength: (form: BridgeDeclaration | null, given: StrengthInput, signal: AbortSignal) =>
      post<StrengthResult>("/strength", { form, given }, signal),
    spans: (form: BridgeDeclaration, given: { clear_sta: number; clear_width: number; depth_max: number; wall_max?: number }, signal: AbortSignal) =>
      post<SpanOptions>("/spans", { form, ...given }, signal),
    command: (form: BridgeDeclaration, text: string) => post<CommandResult>("/command", { form, text }),
    save: (form: BridgeDeclaration) => postJson<{ warnings: string[] }>(base, form),
    file: async (form: BridgeDeclaration | null, format: string, scale: number) =>
      (await requestResponse(`${base}/export?format=${format}&scale=${scale}`, { method: "POST", body: JSON.stringify(form) })).blob(),
  };
};

export const problem = (e: unknown) => !(e instanceof Error) || e instanceof TypeError ? "Không kết nối được máy chủ."
  : e.message.startsWith("[") ? "Số liệu chưa đúng: kích thước phải lớn hơn 0 và số lượng nằm trong giới hạn." : e.message;

export const vn = (value: number, digits = 2) => value.toLocaleString("vi-VN", { maximumFractionDigits: digits });

function bytes(text: string) {
  const raw = atob(text), out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out.buffer;
}
export const floats = (text: string) => new Float32Array(bytes(text));
export const indices = (text: string) => new Uint32Array(bytes(text));

/** Trình tự thi công chỉ để minh họa thứ tự hợp lý, không phải biện pháp thi công. */
export function buildSteps(model: StudioModel): { label: string; ids: string[] }[] {
  const pick = (test: (p: Piece) => boolean) => model.pieces.filter(test).map(p => p.id);
  const layers = (names: string[]) => model.layers.filter(l => names.includes(l.name)).map(l => "layer/" + l.name);
  return [
    { label: "Thi công cọc", ids: pick(p => p.kind === "pile") },
    { label: "Đổ bệ móng", ids: pick(p => p.kind === "footing") },
    { label: "Dựng thân trụ và mố", ids: pick(p => p.kind === "abutment" || p.kind === "pier" && p.part !== "cap") },
    { label: "Đổ xà mũ trụ", ids: pick(p => p.part === "cap") },
    ...model.pieces.filter(p => p.kind === "deck").map(p => ({ label: `Lắp nhịp ${p.index + 1}`, ids: [p.id] })),
    { label: "Đắp cầu dẫn", ids: pick(p => p.kind === "approach") },
    { label: "Làm lan can", ids: pick(p => p.kind === "barrier") },
    { label: "Trải mặt đường", ids: layers(["mat_duong", "le", "dai_phan_cach"]) },
    { label: "Kẻ vạch", ids: layers(["vach"]) },
  ].filter(step => step.ids.length);
}
