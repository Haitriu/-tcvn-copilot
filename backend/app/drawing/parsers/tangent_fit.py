"""Khớp một nét dò được thành chuỗi đoạn thẳng và cung tròn nối tiếp tuyến với nhau.

Khác bộ khớp tham lam của nét vector: nét dò trên hình luôn có sai số, khớp từng khúc riêng thì chỗ nối bị gãy và
đoạn thẳng dễ thành cung bán kính rất lớn. Ở đây cả tuyến là một đường (điểm đầu, hướng đầu, chiều dài và độ cong từng
đoạn), chỉnh một lần bằng bình phương tối thiểu. Chọn số cung ít nhất mà vẫn nằm trong dung sai.
"""

from collections.abc import Callable
from dataclasses import dataclass
from itertools import groupby, pairwise

import numpy as np
from scipy import ndimage
from scipy.optimize import least_squares

_MAX_CURVES = 25
_MIN_TURN = np.radians(0.6)  # góc ngoặt nhỏ hơn mức này coi như thẳng
_FINE = 0.08  # phần của dung sai: nét khớp tới mức này thì không tìm thêm cung
_CLEARLY = 0.35  # mỗi cung thêm vào phải giảm sai số xuống dưới mức này, nếu không thì chỉ là chạy theo nét run
_CLOSER = 0.8  # như trên, khi nét còn nằm ngoài dung sai
_SAME = 1.25  # sai số tăng chưa tới mức này coi như không đổi
_DISTINCT = 1.15  # hai bán kính cạnh nhau phải lệch ít nhất chừng này lần mới tách
_FEWEST = 12  # số điểm ít nhất để xét riêng một khúc
_ROUGH = 12  # số bước chỉnh khi mới thăm dò cách tách
_KINK = 0.005  # phần của chiều dài tuyến
_SHORT = 0.03  # phần của chiều dài tuyến


class TooHard(Exception):
    """Đã thử hết số lần cho phép mà chưa ra tuyến."""


@dataclass(frozen=True)
class Piece:
    start: tuple[float, float]
    end: tuple[float, float]
    length: float
    curvature: float  # dương là rẽ trái, 0 là thẳng
    residual: float  # nét dò lệch khỏi đoạn này nhiều nhất


def _walk(params: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(điểm đầu, hướng đầu, chiều dài, độ cong) của từng đoạn, xen kẽ thẳng, cung, thẳng, …"""
    count = (len(params) - 4) // 3
    lengths = np.zeros(2 * count + 1)
    bends = np.zeros(2 * count + 1)
    lengths[0::2] = params[3 : 4 + count]
    lengths[1::2] = params[4 + count : 4 + 2 * count]
    bends[1::2] = params[4 + 2 * count :] / np.maximum(lengths[1::2], 1e-9)
    headings = params[2] + np.concatenate([[0], np.cumsum(lengths * bends)])
    steps = _advance(headings[:-1], lengths, bends)
    starts = params[:2] + np.vstack([np.zeros(2), np.cumsum(steps, axis=0)])
    return starts, headings, lengths, bends


def _advance(heading: np.ndarray, s: np.ndarray, bend: np.ndarray) -> np.ndarray:
    half = bend * s / 2
    chord = s * np.sinc(half / np.pi)
    return np.column_stack([chord * np.cos(heading + half), chord * np.sin(heading + half)])


def _at(params: np.ndarray, s: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    starts, headings, lengths, bends = _walk(params)
    ends = np.cumsum(lengths)
    which = np.minimum(np.searchsorted(ends, s, side="left"), len(lengths) - 1)
    local = s - (ends[which] - lengths[which])
    heading = headings[which] + bends[which] * local
    return starts[which] + _advance(headings[which], local, bends[which]), heading, which


def _feet(params: np.ndarray, points: np.ndarray, share: np.ndarray) -> np.ndarray:
    """Lý trình chân đường vuông góc hạ từ từng điểm xuống tuyến."""
    total = params[3 : 4 + 2 * ((len(params) - 4) // 3)].sum()
    s = share * total
    for _ in range(2):  # trượt dọc tuyến tới chân đường vuông góc
        where, heading, _ = _at(params, s)
        gap = points - where
        slip = gap[:, 0] * np.cos(heading) + gap[:, 1] * np.sin(heading)
        s = np.clip(s + slip, 0, total)
    return s


def _errors(params: np.ndarray, points: np.ndarray, share: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Độ lệch vuông góc của từng điểm, và độ lệch dọc tuyến ở hai đầu."""
    s = _feet(params, points, share)
    total = params[3 : 4 + 2 * ((len(params) - 4) // 3)].sum()
    where, heading, _ = _at(params, s)
    gap = points - where
    off = -gap[:, 0] * np.sin(heading) + gap[:, 1] * np.cos(heading)
    tips, heading, _ = _at(params, np.array([0.0, total]))
    gap = points[[0, -1]] - tips
    return off, gap[:, 0] * np.cos(heading) + gap[:, 1] * np.sin(heading)


def _slopes(params: np.ndarray, points: np.ndarray, share: np.ndarray) -> np.ndarray:
    """Đạo hàm của `_errors` theo từng tham số, tính bằng số phức (x + iy).

    Đổi độ cong một lượng nhỏ tại v làm phần tuyến phía sau quay quanh P(v), nên điểm P(s) dời i·(P(s) − P(v)).
    """
    starts, headings, lengths, bends = _walk(params)
    ends = np.cumsum(lengths)
    s = np.concatenate([_feet(params, points, share), [0.0, ends[-1]]])
    where, heading, _ = _at(params, s)
    at = (where @ [1, 1j])[:, None]
    tangent = np.exp(1j * heading)[:, None]
    knots = starts @ [1, 1j]
    past = s[:, None] >= ends
    turned = np.exp(1j * headings[1:])

    arc = slice(1, None, 2)
    size, bend = lengths[arc], bends[arc]
    u = np.clip(s[:, None] - (ends[arc] - size), 0, size)
    x = 1j * bend * u
    inside = knots[1:-1:2] + np.exp(1j * headings[1:-1:2]) * u * _mean_exp(x)
    lever = u * (at - inside) + np.exp(1j * headings[1:-1:2]) * u**2 * _mean_ramp(x)
    longer = past[:, arc] * (turned[arc] + 1j * bend * (at - knots[2::2])) - 1j * lever * bend / size
    ones = np.ones_like(at)
    moved = np.hstack([ones, 1j * ones, 1j * (at - knots[0]), past[:, 0::2] * turned[0::2], longer, 1j * lever / size])
    seen = -np.conj(tangent) * moved
    return np.vstack([seen[:-2].imag, seen[-2:].real])


def _mean_exp(x: np.ndarray) -> np.ndarray:
    """Tích phân của e^(xt) với t từ 0 tới 1."""
    small = np.abs(x) < 1e-2
    safe = np.where(small, 1, x)
    return np.where(small, 1 + x / 2 + x**2 / 6 + x**3 / 24, (np.exp(safe) - 1) / safe)


def _mean_ramp(x: np.ndarray) -> np.ndarray:
    """Tích phân của t·e^(xt) với t từ 0 tới 1."""
    small = np.abs(x) < 1e-2
    safe = np.where(small, 1, x)
    return np.where(small, 1 / 2 + x / 3 + x**2 / 8 + x**3 / 30, (np.exp(safe) * (safe - 1) + 1) / safe**2)


def _guess(turn: np.ndarray, along: np.ndarray, window: float, floor: float) -> list[tuple[float, float, float]]:
    """Các khúc cong (từ, tới, góc ngoặt) nhìn qua một cửa sổ làm mịn."""
    step = along[1] - along[0]
    bend = np.gradient(ndimage.gaussian_filter1d(turn, max(1.0, window / step), mode="nearest"), step)
    signs = np.where(np.abs(bend) > floor, np.sign(bend), 0).astype(int)
    curves, at = [], 0
    for sign, group in groupby(signs):
        size = len(list(group))
        if sign:
            a, b = at, min(at + size, len(turn) - 1)
            swept = float(np.sum(bend[a:b]) * step)
            if abs(swept) > _MIN_TURN:
                curves.append((float(along[a]), float(along[b]), swept))
        at += size
    return curves


@dataclass(frozen=True)
class _Fit:
    params: np.ndarray
    worst: float  # độ lệch lớn nhất
    rms: float

    @property
    def count(self) -> int:
        return (len(self.params) - 4) // 3

    def curves(self) -> list[tuple[float, float, float]]:
        """Các cung (từ, tới, góc ngoặt)."""
        _, _, lengths, bends = _walk(self.params)
        ends = np.cumsum(lengths)
        return [
            (float(ends[2 * i]), float(ends[2 * i + 1]), float(bends[2 * i + 1] * lengths[2 * i + 1]))
            for i in range(self.count)
        ]


@dataclass(frozen=True)
class _Trace:
    points: np.ndarray
    share: np.ndarray
    length: float
    heading: float
    left: list[int] | None = None  # số lần chỉnh còn được phép, dùng chung cho mọi khúc

    def solve(self, curves: list, closed: frozenset[int] = frozenset(), effort: int = 60) -> _Fit:
        """Chỉnh tuyến có các cung cho trước. Đoạn thẳng số `closed` bị ép về 0, tức hai cung hai bên chạm nhau."""
        if self.left is not None:
            if self.left[0] <= 0:
                raise TooHard
            self.left[0] -= 1
        length, n = self.length, len(curves)
        edges = [0.0, *(v for a, b, _ in curves for v in (a, b)), length]
        lines = [edges[i + 1] - edges[i] for i in range(0, len(edges), 2)]
        arcs = [b - a for a, b, _ in curves]
        first = np.array([*self.points[0], self.heading, *lines, *arcs, *(c for *_, c in curves)])
        low = np.array([-np.inf] * 3 + [0.0] * (n + 1) + [1e-3 * length] * n + [-np.inf] * n)
        high = np.full(len(low), np.inf)
        high[[3 + i for i in closed]] = 1e-6 * length
        first = np.clip(first, low + 1e-9, high / 2)
        scale = np.array([1.0] * 2 + [1 / length] + [1.0] * (2 * n + 1) + [1 / length] * n)

        def cost(p: np.ndarray) -> np.ndarray:
            return np.concatenate(_errors(p, self.points, self.share))

        def slopes(p: np.ndarray) -> np.ndarray:
            return _slopes(p, self.points, self.share)

        params = least_squares(cost, first, slopes, bounds=(low, high), x_scale=scale, loss="soft_l1", max_nfev=effort).x
        off = _errors(params, self.points, self.share)[0]
        return _Fit(params, float(np.abs(off).max()), float(np.sqrt(np.mean(off**2))))


    def part(self, low: float, high: float) -> "_Trace | None":
        """Khúc nét từ `low` tới `high`; None nếu quá ít điểm."""
        at = self.share * self.length
        inside = (at >= low) & (at <= high)
        if inside.sum() < _FEWEST:
            return None
        points, at = self.points[inside], at[inside]
        first = points[min(3, len(points) - 1)] - points[0]
        length = float(at[-1] - at[0])
        return _Trace(points, (at - at[0]) / length, length, float(np.arctan2(first[1], first[0])), self.left)


def fit_tangent(points: np.ndarray, tolerance: float, tries: int | None = None) -> list[Piece] | None:
    """Các đoạn nối tiếp tuyến, hoặc None nếu nét không phải dạng thẳng và cung (khi đó dùng bộ khớp khác).

    `tries` giới hạn số lần chỉnh cả tuyến, để nét ngoằn ngoèo không chiếm hết thời gian đọc.
    """
    steps = np.hypot(*np.diff(points, axis=0).T)
    along = np.concatenate([[0], np.cumsum(steps)])
    length = float(along[-1])
    even = np.linspace(0, length, len(points))
    points = np.column_stack([np.interp(even, along, points[:, i]) for i in (0, 1)])
    share = even / length
    direction = np.diff(points, axis=0)
    turn = np.unwrap(np.arctan2(direction[:, 1], direction[:, 0]))
    middle = (even[1:] + even[:-1]) / 2
    trace = _Trace(points, share, length, float(np.median(turn[:5])), None if tries is None else [tries])
    best: _Fit | None = None
    nearest: _Fit | None = None  # chưa cách nào trong dung sai thì giữ cách gần nhất để thử tách cung
    tried = set()
    for part in (0.05, 0.03, 0.018, 0.01):
        for floor in (0.6, 0.3, 0.15):  # rad trên cả chiều dài tuyến
            curves = _guess(turn, middle, part * length, floor / length)
            key = tuple(round(v / length, 3) for a, b, _ in curves for v in (a, b))
            if key in tried or len(curves) > _MAX_CURVES or (best and len(curves) >= best.count):
                continue
            tried.add(key)
            fit = trace.solve(curves)
            if fit.worst <= tolerance:
                best = fit
            if nearest is None or fit.rms < nearest.rms:
                nearest = fit
    within = best is not None
    if best is not None:
        best = _without_idle(trace, best, lambda _, simpler: simpler.worst <= tolerance)
    elif nearest is not None:
        best = nearest
    else:
        return None
    # Dung sai rộng hơn nhiều so với độ run của nét dò, nên một cung có thể đứng thay hai cung khác bán kính mà vẫn
    # "trong dung sai". Tách cung khi nét khớp hơn hẳn, rồi bỏ những cung không giúp gì.
    fine = _FINE * tolerance
    # Cung co lại thành một điểm gãy chỉ để chữa chỗ khớp sai, và nó giữ chân bước tách, nên thử tách khi không có nó.
    solid = [c for c in best.curves() if c[1] - c[0] > _KINK * length]
    finer = _split(trace, best if len(solid) == best.count else trace.solve(solid), fine, tolerance)
    if finer.rms <= best.rms:
        best = finer
    best = _without_idle(
        trace, best, lambda now, simpler: simpler.worst <= tolerance and simpler.rms <= max(fine, _SAME * now.rms)
    )
    best = _touching(trace, best, fine)
    # Cách ban đầu đã trong dung sai thì cách sau khớp sát hơn nói chung, dù vài điểm lẻ có thể nhô ra một chút.
    return _pieces(best.params, points, share) if within or best.worst <= tolerance else None


def _split(trace: _Trace, fit: _Fit, fine: float, tolerance: float) -> _Fit:
    """Xét từng cung trên khúc nét quanh nó, từ giữa đoạn thẳng trước tới giữa đoạn thẳng sau, rồi chỉnh lại cả tuyến."""
    curves = fit.curves()
    if fit.rms <= fine or not curves:
        return fit
    # Tuyến khớp có thể dài ngắn hơn nét một chút, còn điểm trên nét thì tính theo chiều dài nét.
    ends = [0.0, *(v for a, b, _ in curves for v in (a, b)), trace.length]
    out: list[tuple[float, float, float]] = []
    for i, (a, b, swept) in enumerate(curves):
        low, high = (ends[2 * i] + a) / 2, (b + ends[2 * i + 3]) / 2
        part = trace.part(low, high)
        alone = part.solve([(a - low, b - low, swept)]) if part else None
        found = _split_part(part, alone, fine, tolerance).curves() if part and alone else [(a - low, b - low, swept)]
        out += [(low + x, low + y, turn) for x, y, turn in found]
    return trace.solve(out) if len(out) > len(curves) else fit


def _split_part(trace: _Trace, fit: _Fit, fine: float, tolerance: float) -> _Fit:
    """Tách một cung thành hai hoặc ba cung cùng chiều chừng nào nét còn khớp hơn hẳn."""
    while fit.rms > fine and fit.count < _MAX_CURVES:
        curves = fit.curves()
        # Thăm dò nhanh, rồi chỉnh kỹ cách tách đôi và tách ba tốt nhất của từng cung: thăm dò dở dang chưa đủ để so
        # cung này với cung kia, hay hai với ba.
        rough = [
            min((trace.solve([*curves[:i], *parts, *curves[i + 1 :]], effort=_ROUGH) for parts in cuts), key=lambda f: f.rms)
            for i in _worst_curves(trace, fit)
            if abs(curves[i][2]) >= 2 * _MIN_TURN
            for cuts in _cuts(*curves[i])
        ]
        gain = _CLEARLY if fit.worst <= tolerance else _CLOSER
        good = [
            f
            for f in (trace.solve(f.curves()) for f in rough)
            if f.rms <= gain ** (f.count - fit.count) * fit.rms and _distinct(f)
        ]
        if not good:
            break
        fit = min(good, key=lambda f: f.rms)
    return fit


def _distinct(fit: _Fit) -> bool:
    """Các cung cạnh nhau có độ cong khác nhau rõ. Gần bằng nhau thì đó là nét run, không phải đổi bán kính."""
    bends = _walk(fit.params)[3][1::2]
    return all(a * b <= 0 or max(a / b, b / a) >= _DISTINCT for a, b in pairwise(bends))


def _worst_curves(trace: _Trace, fit: _Fit) -> list[int]:
    """Vài cung mà nét lệch nhiều nhất ở trong hoặc ngay cạnh."""
    off = _errors(fit.params, trace.points, trace.share)[0]
    _, _, which = _at(fit.params, trace.share * _walk(fit.params)[2].sum())
    loss = np.bincount(which, off**2, minlength=2 * fit.count + 1)
    near = loss[1::2] + loss[:-1:2] + loss[2::2]
    return [int(i) for i in np.argsort(-near)[:3]]


def _cuts(a: float, b: float, swept: float) -> tuple[list, list]:
    """Các cách tách đôi và cách tách ba một cung."""
    halves = []
    for at in (0.35, 0.65):
        for turn in (at * 0.6, 1 - (1 - at) * 0.6):  # cung trước thoải hơn, hoặc gắt hơn
            cut = a + at * (b - a)
            halves.append([(a, cut, turn * swept), (cut, b, (1 - turn) * swept)])
    one, two = a + 0.3 * (b - a), b - 0.3 * (b - a)
    return halves, [[(a, one, 0.15 * swept), (one, two, 0.7 * swept), (two, b, 0.15 * swept)]]  # thoải, gắt, thoải


def _without_idle(trace: _Trace, fit: _Fit, enough: Callable[[_Fit, _Fit], bool]) -> _Fit:
    """Bỏ dần cung thừa: cung nào bỏ đi mà nét vẫn khớp thì không có căn cứ để giữ."""
    while fit.count:
        curves = fit.curves()
        drop = min(range(len(curves)), key=lambda i: abs(curves[i][2]))
        simpler = trace.solve(curves[:drop] + curves[drop + 1 :])
        if not enough(fit, simpler):
            return fit
        fit = simpler
    return fit


def _touching(trace: _Trace, fit: _Fit, fine: float) -> _Fit:
    """Bỏ đoạn thẳng rất ngắn giữa hai cung nếu nét không cần nó."""
    closed: frozenset[int] = frozenset()
    for i in range(1, fit.count):
        if fit.params[3 + i] < _SHORT * trace.length:
            joined = trace.solve(fit.curves(), closed | {i})
            if joined.rms <= max(fine, _SAME * fit.rms):
                fit, closed = joined, closed | {i}
    return fit


def _pieces(params: np.ndarray, points: np.ndarray, share: np.ndarray) -> list[Piece]:
    starts, _, lengths, bends = _walk(params)
    off = np.abs(_errors(params, points, share)[0])
    _, _, which = _at(params, share * lengths.sum())
    return [
        Piece(
            (float(starts[i][0]), float(starts[i][1])),
            (float(starts[i + 1][0]), float(starts[i + 1][1])),
            float(lengths[i]),
            float(bends[i]),
            float(off[which == i].max(initial=0)),
        )
        for i in range(len(lengths))
        if lengths[i] > 0.05
    ]
