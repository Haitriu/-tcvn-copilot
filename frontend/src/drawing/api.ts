import { download, get, postForm, postJson, request, requestResponse } from "../api";

export type RuleMode = "demo" | "verified";
export interface Coverage {
  mode: RuleMode;
  conclusion: "no_basis" | "partial" | "complete";
  outcomes: {
    rule_id:string;
    status:"pass"|"fail"|"not_applicable"|"insufficient_data"|"error";
    reason:string;
    findings:number;
  }[];
}

export type Position = [number, number, number?];
type Line = { type: "LineString"; coordinates: Position[] };
type Measurement = { value: number; unit: string };
export interface Violation {
  id: string;
  rule_id: string;
  title: string;
  severity: "high" | "medium" | "low" | "info";
  sta_from: number;
  sta_to: number;
  measured: Measurement;
  required: Measurement & { op: string };
  citation: { doc: string; clause: string; table: string };
  geometry: Line;
  explanation: string;
  confidence: "rule" | "needs_review";
}

export interface Drawing {
  model: {
    project: ProjectSettings;
    source: { file?: string; warnings: string[] };
    alignment: {
      start_station: number;
      horizontal: { sta_start: number; length: number }[];
      vertical: { sta: number; elev: number; curve_length?: number | null }[];
      superelevation: { sta: number; left_pct: number; right_pct: number }[];
    };
    typical_sections: unknown[];
  };
  centerline: Line;
  km_posts: { station: number; label: string; coordinates: Position }[];
  advisories: Violation[];
}

const root = "/drawing/projects";
export type RunStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled" | "unknown";
export interface RecentProject {
  id: string;
  name: string;
  owner_id: number | null;
  last_run_status: RunStatus | null;
}
export interface RecentProjectPage {
  items: RecentProject[];
  total: number;
  limit: number;
  offset: number;
}
export function listRecentProjects(offset: number, signal: AbortSignal) {
  return request<RecentProjectPage>(`${root}?limit=20&offset=${offset}`, { signal });
}

/** Loại mặt đường theo Bảng 5, QCVN 07-4:2023/BXD. Dốc ngang cho phép khác nhau theo loại. */
export const surfaces = {
  be_tong: "Bê tông nhựa, bê tông xi măng", be_tong_lap_ghep: "Bê tông xi măng lắp ghép", nhua_khac: "Nhựa loại khác",
  lat_da: "Lát đá tốt, phẳng", da_dam: "Đá dăm, cấp phối",
};
export type Surface = keyof typeof surfaces | "";

/** Cấp đường đô thị và các tốc độ thiết kế ghi ở Bảng 3, QCVN 07-4:2023/BXD. */
export const streets = {
  cao_toc_do_thi: { label: "Đường cao tốc đô thị", speeds: [100, 80, 60] }, truc_chinh: { label: "Đường trục chính đô thị", speeds: [100, 80, 60] },
  chinh_do_thi: { label: "Đường chính đô thị", speeds: [100, 80, 60] }, lien_khu_vuc: { label: "Đường liên khu vực", speeds: [80, 60] },
  chinh_khu_vuc: { label: "Đường chính khu vực", speeds: [60, 50] }, khu_vuc: { label: "Đường khu vực", speeds: [50, 40] },
  phan_khu_vuc: { label: "Đường phân khu vực", speeds: [40] }, nhom_nha_o: { label: "Đường nhóm nhà ở, đường cụt", speeds: [30, 20] },
};
export type Street = keyof typeof streets | "";

export function createProject(name: string, crs: string, speed: number, terrain: string, roadClass: string, surface: Surface = "", street: Street = "") {
  return postJson<{ id: string; warning: string }>(root, {
    name, crs, design_speed_kmh: speed, terrain, road_class: roadClass, surface: surface || null, street: street || null,
  });
}

export const roadClasses = {
  cao_toc: { label: "Đường cao tốc", speeds: [100, 120, 80] },
  do_thi: { label: "Đường đô thị", speeds: [60, 100, 80, 50, 40, 30, 20] },
};
/** Phần khai báo sửa được sau khi tạo dự án. */
export interface ProjectSettings {
  design_speed_kmh: number; road_class: string; terrain: string; surface: Surface | null; street: Street | null;
}
export function saveSettings(id: string, body: ProjectSettings) {
  return request<ProjectSettings>(`${root}/${encodeURIComponent(id)}/settings`, { method: "PUT", body: JSON.stringify(body) });
}

export const isIfc = (file: File) => /\.ifc$/i.test(file.name);
export interface DxfCandidate {
  layer: string; part: number; length_m: number; segments: number; arcs: number; line: [number, number][] | null;
  /** Hình nét theo đơn vị bản vẽ, có khi bản vẽ dùng tọa độ cục bộ và cần người dùng đặt lên bản đồ. */
  shape: [number, number][] | null;
}
export interface DxfPlan { default_layer: boolean; candidates: DxfCandidate[]; warnings: string[] }

/** Tệp ghi sẵn từng tuyến có tên, khác DXF chỉ có nét vẽ. */
export const hasRoutes = (file: File) => /\.(ifc|xml)$/i.test(file.name);

/** Danh sách nét DXF hoặc tuyến IFC, LandXML để người dùng chọn tim tuyến. */
export function readPlan(id: string, file: File) {
  const data = new FormData();
  data.append("file", file);
  return postForm<DxfPlan>(`${root}/${id}/${isIfc(file) ? "ifc" : hasRoutes(file) ? "landxml" : "dxf"}-plan`, data);
}
export interface DxfPlacement { start: [number, number]; toward: [number, number]; unit: number; flipped: boolean }
export function uploadFile(id: string, file: File, centerline?: DxfCandidate, place?: DxfPlacement) {
  const data = new FormData();
  data.append("file", file);
  const query = centerline ? "?" + new URLSearchParams([["layer", centerline.layer], ["part", String(centerline.part)],
    ...(place ? [...place.start.map(v => ["start", String(v)]), ...place.toward.map(v => ["toward", String(v)]), ["unit_m", String(place.unit)], ["swap_axes", String(place.flipped)]] : [])]) : "";
  return postForm<{ filename: string; warnings: string[] }>(`${root}/${id}/files${query}`, data);
}

export async function processProject(id: string, signal: AbortSignal, onStatus: (text: string) => void, mode: RuleMode = "demo") {
  const base = `${root}/${id}`;
  const result = await request<{ status: "queued" | "completed"; job_id: number | null; warning: string }>(
    base + "/process?mode=" + mode, { method: "POST", signal },
  );
  if (result.status === "queued") {
    while (true) {
      const job = await request<{ status: string }>(`/jobs/${result.job_id}`, { signal });
      if (job.status === "succeeded") break;
      if (job.status === "failed" || job.status === "cancelled") {
        throw new Error(`Tác vụ #${result.job_id} không hoàn thành. Kiểm tra bản vẽ hoặc xem mục Tác vụ.`);
      }
      onStatus(job.status === "queued" ? "Đang chờ xử lý…" : "Đang kiểm tra hình học tuyến…");
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
  }
  onStatus("Đang tải kết quả…");
  return loadProject(id,signal).catch(error=>{
    if (result.status === "completed") throw new Error(result.warning);
    throw error;
  }).then(data=>({...data,warning:result.warning}));
}

export async function loadProject(id:string,signal:AbortSignal) {
  const base=root+"/"+id;
  const [drawing, violations, coverage] = await Promise.all([
    request<Drawing>(base + "/model", { signal }),
    request<Violation[]>(base + "/violations", { signal }),
    request<Coverage>(base + "/coverage", { signal }).catch(error => {
      if (signal.aborted) throw error;
      return null;
    }),
  ]);
  return { drawing, violations, coverage, warning:"Kết quả đã lưu · Cần kiểm tra hiệu lực và đối chiếu ngưỡng." };
}

export async function fetchCorridor(id: string, signal: AbortSignal) {
  const response = await requestResponse(`${root}/${id}/corridor.glb`, { signal });
  const [lon, lat, height] = ["Lon", "Lat", "Height"].map(key => {
    const raw = response.headers.get("X-Origin-" + key);
    if (!raw?.trim() || !Number.isFinite(Number(raw))) throw new Error("Thiếu tọa độ gốc mô hình.");
    return Number(raw);
  });
  return { lon, lat, height, blob: await response.blob(), convergence: Number(response.headers.get("X-Grid-Convergence")) || 0 };
}

export async function exportReport(id: string): Promise<void> {
  download(await get<Blob>(`${root}/${id}/report.xlsx`), "report.xlsx");
}

/** Mở báo cáo ở thẻ mới. API cần header Authorization nên tải trước rồi mở bằng blob; thẻ bị chặn thì tải tệp về. */
export async function openReport(id: string): Promise<"opened" | "downloaded"> {
  // Phải mở ngay trong lúc bấm, chờ tải xong mới mở thì trình duyệt coi là cửa sổ tự bật.
  const page = window.open("", "_blank");
  try {
    if (page) {
      page.opener = null;
      page.document.title = "Đang lập báo cáo…";
      page.document.body.textContent = "Đang lập báo cáo…";
    }
    const report = await get<Blob>(`${root}/${encodeURIComponent(id)}/report.html`);
    if (!page || page.closed) {
      download(report, "bao-cao-so-bo.html");
      return "downloaded";
    }
    // Không thu hồi URL: người đọc còn tải lại hoặc lưu trang. Trình duyệt tự giải phóng khi đóng ứng dụng.
    page.location.replace(URL.createObjectURL(report));
    return "opened";
  } catch (error) {
    page?.close();
    throw error;
  }
}

export async function sendArea(id:string,points:Position[]){
  const data=new FormData();
  data.append("file",new Blob([JSON.stringify({type:"Feature",properties:{check_centerline:true},geometry:{type:"Polygon",coordinates:[[...points,points[0]]]}})],{type:"application/geo+json"}),"ranh-gioi.geojson");
  return postForm(root+"/"+id+"/layers",data);
}
export function sendSketch(id:string,body:unknown){
  return postJson<Awaited<ReturnType<typeof uploadFile>>>(root+"/"+id+"/sketch",body);
}
export type PdfPoint = [number, number];
export interface PdfElement {
  type: "line" | "arc";
  start_pt: PdfPoint;
  end_pt: PdfPoint;
  length_pt: number;
  radius_pt: number | null;
  dir: "left" | "right" | null;
  length_m: number | null;
  radius_m: number | null;
  label_radius_m: number | null;
  radius_deviation_pct: number | null;
}
export interface PdfPlanResult {
  status: "ok" | "needs_ocr" | "no_vector" | "no_candidate";
  page: number | null;
  page_count: number;
  unsized_image?: boolean;
  scale_denominator: number | null;
  scale_source: "text" | "parameter" | null;
  candidates: {
    id: string;
    layer: string | null;
    length_pt: number;
    length_m: number | null;
    bbox: [number, number, number, number];
    points_pt: PdfPoint[];
    points_local_m: PdfPoint[] | null;
    elements: PdfElement[];
  }[];
  labels: { kind: "station" | "radius" | "scale"; text: string; along_m: number | null }[];
  warnings: string[];
  page_size_pt: PdfPoint | null;
  /** Lý trình ở đầu nét C1, suy từ các nhãn Km cạnh tuyến. */
  start: { chainage_m: number; tolerance_m: number } | null;
}
interface SideWidths { lanes: number; lane_width: number; shoulder_width: number }
export interface PdfConfirmation {
  page: number | null;
  scale: number | null;
  layer: string | null;
  color: string | null;
  width: number | null;
  fit_tolerance_pt?: number;
  trace?: PdfPoint[];
  scale_from_points?: boolean;
  straightened?: { paper_mm: [number, number] | null };
  candidate: string;
  start: PdfPoint;
  toward: PdfPoint;
  lanes: number;
  lane_width: number;
  shoulder_width: number;
  median_width: number;
  crown_pct: number;
  right: SideWidths | null;
  one_way: boolean;
  section_changes: { sta: number; lanes: number; lane_width: number; shoulder_width: number; median_width: number; taper: number; right: SideWidths | null }[];
  profile: { sta: number; elev: number; curve_length?: number }[];
  confirmed: boolean;
}
export function readPdfPlan(id: string, file: File, options: Record<string, string>, signal: AbortSignal) {
  const data = new FormData();
  data.append("file", file);
  return request<PdfPlanResult>(`${root}/${id}/pdf-plan?${new URLSearchParams(options)}`, { method: "POST", body: data, signal });
}
export interface PdfProfile {
  pages: number[];
  start_chainage: number | null;
  length_m: number;
  points: { sta: number; elev: number; curve_length: number | null; curve_uncertainty: number | null; radius_m: number | null; label_radius_m: number | null }[];
  stakes: PdfPoint[];
  max_deviation_m: number;
  source: "chainage" | "total" | "step" | "typed";
  warnings: string[];
}
/** Một cọc trong bảng trắc dọc: lý trình, cao độ thiết kế. null là số không đọc được. */
export type Stake = [number | null, number | null];
/** Chỗ đáng ngờ trong bảng: chính cọc `row`, hoặc có thể thiếu cọc ngay trước, ngay sau nó. */
export interface StakeHint { row: number; kind: "row" | "before" | "after"; text: string }
/** Tính lại đỉnh trắc dọc từ bảng cọc người dùng đã sửa. Máy chủ không lưu gì. */
export function fitStakes(id: string, stakes: [number, number][], signal: AbortSignal) {
  return request<PdfProfile>(`${root}/${id}/profile-stakes`, { method: "POST", body: JSON.stringify({ stakes }), signal });
}
/** Đề xuất trắc dọc từ bảng số trong PDF. Máy chủ không lưu gì. */
export function readPdfProfile(id: string, file: File, page: string, signal: AbortSignal) {
  const data = new FormData();
  data.append("file", file);
  return request<PdfProfile>(`${root}/${id}/pdf-profile${page ? "?page=" + encodeURIComponent(page) : ""}`, { method: "POST", body: data, signal });
}
export type HalfSection = { lanes: number; lane_width: number; shoulder_width: number };
export interface PdfSection {
  page: number;
  strips: { width: number; count: number | null; kind: "lane" | "shoulder" | "soil" | "median" | "safety" | "sidewalk" | "other" | null; label: string | null }[];
  total_width: number;
  left: HalfSection | null;
  right: HalfSection | null;
  median_width: number | null;
  warnings: string[];
}
/** Đề xuất mặt cắt ngang từ dãy kích thước trong PDF. Máy chủ không lưu gì. */
export function readPdfSection(id: string, file: File, page: string, signal: AbortSignal) {
  const data = new FormData();
  data.append("file", file);
  return request<{ sections: PdfSection[] }>(`${root}/${id}/pdf-section${page ? "?page=" + encodeURIComponent(page) : ""}`, { method: "POST", body: data, signal });
}
/** Hình của một trang PDF hoặc của tệp ảnh, đã xoay đúng chiều. */
export async function pageImage(id: string, file: File, page: string, signal: AbortSignal) {
  const data = new FormData();
  data.append("file", file);
  return (await requestResponse(`${root}/${id}/pdf-plan/page${page ? "?page=" + encodeURIComponent(page) : ""}`, { method: "POST", body: data, signal })).blob();
}
/** Gửi lại PDF cùng lựa chọn của người dùng. Máy chủ tự đọc lại hình học, không nhận tọa độ tuyến từ đây. */
export function confirmPdfPlan(id: string, file: File, confirmation: PdfConfirmation) {
  const data = new FormData();
  data.append("file", file);
  data.append("confirmation", JSON.stringify(confirmation));
  return postForm<{ filename: string; warnings: string[] }>(`${root}/${id}/pdf-plan/confirm`, data);
}
export async function saveDrawing(id:string,kind:"plan.dxf"|"corridor.glb"){
  const response=await requestResponse(root+"/"+id+"/"+kind);
  download(await response.blob(),kind);
}
