"""Khối lượng đào đắp sơ bộ để so sánh các phương án trên cùng một mặt địa hình.

Tính diện tích từng mặt cắt rồi nhân khoảng cách (phương pháp diện tích trung bình hai đầu). Nền đường coi là
phẳng ngang ở cao độ thiết kế; không trừ kết cấu áo đường, bóc hữu cơ, cầu cống và hệ số đầm nén. Địa hình là mô
hình bề mặt khoảng 30 m nên con số chỉ dùng để so các phương án với nhau, không dùng để lập dự toán.
"""

from collections.abc import Sequence
from functools import cache
from itertools import pairwise
from math import cos, radians, sin

from pydantic import BaseModel

from app.drawing.corridor import _GROUPS, _slope
from app.drawing.geo import HeightSource, to_wgs84
from app.drawing.geometry import elev_at, point_at, sample_stations, tangent_at
from app.drawing.models import RoadModel, TypicalSection

EARTHWORK_NOTE = (
    "Khối lượng đào đắp là ước tính sơ bộ trên mô hình bề mặt khoảng 30 m (gồm cả nhà và cây), chưa trừ cầu cống. "
    "Chỉ dùng để so các phương án với nhau."
)
_STEP = 20.0
_LATERAL = 1.0
_REACH = 200.0  # xa hơn thân đường (50 m), để đoạn đắp cao không bị bỏ khỏi phép so


class Earthwork(BaseModel):
    cut_m3: float
    fill_m3: float
    # Phần tuyến tính được. Nhỏ hơn chiều dài tuyến khi thiếu địa hình, mặt cắt hoặc mái không gặp mặt đất.
    covered_m: float
    length_m: float


def _half_width(section: TypicalSection, side: str) -> float:
    total = 0.0
    for e in section.elements:
        if e.name in _GROUPS and e.side in ("center", "both", side):
            total += e.width * (e.count or 1) / (2 if e.side == "center" else 1)
    return total


def _side_area(heights, width: float, cut: float, fill: float) -> tuple[float, float] | None:
    """Diện tích đào và đắp một phía. `heights(d)` là cao độ thiết kế trừ mặt đất tại khoảng cách d."""
    areas = [0.0, 0.0]  # đào, đắp

    def add(a: float, b: float, dx: float) -> None:
        if a * b >= 0:
            areas[a + b > 0] += abs(a + b) / 2 * dx
        else:  # đổi dấu giữa hai điểm: chia thành hai tam giác
            t = a / (a - b)
            areas[a > 0] += abs(a) / 2 * t * dx
            areas[b > 0] += abs(b) / 2 * (1 - t) * dx

    count = max(1, round(width / _LATERAL))
    values = [heights(width * i / count) for i in range(count + 1)]
    if any(v is None for v in values):
        return None
    for a, b in pairwise(values):
        add(a, b, width / count)
    edge = values[-1]
    if edge == 0:
        return areas[0], areas[1]
    sign = 1 if edge > 0 else -1
    grade = fill if edge > 0 else cut
    previous, d = edge, 0.0
    while d < _REACH:
        d += _LATERAL
        h = heights(width + d)
        if h is None:
            return None
        h -= sign * grade * d
        if h * sign <= 0:  # mái gặp mặt đất giữa hai điểm
            areas[sign > 0] += abs(previous) / 2 * _LATERAL * previous / (previous - h)
            return areas[0], areas[1]
        add(previous, h, _LATERAL)
        previous = h
    return None


def earthwork(
    model: RoadModel, dem: HeightSource, step: float = _STEP, skip: Sequence[tuple[float, float]] = ()
) -> Earthwork | None:
    """None khi không có trắc dọc, mặt cắt hoặc không mặt cắt nào có địa hình.

    `skip` là các đoạn lý trình không có nền đất (cầu, cầu dẫn): khối lượng bằng 0 nhưng vẫn coi là đã tính được.
    """
    if len(model.alignment.vertical) < 2 or not model.typical_sections:
        return None
    stations = sample_stations(model, step)
    end = stations[-1]
    vertical = model.alignment.vertical
    ends = {s for pair in skip for s in pair}
    ends.update(s for section in model.typical_sections for s in (section.sta_from, section.sta_to))
    ends.update((vertical[0].sta, vertical[-1].sta))
    ends = {s for s in ends if stations[0] <= s <= end}
    stations = sorted(ends.union(stations))
    crs = model.project.crs

    def section_area(sta: float, section: TypicalSection) -> tuple[float, float] | None:
        if not vertical[0].sta <= sta <= vertical[-1].sta:
            return None
        x, y = point_at(model, sta)
        z = elev_at(model, sta)
        bearing = radians(tangent_at(model, sta))
        cut, fill = _slope(section.cut_slope), _slope(section.fill_slope)
        total = [0.0, 0.0]
        for side, sign in (("left", -1), ("right", 1)):

            def heights(d: float, sign: int = sign) -> float | None:
                ground = dem(*to_wgs84(crs, (x + sign * d * cos(bearing), y - sign * d * sin(bearing))))
                return None if ground is None else z - ground

            area = _side_area(heights, _half_width(section, side), cut, fill)
            if area is None:
                return None
            total[0] += area[0]
            total[1] += area[1]
        return total[0], total[1]

    @cache
    def area_at(sta: float, index: int) -> tuple[float, float] | None:
        return section_area(sta, model.typical_sections[index].at(sta))

    cut = fill = covered = 0.0
    for a, b in pairwise(stations):
        middle = (a + b) / 2
        if any(low < middle < high for low, high in skip):
            covered += b - a
            continue
        # Lấy mặt cắt theo giữa khoảng, nên chỗ đổi mặt cắt được tính hai lần: theo mặt cắt trước rồi mặt cắt sau.
        index = next((i for i, s in enumerate(model.typical_sections) if s.sta_from <= middle < s.sta_to), None)
        first, last = (None, None) if index is None else (area_at(a, index), area_at(b, index))
        if first and last:
            cut += (first[0] + last[0]) / 2 * (b - a)
            fill += (first[1] + last[1]) / 2 * (b - a)
            covered += b - a
    if not covered:
        return None
    return Earthwork(cut_m3=cut, fill_m3=fill, covered_m=covered, length_m=end - stations[0])
