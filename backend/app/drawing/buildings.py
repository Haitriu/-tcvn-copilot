"""Đếm nhà có trên bản đồ nằm trong hoặc sát mặt đường, trên mặt bằng.

Đường bao nhà do trình duyệt lấy từ OpenStreetMap khi người dùng bấm; máy chủ chỉ đo hình học, không gọi mạng.
Dữ liệu này thiếu nhiều nhà, nên kết quả chỉ để cảnh báo sớm: không có nhà nào không có nghĩa là đất trống.
"""

from collections.abc import Callable
from itertools import pairwise
from typing import Annotated

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from shapely import covers, make_valid, polygons, prepare
from shapely.geometry import LineString as Line
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree

from app.drawing.earthwork import _half_width
from app.drawing.geo import _transformer, to_wgs84
from app.drawing.geometry import point_at
from app.drawing.models import LineString, RoadModel

#: Khoảng nhìn thêm ngoài mép mặt đường (m). Chỉ để liệt kê nhà ở gần, không phải hành lang an toàn theo luật.
REACH_M = 10.0
#: Sai số khi rút gọn tim tuyến để hỏi bản đồ (m).
SIMPLIFY_M = 2.0
#: Khoảng hỏi thêm khi tìm phương án, vì đổi bán kính cũng làm tim tuyến lệch đi (m).
SEARCH_MARGIN_M = 50.0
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


class SearchArea(BaseModel):
    """Vùng cần hỏi bản đồ trước khi tìm phương án ít chạm nhà."""

    line: LineString
    reach_m: float


class KnownBuildings(BaseModel):
    """Mọi nhà trên bản đồ cách tim tuyến hiện tại không quá `reach_m`."""

    model_config = ConfigDict(extra="forbid")

    reach_m: float = Field(gt=0, le=1000)
    buildings: list[Building] = Field(max_length=MAX_BUILDINGS)


def _stations(model: RoadModel) -> list[float]:
    """Hai đầu mỗi đoạn thẳng, chỗ đổi mặt cắt, và cách đều trên đường cong."""
    curved = [e for e in model.alignment.horizontal if e.type != "line"]
    step = max(5, sum(e.length for e in curved) / 10_000)
    found = {s for t in model.typical_sections for s in (t.sta_from, t.sta_to)}
    for e in model.alignment.horizontal:
        found |= {e.sta_start, e.sta_start + e.length}
    for e in curved:
        found.update(e.sta_start + float(d) for d in np.arange(0, e.length, step))
    first, last = model.alignment.horizontal[0], model.alignment.horizontal[-1]
    return sorted(s for s in found if first.sta_start <= s <= last.sta_start + last.length)


def _widths(model: RoadModel, sta: float, at: float | None = None) -> tuple[float, float] | None:
    """Bề rộng từ tim ra mép trái và mép phải; None khi lý trình không có mặt cắt.

    `at`: lấy bề rộng tại đó nhưng theo mặt cắt phủ `sta`, dùng cho hai đầu một đoạn.
    """
    section = next((s for s in model.typical_sections if s.sta_from <= sta <= s.sta_to), None)
    if section is None:
        return None
    section = section.at(sta if at is None else at)
    return _half_width(section, "left"), _half_width(section, "right")


def pavement_m2(model: RoadModel) -> float | None:
    """Diện tích mặt đường theo mặt cắt, tính cả phần trên cầu; None khi có đoạn thiếu mặt cắt."""
    total = 0.0
    for s, t in pairwise(_stations(model)):
        if t - s < 1e-3:
            continue  # sai số làm tròn ở mép mặt cắt, không phải đoạn thiếu mặt cắt
        widths = _widths(model, (s + t) / 2)
        if widths is None:
            return None
        total += sum(widths) * (t - s)
    return round(total, 1)


def _road(model: RoadModel) -> tuple[Line, list[float], list[BaseGeometry], float]:
    """Tim tuyến, lý trình từng đỉnh, các mảnh mặt đường (gồm cả tim) và chiều dài thiếu mặt cắt."""
    stations = _stations(model)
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
        first, last = (_widths(model, (s + t) / 2, at) for at in (s, t))
        if first is None or last is None:
            missing += t - s
            previous = None
            continue
        along = (q - p) / np.hypot(*(q - p))
        side = np.array((-along[1], along[0]))  # về bên trái
        left, right = side * first[0], -side * first[1]
        end_left, end_right = side * last[0], -side * last[1]
        quads.append([p + left, q + end_left, q + end_right, p + right])
        if previous:  # lấp khe ở chỗ tuyến gãy góc
            quads += [[p, p + a, p + b, p] for a, b in zip(previous, (left, right), strict=True)]
        previous = end_left, end_right
    center = Line(points)
    shapes = [g for g in polygons(quads) if g.is_valid and g.area > 0] if quads else []
    return center, stations, [center, *shapes], missing


def search_line(model: RoadModel) -> LineString:
    """Tim tuyến rút gọn (WGS84) để hỏi bản đồ có nhà nào ở quanh."""
    line = Line([point_at(model, s) for s in _stations(model)]).simplify(SIMPLIFY_M)
    return LineString(type="LineString", coordinates=[to_wgs84(model.project.crs, xy) for xy in line.coords])


def search_reach(models: list[RoadModel]) -> float:
    """Bán kính hỏi quanh tim: nửa mặt đường rộng nhất, khoảng nhìn thêm và sai số rút gọn."""
    widths = [w for m in models for s in m.typical_sections if (w := _widths(m, (s.sta_from + s.sta_to) / 2))]
    return max((max(w) for w in widths), default=0.0) + REACH_M + SIMPLIFY_M


def search_area(model: RoadModel, shift: float) -> SearchArea:
    return SearchArea(line=search_line(model), reach_m=search_reach([model]) + shift + SEARCH_MARGIN_M)


def _outlines(crs: str | int, buildings: list[Building]) -> list[tuple[Building, BaseGeometry]]:
    move = _transformer(crs, True).transform
    shapes = []
    for b in buildings:
        xs, ys = move(*zip(*b.ring, strict=True))
        if not np.isfinite([xs, ys]).all():
            continue
        shape = make_valid(Polygon(zip(xs, ys, strict=True)))
        if shape.area > 0:
            shapes.append((b, shape))
    return shapes


def house_counter(model: RoadModel, known: KnownBuildings) -> Callable[[RoadModel], int | None]:
    """Hàm đếm nhà chạm mặt đường của một phương án, dùng lặp lại khi tìm.

    Trả None khi mặt đường ra ngoài vùng đã hỏi bản đồ: ở đó không biết có nhà hay không, không được coi là trống.
    """
    tree = STRtree([g for _, g in _outlines(model.project.crs, known.buildings)])
    area = Line([point_at(model, s) for s in _stations(model)]).buffer(known.reach_m)
    prepare(area)

    def count(variant: RoadModel) -> int | None:
        _, _, pieces, _ = _road(variant)
        if not covers(area, pieces).all():
            return None
        return len(np.unique(tree.query(pieces, predicate="intersects")[1]))

    return count


def route_buildings(model: RoadModel, buildings: list[Building]) -> RouteBuildings:
    center, stations, pieces, missing = _road(model)
    road = unary_union(pieces)
    lengths = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(np.array(center.coords), axis=0).T))))
    shapes = _outlines(model.project.crs, buildings)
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
