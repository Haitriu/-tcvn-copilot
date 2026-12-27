import type { XY } from "./trace";

/** Khổ giấy thật [rộng, cao] theo mm, đúng chiều của ảnh sau khi nắn. `null` khi chỉ biết tỉ lệ cạnh khổ A. */
export type Paper = [number, number] | null;
const MAX_SIDE = 3000; // bằng cạnh dài máy chủ đem dò, lớn hơn không thêm nét
const A_RATIO = Math.SQRT2;

/** Xếp bốn điểm chạm theo chiều kim đồng hồ trên hình, bắt đầu từ góc trên trái. Người dùng chạm theo thứ tự nào cũng được. */
export function sortCorners(points: XY[]): XY[] {
  const cx = points.reduce((s, p) => s + p[0], 0) / 4, cy = points.reduce((s, p) => s + p[1], 0) / 4;
  const round = [...points].sort((a, b) => Math.atan2(a[1] - cy, a[0] - cx) - Math.atan2(b[1] - cy, b[0] - cx));
  const first = round.reduce((best, p, i) => p[0] + p[1] < round[best][0] + round[best][1] ? i : best, 0);
  return [...round.slice(first), ...round.slice(0, first)];
}

const gap = (a: XY, b: XY) => Math.hypot(b[0] - a[0], b[1] - a[1]);

/** Lỗi của bốn góc (điểm ảnh, đã xếp), hoặc chuỗi rỗng. */
export function cornersError(q: XY[]): string {
  if (q.some((p, i) => gap(p, q[(i + 1) % 4]) < 100)) return "Các góc quá gần nhau. Hãy chạm đúng bốn góc của tờ giấy.";
  const turn = q.map((p, i) => {
    const a = q[(i + 1) % 4], b = q[(i + 2) % 4];
    return ((a[0] - p[0]) * (b[1] - a[1]) - (a[1] - p[1]) * (b[0] - a[0])) / (gap(p, a) * gap(a, b));
  });
  return turn.every(t => t > 0.2) ? "" : "Bốn điểm chưa tạo thành hình tờ giấy. Hãy chạm lại bốn góc.";
}

/** Phép chiếu đưa ô vuông đơn vị vào tứ giác: u, v ở 0..1 thành điểm ảnh trên hình gốc. */
function projection([p0, p1, p2, p3]: XY[]) {
  const dx1 = p1[0] - p2[0], dx2 = p3[0] - p2[0], sx = p0[0] - p1[0] + p2[0] - p3[0];
  const dy1 = p1[1] - p2[1], dy2 = p3[1] - p2[1], sy = p0[1] - p1[1] + p2[1] - p3[1];
  const den = dx1 * dy2 - dx2 * dy1, g = (sx * dy2 - dx2 * sy) / den, h = (dx1 * sy - sx * dy1) / den;
  return [p1[0] - p0[0] + g * p1[0], p3[0] - p0[0] + h * p3[0], p0[0], p1[1] - p0[1] + g * p1[1], p3[1] - p0[1] + h * p3[1], p0[1], g, h];
}

/** Rộng chia cao của tờ giấy suy từ phối cảnh, coi tâm hình là tâm ống kính. `null` khi góc chụp không cho biết rõ.
 * Ảnh đã bị cắt xén thì số này sai, nên chỉ dùng để nhắc, không dùng để nắn. */
export function seenRatio(q: XY[], width: number, height: number): number | null {
  const [a, b, , d, e, , g, h] = projection(q.map(([x, y]): XY => [x - width / 2, y - height / 2]));
  if (Math.abs(g) < 0.03 && Math.abs(h) < 0.03) return Math.hypot(a, d) / Math.hypot(b, e); // chụp gần như thẳng
  const f2 = -(a * b + d * e) / (g * h), long = Math.max(width, height);
  if (!(f2 > (0.5 * long) ** 2 && f2 < (3 * long) ** 2)) return null;
  return Math.sqrt((a * a + d * d + f2 * g * g) / (b * b + e * e + f2 * h * h));
}

/** Tờ giấy nằm ngang hay dọc trong ảnh. */
export const lies = (q: XY[], width: number, height: number) =>
  (seenRatio(q, width, height) ?? (gap(q[0], q[1]) + gap(q[3], q[2])) / (gap(q[0], q[3]) + gap(q[1], q[2]))) >= 1;

/** Ảnh nắn phẳng từ bốn góc (điểm ảnh, đã xếp). Biết khổ giấy thì ghi độ phân giải thật để tỉ lệ in trên bản vẽ dùng được. */
export async function straighten(file: File, corners: XY[], paper: Paper, wide: boolean): Promise<File> {
  const bitmap = await createImageBitmap(file), w = bitmap.width, h = bitmap.height;
  const from = document.createElement("canvas");
  from.width = w; from.height = h;
  const read = from.getContext("2d", { willReadFrequently: true })!;
  read.fillStyle = "white"; read.fillRect(0, 0, w, h);
  read.drawImage(bitmap, 0, 0); bitmap.close();
  const src = read.getImageData(0, 0, w, h).data;
  from.width = from.height = 0; // trả bộ nhớ sớm, điện thoại giới hạn chặt

  const side = Math.min(MAX_SIDE, Math.max(...corners.map((p, i) => gap(p, corners[(i + 1) % 4]))));
  const ratio = paper ? paper[0] / paper[1] : wide ? A_RATIO : 1 / A_RATIO;
  // Độ phân giải trong tệp JPEG là số nguyên, nên chọn cỡ hình theo số đó.
  const fit = paper && Math.max(1, Math.floor(side / (Math.max(...paper) / 25.4)));
  const dpi = paper && (fit === 72 || fit === 96 ? fit - 1 : fit);  // máy chủ coi 72 và 96 là ảnh không ghi khổ giấy
  const W = Math.round(dpi ? paper[0] / 25.4 * dpi : ratio >= 1 ? side : side * ratio);
  const H = Math.round(dpi ? paper[1] / 25.4 * dpi : ratio >= 1 ? side / ratio : side);
  const to = document.createElement("canvas");
  to.width = W; to.height = H;
  const pen = to.getContext("2d")!, image = pen.createImageData(W, H), out = image.data;
  const [a, b, c, d, e, f, g, k] = projection(corners);
  for (let y = 0, o = 0; y < H; y++) for (let x = 0; x < W; x++, o += 4) {
    const u = (x + .5) / W, v = (y + .5) / H, z = g * u + k * v + 1;
    const sx = Math.min(w - 1.001, Math.max(0, (a * u + b * v + c) / z - .5)), sy = Math.min(h - 1.001, Math.max(0, (d * u + e * v + f) / z - .5));
    const x0 = sx | 0, y0 = sy | 0, fx = sx - x0, fy = sy - y0, i = (y0 * w + x0) * 4, j = i + w * 4;
    for (let n = 0; n < 3; n++)
      out[o + n] = (src[i + n] * (1 - fx) + src[i + 4 + n] * fx) * (1 - fy) + (src[j + n] * (1 - fx) + src[j + 4 + n] * fx) * fy;
    out[o + 3] = 255;
  }
  pen.putImageData(image, 0, 0);
  const blob = await new Promise<Blob | null>(done => to.toBlob(done, "image/jpeg", .92));
  if (!blob) throw new Error("Trình duyệt không tạo được ảnh đã nắn.");
  const data = new Uint8Array(await blob.arrayBuffer());
  return new File([dpi ? withDpi(data, dpi) : data], file.name.replace(/\.[^.]*$/, "") + "-nan-phang.jpg", { type: "image/jpeg" });
}

/** Ghi độ phân giải vào đầu tệp JPEG (đoạn JFIF), thêm đoạn này nếu trình duyệt không ghi sẵn. */
function withDpi(jpeg: Uint8Array<ArrayBuffer>, dpi: number) {
  const density = [1, dpi >> 8, dpi & 255, dpi >> 8, dpi & 255];
  if (jpeg[3] === 0xe0 && String.fromCharCode(...jpeg.slice(6, 10)) === "JFIF") { jpeg.set(density, 13); return jpeg; }
  const head = [0xff, 0xd8, 0xff, 0xe0, 0, 16, 0x4a, 0x46, 0x49, 0x46, 0, 1, 1, ...density, 0, 0];
  const out = new Uint8Array(head.length + jpeg.length - 2);
  out.set(head); out.set(jpeg.subarray(2), head.length);
  return out;
}
