"""Dò nét tim tuyến trên hình (bản quét, ảnh chụp) theo các điểm người dùng chạm.

Người dùng chỉ ra nét cần dò: đầu, cuối và có thể vài điểm giữa. Bộ dò không tự chọn nét nào là tim tuyến.
Hai bước: tìm đường trên hình thu nhỏ bằng đáp ứng nét kéo dài (nối được nét chấm gạch), rồi lần lại trên hình
đủ nét trong một dải hẹp và lấy tâm nét.

Mọi hằng số ở đây là tham số xử lý ảnh, giả định minh họa, chưa duyệt. Không phải ngưỡng tiêu chuẩn.
"""

from itertools import pairwise
from math import ceil, cos, pi, sin

import numpy as np
from scipy import ndimage
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

MAX_SIDE = 3000  # điểm ảnh, cạnh dài của hình đem dò
_COARSE_SIDE = 600
_ANGLES = 16
_REACH = 9  # nửa chiều dài mẫu dò trên hình thu nhỏ, đủ vượt khoảng hở của nét chấm gạch
_BAND = 2  # nửa bề rộng dải dò lại, tính bằng ô của hình thu nhỏ
_SNAP = 0.02  # ngón tay chạm lệch tối đa, so với cạnh dài
_THICKEST = 30  # điểm ảnh, nửa bề dày nét lớn nhất còn lần theo tâm được
_STEP = 6.0  # điểm ảnh giữa hai đỉnh đầu ra
_OFFSETS = [(0, 1), (1, 0), (1, 1), (1, -1)]


class RasterTraceError(ValueError):
    """Không dò được nét theo các điểm đã chạm."""


def ink_of(rgb: np.ndarray) -> np.ndarray:
    """Độ đậm của nét 0..1 so với nền giấy quanh nó, nền sáng tối không đều vẫn dùng được."""
    dark = np.median(rgb.min(axis=2)) < 100  # nền đen kiểu màn hình CAD
    level = (255 - rgb.max(axis=2)) if dark else rgb.min(axis=2)
    level = ndimage.gaussian_filter(level.astype(np.float32), 0.7)
    cell = max(4, ceil(max(level.shape) / 100))
    # Phần lớn mỗi ô là giấy, nên lấy mức sáng cao thay vì cao nhất để không ăn theo nhiễu.
    paper = ndimage.gaussian_filter(np.percentile(_cells(level, cell), 75, axis=(1, 3)), 1.5, mode="nearest")
    rows = np.clip((np.arange(level.shape[0]) + 0.5) / cell - 0.5, 0, paper.shape[0] - 1)
    cols = np.clip((np.arange(level.shape[1]) + 0.5) / cell - 0.5, 0, paper.shape[1] - 1)
    r0, c0 = np.minimum(rows.astype(int), max(0, paper.shape[0] - 2)), np.minimum(cols.astype(int), max(0, paper.shape[1] - 2))
    r1, c1 = np.minimum(r0 + 1, paper.shape[0] - 1), np.minimum(c0 + 1, paper.shape[1] - 1)
    wr, wc = (rows - r0).astype(np.float32)[:, None], (cols - c0).astype(np.float32)
    top = paper[r0][:, c0] * (1 - wc) + paper[r0][:, c1] * wc
    bottom = paper[r1][:, c0] * (1 - wc) + paper[r1][:, c1] * wc
    drop = top * (1 - wr) + bottom * wr - level
    noise = 1.48 * float(np.median(np.abs(drop - np.median(drop))))
    floor = max(12.0, 3.5 * noise)
    strong = drop[drop > 2 * floor]
    contrast = max(40.0, float(np.percentile(strong, 60)) if strong.size else 40.0)
    return np.clip((drop - floor) / max(10.0, 0.7 * contrast - floor / 2), 0, 1)


def _cells(a: np.ndarray, n: int) -> np.ndarray:
    """Chia thành ô n × n, mép thiếu thì lặp lại: mảng (hàng ô, n, cột ô, n)."""
    h, w = a.shape
    padded = np.pad(a, ((0, -h % n), (0, -w % n)), mode="edge")
    return padded.reshape(padded.shape[0] // n, n, padded.shape[1] // n, n)


def _line_response(ink: np.ndarray) -> np.ndarray:
    """Trung bình độ đậm dọc hướng có nhiều nét nhất qua mỗi ô: khoảng hở giữa hai gạch vẫn được điểm cao."""
    best = np.zeros_like(ink)
    h, w = ink.shape
    padded = np.pad(ink, _REACH)
    for a in range(_ANGLES):
        dx, dy = cos(pi * a / _ANGLES), sin(pi * a / _ANGLES)
        total = np.zeros_like(ink)
        for t in range(-_REACH, _REACH + 1):
            r, c = _REACH + round(t * dy), _REACH + round(t * dx)
            total += padded[r : r + h, c : c + w]
        np.maximum(best, total / (2 * _REACH + 1), out=best)
    return best


def _route(cost: np.ndarray, allowed: np.ndarray, stops: list[tuple[int, int]]) -> np.ndarray:
    """Đường rẻ nhất qua lần lượt các điểm dừng (hàng, cột), chỉ đi trong vùng cho phép."""
    index = np.full(cost.shape, -1, dtype=np.int32)
    index[allowed] = np.arange(int(allowed.sum()), dtype=np.int32)
    cells = np.argwhere(allowed)
    rows, cols, weights = [], [], []
    h, w = cost.shape
    for dr, dc in _OFFSETS:
        a = (slice(0, h - dr), slice(max(0, -dc), w - max(0, dc)))
        b = (slice(dr, h), slice(max(0, dc), w - max(0, -dc)))
        both = allowed[a] & allowed[b]
        rows.append(index[a][both])
        cols.append(index[b][both])
        weights.append((cost[a][both] + cost[b][both]) / 2 * (2**0.5 if dr and dc else 1))
    n = len(cells)
    graph = coo_matrix((np.concatenate(weights), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)).tocsr()
    path: list[int] = []
    for a, b in pairwise(int(index[s]) for s in stops):
        _, before = dijkstra(graph, directed=False, indices=a, return_predecessors=True)
        leg = [b]
        while leg[-1] != a:
            step = int(before[leg[-1]])
            if step < 0:
                raise RasterTraceError("Không tìm được đường nối giữa các điểm đã chạm.")
            leg.append(step)
        path.extend(leg[::-1][1 if path else 0 :])
    return cells[path]


def _snap(ink: np.ndarray, taps: list[tuple[float, float]]) -> list[tuple[int, int]]:
    """Đưa điểm chạm (cột, hàng) về nét gần nhất, tránh vết bẩn lẻ."""
    reach = max(6, round(_SNAP * max(ink.shape)))
    solid = ndimage.uniform_filter(ink, 5) * (ink > 0.5)
    stops = []
    for n, (x, y) in enumerate(taps, start=1):
        c, r = round(x), round(y)
        r0, c0 = max(0, r - reach), max(0, c - reach)
        window = solid[r0 : r + reach + 1, c0 : c + reach + 1]
        near = np.argwhere(window > 0.2)
        gaps = np.hypot(near[:, 0] + r0 - y, near[:, 1] + c0 - x)
        if not len(near) or gaps.min() > reach:
            raise RasterTraceError(f"Điểm chạm {n} không nằm gần nét nào. Hãy phóng to hình rồi chạm đúng lên nét.")
        stops.append((int(near[gaps.argmin()][0]) + r0, int(near[gaps.argmin()][1]) + c0))
    return stops


def _middle(ink: np.ndarray, stop: tuple[int, int]) -> tuple[int, int]:
    """Từ mép nét dày leo vào giữa nét, nếu không đầu tuyến bị lệch và khớp ra một cung rất nhỏ không có thật."""
    r0, c0 = max(0, stop[0] - _THICKEST), max(0, stop[1] - _THICKEST)
    depth = ndimage.distance_transform_edt(ink[r0 : stop[0] + _THICKEST + 1, c0 : stop[1] + _THICKEST + 1] > 0.5)
    r, c = stop[0] - r0, stop[1] - c0
    while True:
        near = depth[max(0, r - 1) : r + 2, max(0, c - 1) : c + 2]
        dr, dc = np.unravel_index(int(np.argmax(near)), near.shape)
        if near[dr, dc] <= depth[r, c] + 0.2:
            return r + r0, c + c0
        r, c = max(0, r - 1) + int(dr), max(0, c - 1) + int(dc)


def _half_width(ink: np.ndarray, path: np.ndarray) -> float:
    """Nửa bề dày nét, đo quanh vài chục chỗ trên đường dò."""
    found = []
    for r, c in path[np.linspace(0, len(path) - 1, 60).astype(int)]:
        r0, c0 = max(0, r - 2 * _THICKEST), max(0, c - 2 * _THICKEST)
        depth = ndimage.distance_transform_edt(ink[r0 : r + 2 * _THICKEST + 1, c0 : c + 2 * _THICKEST + 1] > 0.5)
        r, c = r - r0, c - c0
        reach = max(1, round(depth[r, c])) + 1  # tâm nét cách đây không quá nửa bề dày
        found.append(depth[max(0, r - reach) : r + reach + 1, max(0, c - reach) : c + reach + 1].max())
    return float(np.median(found))


def trace_ink(rgb: np.ndarray, taps: list[tuple[float, float]]) -> tuple[np.ndarray, float]:
    """Nét qua các điểm chạm. Trả các đỉnh (cột, hàng) ở tâm nét và phần chiều dài thật sự có mực."""
    ink = ink_of(rgb)
    stops = [_middle(ink, stop) for stop in _snap(ink, taps)]
    for a, b in pairwise(stops):
        if np.hypot(a[0] - b[0], a[1] - b[1]) < 12:
            raise RasterTraceError("Hai điểm chạm liền nhau quá gần. Hãy chạm hai đầu của nét.")
    n = max(1, ceil(max(ink.shape) / _COARSE_SIDE))
    response = np.minimum(1, _line_response(_cells(ink, n).max(axis=(1, 3))) / 0.6)
    rough = _route(
        1 + 24 * (1 - response) ** 2, np.ones(response.shape, dtype=bool), [(r // n, c // n) for r, c in stops]
    )
    band = np.zeros(response.shape, dtype=bool)
    band[tuple(rough.T)] = True
    band = ndimage.binary_dilation(band, np.ones((3, 3)), iterations=_BAND)
    fine_band = np.repeat(np.repeat(band, n, axis=0), n, axis=1)[: ink.shape[0], : ink.shape[1]]
    path = _route(1 + 12 * (1 - ink) ** 2, fine_band, stops)
    covered = ndimage.maximum_filter(ink, 3)[tuple(path.T)] > 0.4
    _check_gaps(path, covered)
    half = min(_THICKEST / 2, _half_width(ink, path))
    if half > 3:
        # Trong nét dày chỗ nào cũng đậm như nhau nên đường đi lệch về một mép. Làm mờ để giữa nét đậm nhất rồi đi lại.
        soft = ndimage.gaussian_filter(ink, 0.7 * half)
        soft = np.minimum(1, soft / max(1e-6, float(np.percentile(soft[tuple(path.T)], 90))))
        path = _route(1 + 40 * (1 - soft) ** 2, fine_band, stops)
    line = _center_line(ink, path, max(6, round(2.4 * half)), max(4.0, half))
    reach = max(6, round(_SNAP * max(ink.shape)))
    line = _to_tip(ink, _to_tip(ink, line, reach)[::-1], reach)[::-1]
    return line, float(covered.mean())


def _to_tip(ink: np.ndarray, line: np.ndarray, reach: int) -> np.ndarray:
    """Ngón tay hay chạm hụt đầu nét: nếu nét tắt hẳn ngay sau điểm cuối thì kéo tới đúng chỗ tắt."""
    way = line[-1] - line[max(0, len(line) - 6)]
    way = way / max(float(np.hypot(*way)), 1e-9)
    steps = np.arange(0, reach + 0.5, 0.5)
    spots = line[-1] + steps[:, None] * way
    inked = ndimage.map_coordinates(ink, [spots[:, 1], spots[:, 0]], order=1, mode="constant") > 0.4
    if not inked[0]:
        return line
    tip = steps[len(inked) - 1 - int(np.argmax(inked[::-1]))]
    if tip < 1 or tip > 0.6 * reach:  # nét còn chạy tiếp: người dùng muốn dừng ở đây
        return line
    return np.vstack([line, line[-1] + tip * way])


def _check_gaps(path: np.ndarray, covered: np.ndarray) -> None:
    gap = longest = 0
    for hit in covered:
        gap = 0 if hit else gap + 1
        longest = max(longest, gap)
    if covered.mean() < 0.4 or longest > max(40, 0.08 * len(path)):
        raise RasterTraceError(
            "Nét giữa các điểm chạm quá mờ hoặc bị đứt đoạn dài. Hãy chạm thêm vài điểm giữa nằm trên nét, "
            "hoặc dùng bản quét rõ hơn."
        )


def _center_line(ink: np.ndarray, path: np.ndarray, reach: int, smoothing: float) -> np.ndarray:
    """Đường răng cưa theo điểm ảnh thành đường qua tâm nét, đỉnh cách nhau khoảng `_STEP` điểm ảnh."""
    p = path[:, ::-1].astype(float)
    smooth = ndimage.gaussian_filter1d(p, smoothing, axis=0, mode="nearest")
    tangent = np.gradient(smooth, axis=0)
    tangent /= np.maximum(np.hypot(*tangent.T), 1e-9)[:, None]
    normal = np.column_stack([-tangent[:, 1], tangent[:, 0]])
    offsets = np.arange(-reach, reach + 0.25, 0.5)
    samples = p[:, None, :] + offsets[None, :, None] * normal[:, None, :]
    values = ndimage.map_coordinates(ink, [samples[..., 1], samples[..., 0]], order=1, mode="nearest")
    # Chỉ lấy phần mực liền với đường dò, không lấy nét song song bên cạnh.
    middle = len(offsets) // 2
    for side in (slice(middle, None), slice(middle, None, -1)):
        part = values[:, side]
        started = np.maximum.accumulate(part > 0.3, axis=1)
        part[np.maximum.accumulate(started & (part <= 0.3), axis=1)] = 0
    weight = values.sum(axis=1)
    shift = np.where(weight > 0, (values * offsets).sum(axis=1) / np.maximum(weight, 1e-9), 0)
    points = p + shift[:, None] * normal
    # Chỗ hở nối thẳng giữa hai đầu mực, rồi làm mịn sai số lượng tử.
    known = weight > 1.0
    if known.sum() >= 2:
        order = np.arange(len(points))
        points = np.column_stack([np.interp(order, order[known], points[known, i]) for i in (0, 1)])
    ends = points[[0, -1]].copy()
    # Phản xạ lẻ ở hai đầu để làm mịn không kéo đầu nét vào trong.
    k = min(12, len(points) - 1)
    padded = np.vstack([2 * ends[0] - points[k:0:-1], points, 2 * ends[1] - points[-2 : -k - 2 : -1]])
    points = ndimage.gaussian_filter1d(padded, 3, axis=0)[k:-k]
    along = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(points, axis=0).T))])
    count = max(3, round(along[-1] / _STEP))
    at = np.linspace(0, along[-1], count + 1)
    return np.column_stack([np.interp(at, along, points[:, i]) for i in (0, 1)])
