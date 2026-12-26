"""Khớp cao độ thiết kế tại các cọc thành đường đỏ: các dốc đều nối bằng đường cong đứng parabol."""

from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares

MAX_VERTICES = 25


@dataclass(frozen=True)
class GradeVertex:
    sta: float
    elev: float
    curve_length: float | None
    #: Sai số chuẩn của chiều dài cong đứng do số ghi trên bản vẽ bị làm tròn (m).
    curve_sigma: float | None = None


@dataclass(frozen=True)
class GradeLine:
    vertices: list[GradeVertex]  # gồm cả đầu và cuối
    deviation: float  # lệch lớn nhất so với cao độ ghi trên bản vẽ (m)


def _bend(sta: np.ndarray, at: float, length: float) -> np.ndarray:
    """Phần cao độ thêm vào sau đỉnh khi dốc đổi 1 đơn vị."""
    x = sta - at
    if length <= 0:
        return np.maximum(x, 0)
    inside = np.clip(x + length / 2, 0, length)
    return np.where(x >= length / 2, x, inside**2 / (2 * length))


def _solve(sta: np.ndarray, elev: np.ndarray, at: np.ndarray, length: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    basis = _basis(sta, at, length)
    weights = np.linalg.lstsq(basis, elev, rcond=None)[0]
    return weights, basis @ weights - elev


def _basis(sta: np.ndarray, at: np.ndarray, length: np.ndarray) -> np.ndarray:
    return np.column_stack([np.ones_like(sta), sta, *(_bend(sta, p, d) for p, d in zip(at, length, strict=True))])


def _refine(sta: np.ndarray, elev: np.ndarray, at: np.ndarray, length: np.ndarray):
    """Chỉnh vị trí đỉnh và chiều dài cong; dốc và cao độ giải tuyến tính trong từng bước."""
    n, span = len(at), float(sta[-1])

    def split(params: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        order = np.argsort(params[:n], kind="stable")
        p, d = params[:n][order], params[n:][order]
        room = np.diff(np.concatenate([[0], p, [span]])) - (np.concatenate([[0], d]) + np.concatenate([d, [0]])) / 2
        return order, p, d, room

    def errors(params: np.ndarray) -> np.ndarray:
        _, p, d, room = split(params)
        return np.concatenate([_solve(sta, elev, p, d)[1], np.minimum(room, 0)])  # các đường cong không được chồng nhau

    def slopes(params: np.ndarray) -> np.ndarray:
        # Đạo hàm khi hệ số tuyến tính luôn được giải lại (phép chiếu biến, dạng gần đúng của Kaufman).
        order, p, d, room = split(params)
        change = _solve(sta, elev, p, d)[0][2:]
        x = sta[:, None] - p
        safe = np.maximum(d, 1e-9)
        part = np.clip((x + d / 2) / safe, 0, 1)
        moves = np.hstack([-part * change, part * (1 - part) / 2 * change])
        q = np.linalg.qr(_basis(sta, p, d))[0]
        top = moves - q @ (q.T @ moves)
        low = np.zeros((n + 1, 2 * n))
        k = np.arange(n)
        low[k, k], low[k + 1, k], low[k, n + k], low[k + 1, n + k] = 1, -1, -0.5, -0.5
        jac = np.vstack([top, low * (room < 0)[:, None]])
        back = np.empty_like(jac)
        back[:, np.concatenate([order, n + order])] = jac
        return back

    low = np.concatenate([np.full(n, sta[0] + 1e-3), np.zeros(n)])
    high = np.concatenate([np.full(n, span - 1e-3), np.full(n, span)])
    start = np.clip(np.concatenate([at, length]), low + 1e-6, high - 1e-6)
    found = least_squares(errors, start, slopes, bounds=(low, high), x_scale=span / 20, max_nfev=60)
    _, p, d, _ = split(found.x)
    return p, d


def _curve_sigma(sta: np.ndarray, elev: np.ndarray, at: np.ndarray, length: np.ndarray, noise: float) -> np.ndarray:
    """Sai số chuẩn của chiều dài cong khi mỗi cao độ sai ngẫu nhiên cỡ `noise`."""
    change = _solve(sta, elev, at, length)[0][2:]
    part = np.clip((sta[:, None] - at + length / 2) / np.maximum(length, 1e-9), 0, 1)
    moves = np.hstack([-part * change, part * (1 - part) / 2 * change])
    full = np.hstack([_basis(sta, at, length), moves])
    size = np.maximum(np.linalg.norm(full, axis=0), 1e-12)
    cov = np.linalg.pinv((full / size).T @ (full / size))
    return noise * np.sqrt(np.maximum(np.diag(cov), 0))[-len(at) :] / size[-len(at) :]


def fit_grade(sta: np.ndarray, elev: np.ndarray, tolerance: float) -> GradeLine | None:
    """Ít đỉnh nhất mà mọi cọc lệch không quá `tolerance`; None nếu không mô tả được. `sta` tăng dần từ 0."""
    at, length = np.empty(0), np.empty(0)
    gap = float(np.median(np.diff(sta)))
    grid = np.linspace(0, sta[-1], min(200, 4 * len(sta)) + 2)[1:-1]
    seeds = [(float(p), d) for p in grid for d in (0.0, 4 * gap)]
    columns = np.column_stack([_bend(sta, p, d) for p, d in seeds])
    # Mỗi đỉnh cần bốn cọc trở lên thì mới xác định được, nếu không khớp kiểu gì cũng vừa.
    for _ in range(min(MAX_VERTICES, (len(sta) - 2) // 4) + 1):
        if _worst(sta, elev, at, length) <= tolerance:
            return _line(sta, elev, *_fewer(sta, elev, at, length, tolerance), tolerance)
        p, d = _next_vertex(sta, elev, at, length, seeds, columns)
        order = np.argsort(np.append(at, p))
        at, length = np.append(at, p)[order], np.append(length, d)[order]
        # Bắt đầu từ cong đang có và từ cong dài gần chạm nhau, rồi lấy kết quả sát hơn.
        room = np.diff(np.concatenate([[0], at, [sta[-1]]]))
        starts = [length, np.maximum(length, 0.8 * np.minimum(room[:-1], room[1:]))]
        options = [_refine(sta, elev, at, start) for start in starts]
        at, length = min(options, key=lambda o: float(np.sum(_solve(sta, elev, *o)[1] ** 2)))
    if _worst(sta, elev, at, length) > tolerance:
        return None
    return _line(sta, elev, *_fewer(sta, elev, at, length, tolerance), tolerance)


def _next_vertex(
    sta: np.ndarray, elev: np.ndarray, at: np.ndarray, length: np.ndarray, seeds: list, columns: np.ndarray
) -> tuple[float, float]:
    """Đỉnh thêm vào giảm sai số nhiều nhất khi giữ nguyên các đỉnh đang có."""
    q = np.linalg.qr(_basis(sta, at, length))[0]
    free = columns - q @ (q.T @ columns)
    size = np.sum(free**2, axis=0)
    gain = (free.T @ (elev - q @ (q.T @ elev))) ** 2 / np.where(size > 1e-6, size, np.inf)
    return seeds[int(np.argmax(gain))]


def suspect_stake(sta: np.ndarray, elev: np.ndarray, tolerance: float) -> tuple[int, float] | None:
    """Cọc duy nhất làm hỏng cả đường đỏ, và cao độ mà các cọc khác cho thấy tại đó.

    Một số sai làm cọc đó lệch một phía còn hai cọc kề lệch phía kia; chỗ đổi dốc thật thì không như vậy.
    """
    share = (sta[1:-1] - sta[:-2]) / (sta[2:] - sta[:-2])
    off = np.concatenate([[0], elev[1:-1] - elev[:-2] - share * (elev[2:] - elev[:-2]), [0]])
    beside = np.minimum(-off[:-2] * np.sign(off[1:-1]), -off[2:] * np.sign(off[1:-1]))
    spikes = np.flatnonzero((np.abs(off[1:-1]) > 3 * tolerance) & (beside > 0.2 * np.abs(off[1:-1]))) + 1
    for i in sorted(spikes, key=lambda i: -abs(off[i]))[:2]:
        s, z = np.delete(sta, i), np.delete(elev, i)
        if fit_grade(s, z, tolerance) is not None:
            return int(i), float(np.interp(sta[i], s, z))
    return None


def _worst(sta: np.ndarray, elev: np.ndarray, at: np.ndarray, length: np.ndarray) -> float:
    return float(np.max(np.abs(_solve(sta, elev, at, length)[1])))


def _fewer(
    sta: np.ndarray, elev: np.ndarray, at: np.ndarray, length: np.ndarray, tolerance: float
) -> tuple[np.ndarray, np.ndarray]:
    """Thêm dần từng đỉnh có thể tách một đường cong thành hai: gộp hoặc bỏ đỉnh khi bớt đi vẫn khớp."""
    while len(at):
        options = [(np.delete(at, i), np.delete(length, i)) for i in range(len(at))]
        for i in range(len(at) - 1):
            wide = at[i + 1] - at[i] + (length[i] + length[i + 1]) / 2
            for middle in ((at[i] + at[i + 1]) / 2, at[i], at[i + 1]):
                a, d = np.delete(at, i), np.delete(length, i)
                a[i], d[i] = middle, wide
                options.append((a, d))
        fits = []
        for a, d in options:
            if len(a):
                a, d = _refine(sta, elev, a, d)
            if (off := _worst(sta, elev, a, d)) <= tolerance:
                fits.append((off, a, d))
        if not fits:
            break
        _, at, length = min(fits, key=lambda fit: fit[0])
    return at, length


def _line(sta: np.ndarray, elev: np.ndarray, at: np.ndarray, length: np.ndarray, tolerance: float) -> GradeLine:
    # Cong quá ngắn so với khoảng cách cọc thì số liệu không cho thấy: coi như đổi dốc gãy.
    for i in range(len(at)):
        flat = length.copy()
        flat[i] = 0
        if length[i] and np.max(np.abs(_solve(sta, elev, at, flat)[1])) <= tolerance:
            length = flat
    sigma = np.zeros(len(at))
    if len(at):
        sigma = _curve_sigma(sta, elev, at, length, tolerance / 3)  # sai số làm tròn đặc trưng
    weights, off = _solve(sta, elev, at, length)
    grade = np.cumsum(weights[1:])
    knots = np.concatenate([[0], at, [sta[-1]]])
    heights = np.concatenate([[weights[0]], weights[0] + np.cumsum(grade * np.diff(knots))])
    middle = [
        GradeVertex(float(p), float(z), float(d) if d > 0 else None, float(s) if d > 0 else None)
        for p, z, d, s in zip(at, heights[1:-1], length, sigma, strict=True)
    ]
    ends = GradeVertex(0.0, float(heights[0]), None), GradeVertex(float(sta[-1]), float(heights[-1]), None)
    return GradeLine([ends[0], *middle, ends[1]], float(np.max(np.abs(off))))
