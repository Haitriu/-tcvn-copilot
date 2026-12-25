"""Đếm nhà có trên bản đồ nằm trong hoặc sát mặt đường, trên mặt bằng.

Đường bao nhà do trình duyệt lấy từ OpenStreetMap khi người dùng bấm; máy chủ chỉ đo hình học, không gọi mạng.
Dữ liệu này thiếu nhiều nhà, nên kết quả chỉ để cảnh báo sớm: không có nhà nào không có nghĩa là đất trống.
"""

from itertools import pairwise
from typing import Annotated

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from shapely import make_valid, polygons
from shapely.geometry import LineString as Line
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree

from app.drawing.corridor import _GROUPS
from app.drawing.geo import _transformer, to_wgs84
from app.drawing.geometry import point_at, sample_stations
from app.drawing.models import LineString, RoadModel

#: Khoảng nhìn thêm ngoài mép mặt đường (m). Chỉ để liệt kê nhà ở gần, không phải hành lang an toàn theo luật.
REACH_M = 10.0
#: Sai số khi rút gọn tim tuyến để hỏi bản đồ (m).
SIMPLIFY_M = 2.0
MAX_BUILDINGS = 5000
NOTE = (
    "Đếm trên mặt bằng theo nhà đã vẽ trên OpenStreetMap, dữ liệu này còn thiếu nhiều nhà. Chưa xét mái đắp, hành lang "
    "an toàn, ranh giới thửa đất và phần đi trên cao. Cần khảo sát thực địa."
)

type LonLat = tuple[Annotated[float, Field(ge=-180, le=180)], Annotated[float, Field(ge=-90, le=90)]]


class Building(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=60)
    name: str = Field("", max_length=200)
    ring: list[LonLat] = Field(min_length=3, max_length=2000)


class BuildingHit(BaseModel):
    id: str
    name: str
    station: float  # lý trình trên chính tuyến đang xét
    distance_m: float  # tới mép mặt đường; 0 là chạm


class RouteBuildings(BaseModel):
    touched: list[BuildingHit]
    near: list[BuildingHit]  # không chạm, cách mép dưới REACH_M
    width_missing_m: float  # chiều dài không có mặt cắt, chỉ xét tim tuyến


def _step(model: RoadModel) -> float:
    return max(5, sum(e.length for e in model.alignment.horizontal) / 10_000)


def _widths(model: RoadModel, sta: float) -> tuple[float, float] | None:
    """Bề rộng từ tim ra mép trái và mép phải; None khi lý trình không có mặt cắt."""
    section = next((s for s in model.typical_sections if s.sta_from <= sta <= s.sta_to), None)
    if section is None:
        return None
    left = right = 0.0
    for e in section.elements:
        if e.name in _GROUPS:
            width = e.width * (e.count or 1)
            left += {"left": width, "both": width, "center": width / 2}.get(e.side, 0)
            right += {"right": width, "both": width, "center": width / 2}.get(e.side, 0)
    return left, right


def _road(model: RoadModel) -> tuple[Line, list[float], BaseGeometry, float]:
    """Tim tuyến, lý trình từng đỉnh, mặt đường trên mặt bằng và chiều dài thiếu mặt cắt."""
    ends = {s for t in model.typical_sections for s in (t.sta_from, t.sta_to)}
    stations = sample_stations(model, _step(model))
    stations = sorted({*stations, *(s for s in ends if stations[0] < s < stations[-1])})
    points = [np.array(point_at(model, s)) for s in stations]
    keep = [0]
    for i in range(1, len(points)):
        if np.hypot(*(points[i] - points[keep[-1]])) > 1e-6:
            keep.append(i)
    if len(keep) < 2:
        raise ValueError("Tuyến không có chiều dài.")
    stations, points = [stations[i] for i in keep], [points[i] for i in keep]
    quads, missing = [], 0.0
    previous = None
    for (s, p), (t, q) in pairwise(zip(stations, points, strict=True)):
        widths = _widths(model, (s + t) / 2)
        if widths is None:
            missing += t - s
            previous = None
            continue
        along = (q - p) / np.hypot(*(q - p))
        side = np.array((-along[1], along[0]))  # về bên trái
        left, right = side * widths[0], -side * widths[1]
        quads.append([p + left, q + left, q + right, p + right])
        if previous:  # lấp khe ở chỗ tuyến gãy góc
            quads += [[p, p + a, p + b, p] for a, b in zip(previous, (left, right), strict=True)]
        previous = left, right
    center = Line(points)
    shapes = [g for g in polygons(quads) if g.is_valid and g.area > 0] if quads else []
    return center, stations, unary_union([center, *shapes]), missing


def search_line(model: RoadModel) -> LineString:
    """Tim tuyến rút gọn (WGS84) để hỏi bản đồ có nhà nào ở quanh."""
    line = Line([point_at(model, s) for s in sample_stations(model, _step(model))]).simplify(SIMPLIFY_M)
    return LineString(type="LineString", coordinates=[to_wgs84(model.project.crs, xy) for xy in line.coords])


def search_reach(models: list[RoadModel]) -> float:
    """Bán kính hỏi quanh tim: nửa mặt đường rộng nhất, khoảng nhìn thêm và sai số rút gọn."""
    widths = [w for m in models for s in m.typical_sections if (w := _widths(m, (s.sta_from + s.sta_to) / 2))]
    return max((max(w) for w in widths), default=0.0) + REACH_M + SIMPLIFY_M


def route_buildings(model: RoadModel, buildings: list[Building]) -> RouteBuildings:
    center, stations, road, missing = _road(model)
    lengths = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(np.array(center.coords), axis=0).T))))
    move = _transformer(model.project.crs, True).transform
    shapes: list[tuple[Building, BaseGeometry]] = []
    for b in buildings:
        xs, ys = move(*zip(*b.ring, strict=True))
        if not np.isfinite([xs, ys]).all():
            continue
        shape = make_valid(Polygon(zip(xs, ys, strict=True)))
        if shape.area > 0:
            shapes.append((b, shape))
    touched, near = [], []
    index = STRtree([g for _, g in shapes])
    for i in index.query(road, predicate="dwithin", distance=REACH_M) if shapes else ():
        b, shape = shapes[i]
        distance = shape.distance(road)
        # Chỗ nhà gần tim nhất cho biết phải xem đoạn nào của tuyến.
        at = center.project(nearest_points(center, shape)[0])
        hit = BuildingHit(
            id=b.id, name=b.name, distance_m=round(distance, 2),
            station=round(float(np.interp(at, lengths, stations)), 1),
        )
        (near if distance > 0 else touched).append(hit)
    order = lambda h: (h.station, h.id)
    return RouteBuildings(touched=sorted(touched, key=order), near=sorted(near, key=order), width_missing_m=round(missing, 1))
