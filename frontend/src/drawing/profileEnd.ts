type Point = { sta: number; curve_length: number | null };

/** Các đỉnh giữa của trắc dọc nằm trong tuyến dài `length` (null: chưa biết chiều dài).
 * Cong đứng kết thúc đúng cuối tuyến có thể vượt vài xăng-ti-mét do làm tròn: thu ngắn chứ không bỏ đỉnh. */
export function innerVertices<T extends Point>(points: T[], length: number | null): T[] {
  const inner = points.slice(1, -1);
  if (length === null) return inner;
  const end = (p: Point) => p.sta + (p.curve_length ?? 0) / 2;
  return inner.filter(p => p.sta < length && end(p) < length + 1)
    .map(p => p.curve_length && end(p) > length - .005 ? { ...p, curve_length: Math.floor((length - .005 - p.sta) * 20) / 10 } : p);
}
