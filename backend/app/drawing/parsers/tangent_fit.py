"""Khớp một nét dò được thành chuỗi đoạn thẳng và cung tròn nối tiếp tuyến với nhau.

Khác bộ khớp tham lam của nét vector: nét dò trên hình luôn có sai số, khớp từng khúc riêng thì chỗ nối bị gãy và
đoạn thẳng dễ thành cung bán kính rất lớn. Ở đây cả tuyến là một đường (điểm đầu, hướng đầu, chiều dài và độ cong từng
đoạn), chỉnh một lần bằng bình phương tối thiểu. Chọn số cung ít nhất mà vẫn nằm trong dung sai.
"""

from dataclasses import dataclass
from itertools import groupby

import numpy as np
from scipy import ndimage
from scipy.optimize import least_squares

_MAX_CURVES = 25
_MIN_TURN = np.radians(0.6)  # góc ngoặt nhỏ hơn mức này coi như thẳng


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


def _errors(params: np.ndarray, points: np.ndarray, share: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Độ lệch vuông góc của từng điểm, và độ lệch dọc tuyến ở hai đầu."""
    total = params[3 : 4 + 2 * ((len(params) - 4) // 3)].sum()
    s = share * total
    for _ in range(2):  # trượt dọc tuyến tới chân đường vuông góc
        where, heading, _ = _at(params, s)
        gap = points - where
        slip = gap[:, 0] * np.cos(heading) + gap[:, 1] * np.sin(heading)
        s = np.clip(s + slip, 0, total)
    where, heading, _ = _at(params, s)
    gap = points - where
    off = -gap[:, 0] * np.sin(heading) + gap[:, 1] * np.cos(heading)
    tips, heading, _ = _at(params, np.array([0.0, total]))
    gap = points[[0, -1]] - tips
    return off, gap[:, 0] * np.cos(heading) + gap[:, 1] * np.sin(heading)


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


def _solve(points: np.ndarray, share: np.ndarray, length: float, heading: float, curves: list) -> np.ndarray:
    edges = [0.0, *(v for a, b, _ in curves for v in (a, b)), length]
    lines = [edges[i + 1] - edges[i] for i in range(0, len(edges), 2)]
    arcs = [b - a for a, b, _ in curves]
    first = np.array([*points[0], heading, *lines, *arcs, *(c for *_, c in curves)])
    n = len(curves)
    low = np.array([-np.inf] * 3 + [0.0] * (n + 1) + [1e-3 * length] * n + [-np.inf] * n)
    first = np.maximum(first, low + 1e-9)
    scale = np.array([1.0] * 2 + [1 / length] + [1.0] * (2 * n + 1) + [1 / length] * n)

    def cost(p: np.ndarray) -> np.ndarray:
        return np.concatenate(_errors(p, points, share))

    return least_squares(cost, first, bounds=(low, np.inf), x_scale=scale, loss="soft_l1", max_nfev=60).x


def fit_tangent(points: np.ndarray, tolerance: float) -> list[Piece] | None:
    """Các đoạn nối tiếp tuyến, hoặc None nếu nét không phải dạng thẳng và cung (khi đó dùng bộ khớp khác)."""
    steps = np.hypot(*np.diff(points, axis=0).T)
    along = np.concatenate([[0], np.cumsum(steps)])
    length = float(along[-1])
    even = np.linspace(0, length, len(points))
    points = np.column_stack([np.interp(even, along, points[:, i]) for i in (0, 1)])
    share = even / length
    direction = np.diff(points, axis=0)
    turn = np.unwrap(np.arctan2(direction[:, 1], direction[:, 0]))
    middle = (even[1:] + even[:-1]) / 2
    best: tuple[int, np.ndarray] | None = None
    tried = set()
    for part in (0.05, 0.03, 0.018, 0.01):
        for floor in (0.6, 0.3, 0.15):  # rad trên cả chiều dài tuyến
            curves = _guess(turn, middle, part * length, floor / length)
            key = tuple(round(v / length, 3) for a, b, _ in curves for v in (a, b))
            if key in tried or len(curves) > _MAX_CURVES or (best and len(curves) >= best[0]):
                continue
            tried.add(key)
            params = _solve(points, share, length, float(np.median(turn[:5])), curves)
            if np.abs(_errors(params, points, share)[0]).max() <= tolerance:
                best = len(curves), params
    if best is None:
        return None
    return _pieces(_without_idle(best[1], points, share, length, tolerance), points, share)


def _without_idle(params: np.ndarray, points: np.ndarray, share: np.ndarray, length: float, tolerance: float) -> np.ndarray:
    """Bỏ dần cung thừa: cung nào bỏ đi mà nét vẫn trong dung sai thì không có căn cứ để giữ."""
    while (count := (len(params) - 4) // 3) > 0:
        turns = np.abs(params[4 + 2 * count :])
        drop = int(np.argmin(turns))
        _, headings, lengths, bends = _walk(params)
        ends = np.cumsum(lengths)
        curves = [
            (float(ends[2 * i]), float(ends[2 * i + 1]), float(bends[2 * i + 1] * lengths[2 * i + 1]))
            for i in range(count)
            if i != drop
        ]
        simpler = _solve(points, share, length, float(headings[0]), curves)
        if np.abs(_errors(simpler, points, share)[0]).max() > tolerance:
            return params
        params = simpler
    return params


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
