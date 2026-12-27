"""Tọa độ Đông + i Bắc, góc toán học tăng ngược chiều kim đồng hồ."""

from cmath import rect
from math import degrees, isclose, isfinite, radians, sin

import numpy as np

from app.drawing.models import Arc, Horizontal, Line, RoadModel, Spiral

_NODES, _WEIGHTS = np.polynomial.legendre.leggauss(24)


def _sign(arc: Arc) -> int:
    return 1 if arc.dir == "left" else -1


def _curvature(elements: list[Horizontal], index: int) -> tuple[float, float]:
    """Trả về độ cong đầu đoạn và đạo hàm theo chiều dài."""
    element = elements[index]
    if isinstance(element, Line):
        return 0, 0
    if isinstance(element, Arc):
        if element.radius <= 0:
            raise ValueError("Bán kính cung phải dương")
        return _sign(element) / element.radius, 0
    before = elements[index - 1] if index else None
    after = elements[index + 1] if index + 1 < len(elements) else None
    if element.A <= 0 or not (isinstance(before, Arc) or isinstance(after, Arc)):
        raise ValueError("Clothoid cần A dương và có cung tròn liền kề")
    if isinstance(before, Arc) and isinstance(after, Arc):
        # Clothoid nối thẳng hai cung cùng chiều: độ cong đi đều từ cung trước sang cung sau.
        first, last = _sign(before) / before.radius, _sign(after) / after.radius
        if before.dir != after.dir or not isclose(abs(last - first) * element.A**2, element.length, rel_tol=1e-3):
            raise ValueError("Clothoid giữa hai cung không khớp bán kính hoặc chiều rẽ")
        return first, (last - first) / element.length
    if isinstance(before, Arc):
        rate = _sign(before) / element.A**2
        return rate * element.length, -rate
    return 0, _sign(after) / element.A**2


def advance(
    elements: list[Horizontal], index: int, position: complex, angle: float, distance: float
) -> tuple[complex, float, float]:
    """Đi `distance` mét từ đầu yếu tố `index`. Trả về vị trí, hướng và độ cong tại đó."""
    k, rate = _curvature(elements, index)
    turn = distance * (k + rate * distance / 2)
    if isinstance(elements[index], Spiral):
        # Tích phân Fresnel bằng cầu phương Gauss–Legendre trên [0, distance].
        s = (_NODES + 1) * distance / 2
        position += distance / 2 * np.dot(_WEIGHTS, np.exp(1j * (angle + s * (k + rate * s / 2))))
    else:
        chord = 2 * sin(turn / 2) / k if k else distance
        position += rect(chord, angle + turn / 2)
    return position, angle + turn, k + rate * distance


def _state(model: RoadModel, sta: float) -> tuple[complex, float, float]:
    elements = model.alignment.horizontal
    if not elements or not isinstance(elements[0], Line):
        raise ValueError("Cần đoạn thẳng đầu tuyến để xác định vị trí và phương vị")
    position = complex(*elements[0].start)
    angle = radians(90 - elements[0].bearing_deg)
    for i, e in enumerate(elements):
        end = e.sta_start + e.length
        if sta < e.sta_start:
            break
        # Polyline DXF, tuyến IFC và LandXML có thể gãy hướng tại đỉnh, lấy lại phương vị từng đoạn thẳng. Tuyến khớp
        # từ nét PDF cũng vậy, để sai số khớp không cộng dồn dọc tuyến.
        if i and isinstance(e, Line) and model.source.format in {"dxf", "sketch", "pdf", "ifc", "landxml"}:
            position = complex(*e.start)
            angle = radians(90 - e.bearing_deg)
        # Tại điểm nối, dùng độ cong của yếu tố sau.
        current = sta < end or (sta == end and i == len(elements) - 1)
        position, angle, bend = advance(elements, i, position, angle, sta - e.sta_start if current else e.length)
        if current:
            return position, angle, bend
    raise ValueError("Lý trình ngoài phạm vi bình đồ")


def point_at(model: RoadModel, sta: float) -> tuple[float, float]:
    point, _, _ = _state(model, sta)
    return float(point.real), float(point.imag)


def tangent_at(model: RoadModel, sta: float) -> float:
    return (90 - degrees(_state(model, sta)[1])) % 360


def curvature_at(model: RoadModel, sta: float) -> float:
    return _state(model, sta)[2]


def _profile(model: RoadModel, sta: float) -> tuple[float, float]:
    points = model.alignment.vertical
    if len(points) < 2 or not points[0].sta <= sta <= points[-1].sta:
        raise ValueError("Thiếu trắc dọc hoặc lý trình ngoài phạm vi trắc dọc")
    for i, a in enumerate(points[:-1]):
        b = points[i + 1]
        if b.sta <= a.sta:
            raise ValueError("Lý trình PVI phải tăng dần")
        slope = (b.elev - a.elev) / (b.sta - a.sta)
        length = a.curve_length
        if i and length and abs(sta - a.sta) <= length / 2:
            prev = points[i - 1]
            incoming = (a.elev - prev.elev) / (a.sta - prev.sta)
            x = sta - a.sta + length / 2
            change = (slope - incoming) / length
            z = a.elev + incoming * (sta - a.sta) + change * x * x / 2
            return z, incoming + change * x
        if sta <= b.sta - (b.curve_length or 0) / 2:
            return a.elev + slope * (sta - a.sta), slope
    raise ValueError("Đường cong đứng thiếu PVI kế tiếp")


def elev_at(model: RoadModel, sta: float) -> float:
    return _profile(model, sta)[0]


def grade_at(model: RoadModel, sta: float) -> float:
    return _profile(model, sta)[1] * 100


def sample_stations(model: RoadModel, step: float = 5) -> list[float]:
    if not isfinite(step) or step <= 0:
        raise ValueError("Bước lấy mẫu phải dương và hữu hạn")
    stations = set()
    for e in model.alignment.horizontal:
        spacing = step if isinstance(e, Line) else step / 2
        stations.update(e.sta_start + float(d) for d in np.arange(0, e.length, spacing))
        stations.add(e.sta_start + e.length)
    return sorted(stations)
