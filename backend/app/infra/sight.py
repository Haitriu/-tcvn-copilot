"""Tầm nhìn dừng xe trên trắc dọc và bình đồ, so với chiều dài tối thiểu trong quy chuẩn.

Trắc dọc: đường thẳng nối mắt người lái với vật trên mặt đường không được bị mặt đường ở giữa che. Quy chuẩn không cho
cao độ mắt và cao độ vật, nên thiếu hai số đó thì không kết luận.

Bình đồ: dây cung nối hai điểm cách nhau đúng tầm nhìn yêu cầu dọc tim làn. Vùng các dây cung quét qua là phạm vi phải
thông thoáng. Mô hình chỉ biết lan can cầu, nhà trong gói hiện trạng và vật cản người dùng vẽ; cây, tường, biển báo và vật
trên dải giữa thì không, vì vậy phần này không bao giờ trả "bảo đảm".

Nhà OSM có thể lệch, thiếu và hầu hết không có chiều cao, nên chỉ được báo "có thể bị che". Vật cản người dùng khai đủ cao
độ mới được báo "bị che".
"""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from itertools import pairwise
from math import ceil, cos, radians, sin
from typing import Annotated, Literal

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.drawing.corridor import _GROUPS
from app.drawing.geo import _transformer, to_wgs84
from app.drawing.geometry import elev_at, point_at, tangent_at
from app.drawing.models import Arc, Line, RoadModel, TypicalSection
from app.drawing.rules import SightLimit
from app.infra.bridge import barrier_range
from app.infra.models import Bridge
from app.infra.site_check import (
    UserObstruction,
    _feature_id,
    _Ground,
    _name,
    _polygons,
    parse_height,
)
from app.site import SiteProvider

STEP = 1.0
MAX_POINTS = 30_000
_TOUCH = 0.01  # lấn dưới 1 cm coi là sai số của phép tính
NOTES = [
    "Số đo hình học theo bản vẽ, chưa phải kết luận tuân thủ. Trị số quy chuẩn chưa có kỹ sư duyệt.",
    "Trên bình đồ, mắt và vật đặt ở giữa làn xe. Đây là quy ước của phần mềm, quy chuẩn không ghi vị trí.",
    ("Chưa xét cây, tường, biển báo, vật trên dải giữa, mái taluy, công trình phía trên đường cong lõm, tầm nhìn ban "
    "đêm, tầm nhìn vượt xe và tầm nhìn tại nút giao."),
]
_MAX_HIDING = 200  # số dòng nhà và vật cản trả về
_COVER_STEP = 20  # số bước lưới giữa hai điểm dò vùng phủ của gói hiện trạng

# "may_be_short" chỉ dùng cho bình đồ: có nhà hoặc vật cản trong phạm vi, nhưng chưa đủ dữ liệu để khẳng định.
type Status = Literal["met", "short", "may_be_short", "insufficient_data"]
type Height = Annotated[float, Field(ge=0, le=5, allow_inf_nan=False)]


class SightRequest(BaseModel):
    """Hai cao độ tính từ mặt đường. Người dùng chịu trách nhiệm về nguồn; hệ thống không có giá trị mặc định."""

    model_config = ConfigDict(extra="forbid")

    eye_m: Annotated[float, Field(gt=0, le=5, allow_inf_nan=False)] | None = None
    object_m: Height | None = None
    source: str = Field(default="", max_length=500)
    obstructions: list[UserObstruction] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def complete(self) -> SightRequest:
        if (self.eye_m is None) != (self.object_m is None):
            raise ValueError("Nhập cả cao độ mắt và cao độ vật, hoặc để trống cả hai")
        if self.eye_m is not None and len(self.source.strip()) < 3:
            raise ValueError("Ghi nguồn của cao độ mắt và cao độ vật")
        return self


class Stretch(BaseModel):
    sta_from: float
    sta_to: float
    lonlat: tuple[float, float] | None = None  # điểm giữa đoạn trên tim tuyến, để chỉ trên bản đồ


class ProfileStretch(Stretch):
    """Đoạn người lái không thấy đủ xa. Lý trình là vị trí mắt."""

    direction: Literal["forward", "backward"]
    available_m: float


class ProfileSight(BaseModel):
    status: Status
    reason: str
    available_min_m: float | None = None  # nhỏ nhất, tính tới tầm nhìn yêu cầu
    stretches: list[ProfileStretch] = []


class PlanStretch(Stretch):
    """Lan can nằm trong phạm vi cần thông thoáng."""

    side: Literal["left", "right"]
    intrusion_m: float


class ClearZone(Stretch):
    """Phạm vi cần thông thoáng ngoài mép mặt đường, trên một đoạn cong."""

    side: Literal["left", "right"]
    beyond_edge_m: float


class HidingStretch(Stretch):
    """Nhà hoặc vật cản nằm trong phạm vi cần thông thoáng."""

    kind: Literal["building", "user"]
    label: str
    side: Literal["left", "right"]
    intrusion_m: float
    certain: bool  # đủ cao độ để khẳng định cao quá mức quy chuẩn cho phép


class PlanSight(BaseModel):
    status: Status
    reason: str
    stretches: list[PlanStretch] = []
    hiding: list[HidingStretch] = []
    clear_zones: list[ClearZone] = []


class SightReport(BaseModel):
    speed_kmh: int
    required_m: float | None
    source: str | None
    verified: bool
    given: SightRequest
    profile: ProfileSight
    plan: PlanSight
    notes: list[str] = NOTES
    saved: bool = False  # đã ghi lại để đưa vào báo cáo


class SightRecord(BaseModel):
    """Lần đo gần nhất của người có quyền sửa dự án, để in vào báo cáo."""

    measured_by: str
    measured_at: datetime
    inputs_sha256: str
    report: SightReport


def inputs_sha256(road: RoadModel, limits: list[SightLimit], bridge: Bridge | None, notes: list[str]) -> str:
    """Mã của mọi thứ quyết định kết quả ngoài số người dùng nhập. Khác mã thì lần đo cũ không còn đúng."""
    parts = [road.model_dump_json(), bridge.model_dump_json() if bridge else "", *(x.model_dump_json() for x in limits), *notes]
    return sha256("\0".join(parts).encode()).hexdigest()


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    return [(int(a), int(b) - 1) for a, b in edges.reshape(-1, 2)]


def _grid(first: float, last: float, required: float) -> tuple[np.ndarray, int, float]:
    """Lưới đều mà tầm nhìn yêu cầu là bội số nguyên của bước, để so đúng tại khoảng cách đó."""
    count = ceil(required / max(STEP, (last - first) / MAX_POINTS))
    step = required / count
    return first + step * np.arange(int((last - first) / step + 1e-9) + 1), count, step


def _available(z: np.ndarray, count: int, step: float, eye: float, target: float) -> np.ndarray:
    """Khoảng cách xa nhất còn thấy vật, từ từng điểm có đủ `count` bước phía trước; tối đa `count * step`."""
    n = len(z) - count
    base = z[:n] + eye
    horizon = np.full(n, -np.inf)  # độ dốc lớn nhất của mặt đường đã qua, nhìn từ mắt
    seen = np.full(n, count * step)
    hidden = np.zeros(n, dtype=bool)
    before = np.full(n, np.inf)
    for k in range(1, count + 1):
        ground = (z[k:k + n] - base) / (k * step)
        margin = ground + target / (k * step) - horizon
        new = ~hidden & (margin < -1e-12)
        if new.any():
            # Nội suy chỗ vật vừa khuất giữa hai bước.
            share = np.where(np.isfinite(before[new]), before[new] / (before[new] - margin[new]), 1.0)
            seen[new] = (k - 1 + share) * step
            hidden |= new
        before = margin
        horizon = np.maximum(horizon, ground)
    return seen


def _profile(road: RoadModel, required: float, given: SightRequest) -> ProfileSight:
    points = road.alignment.vertical
    if len(points) < 2:
        return ProfileSight(status="insufficient_data", reason="Thiếu trắc dọc.")
    if given.eye_m is None or given.object_m is None:
        return ProfileSight(
            status="insufficient_data",
            reason="Quy chuẩn không ghi cao độ mắt người lái và cao độ vật. Hãy nhập theo tiêu chuẩn thiết kế của dự án.",
        )
    sta, count, step = _grid(points[0].sta, points[-1].sta, required)
    if len(sta) <= count:
        return ProfileSight(status="insufficient_data", reason=f"Trắc dọc ngắn hơn tầm nhìn yêu cầu {required:g} m.")
    z = np.array([elev_at(road, float(min(s, points[-1].sta))) for s in sta])
    lowest, stretches = required, []
    one_way = bool(road.typical_sections) and all(s.one_way() for s in road.typical_sections)
    views = [("forward", z, sta), ("backward", z[::-1], sta[::-1])]
    for direction, heights, at in views[:1] if one_way else views:
        seen = _available(heights, count, step, given.eye_m, given.object_m)
        lowest = min(lowest, float(seen.min()))
        for a, b in _runs(seen < required - _TOUCH):
            low, high = sorted((float(at[a]), float(at[b])))
            stretches.append(ProfileStretch(direction=direction, sta_from=low, sta_to=high, available_m=float(seen[a:b + 1].min())))
    if stretches:
        return ProfileSight(status="short", reason="Có đoạn người lái không thấy đủ xa vì đỉnh dốc che.", available_min_m=lowest,
                            stretches=stretches)
    return ProfileSight(status="met", reason=f"Mặt đường không che tầm nhìn yêu cầu {'theo chiều xe đi' if one_way else 'ở cả hai chiều'}.", available_min_m=lowest)


def _lanes(section: TypicalSection, side: str) -> tuple[float | None, float | None, float]:
    """Khoảng cách từ tim tới giữa làn trong cùng, giữa làn ngoài cùng và mép ngoài của một phía."""
    at, middles = 0.0, []
    for element in sorted(section.elements, key=lambda e: e.side != "center"):
        if element.side not in ("center", "both", side) or element.name not in _GROUPS:
            continue
        for width in element.steps():
            if element.name == "lan_xe":
                # Làn nằm giữa tim chỉ có một nửa ở phía này, tim làn trùng tim đường.
                middles.append(at + (width / 2 if width == element.width else 0))
            at += width
    return (middles[0], middles[-1], at) if middles else (None, None, at)


def _reach(axis: np.ndarray, forward: np.ndarray, right: np.ndarray, offset: np.ndarray, required: float) -> tuple[np.ndarray, np.ndarray]:
    """Mỗi lý trình, các dây cung dài `required` dọc đường `offset` đi xa nhất về bên trái và bên phải bao nhiêu."""
    path = axis + right * offset[:, None]
    along = np.concatenate(([0], np.cumsum(np.hypot(*np.diff(path, axis=0).T))))
    low, high = offset.copy(), offset.copy()
    n = int(np.searchsorted(along, along[-1] - required + 1e-9, side="right"))
    if n <= 0:
        return low, high
    end = along[:n] + required
    target = np.column_stack([np.interp(end, along, path[:, i]) for i in (0, 1)])
    chord = target - path[:n]
    widest = int((np.searchsorted(along, end, side="right") - np.arange(n)).max())
    for k in range(1, widest + 1):
        i = np.arange(min(n, len(axis) - k))
        j = i + k
        i, j = (x[along[j] <= end[i]] for x in (i, j))
        ahead = (chord[i] * forward[j]).sum(1)
        i, j, ahead = (x[ahead > 1e-6] for x in (i, j, ahead))
        t = ((axis[j] - path[i]) * forward[j]).sum(1) / ahead
        inside = (t >= 0) & (t <= 1)
        i, j, t = i[inside], j[inside], t[inside]
        lateral = ((path[i] + chord[i] * t[:, None] - axis[j]) * right[j]).sum(1)
        np.minimum.at(low, j, lateral)
        np.maximum.at(high, j, lateral)
    return low, high


def _bends(road: RoadModel) -> bool:
    lines = [e for e in road.alignment.horizontal if isinstance(e, Line) and e.length > 0]
    curved = any(isinstance(e, Arc) for e in road.alignment.horizontal)
    return not curved and any(abs((b.bearing_deg - a.bearing_deg + 180) % 360 - 180) > 0.01 for a, b in pairwise(lines))


class _Thing(BaseModel):
    """Nhà hoặc vật cản đã đổi sang tọa độ của tuyến."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    kind: Literal["building", "user"]
    label: str
    shape: shapely.Geometry
    lonlat: tuple[float, float]  # một điểm bên trong, để lấy cao độ nền
    height: float | None = None  # nhà: chiều cao tính từ nền
    z_min: float | None = None
    z_max: float | None = None


class _Around:
    """Nhà trong gói hiện trạng và vật cản người dùng vẽ."""

    def __init__(self, road: RoadModel, drawn: list[UserObstruction], site: SiteProvider | None, datum: str | None):
        self.crs = road.project.crs
        self.site = site
        self.ground = _Ground(site, datum, None)
        self.drawn = drawn
        self.buildings = site.read_osm("buildings") if site else None

    def things(self, area: tuple[float, float, float, float]) -> list[_Thing]:
        """Mọi vật có khung bao chạm khung `area` (tọa độ của tuyến)."""
        move = _transformer(self.crs, True).transform
        x0, y0, x1, y1 = area
        lon, lat = _transformer(self.crs, False).transform([x0, x1, x0, x1], [y0, y0, y1, y1])
        margin = 1e-4  # khoảng 10 m, bù phần cong của khung bao khi đổi hệ tọa độ
        window = shapely.box(min(lon) - margin, min(lat) - margin, max(lon) + margin, max(lat) + margin)
        found: list[_Thing] = []

        def add(polygon: shapely.Polygon, **known: object) -> None:
            local = shapely.make_valid(shapely.transform(polygon, move, interleaved=False))
            at = polygon.representative_point()
            found.extend(_Thing(shape=piece, lonlat=(at.x, at.y), **known) for piece in _polygons(local))

        for item in self.drawn:
            polygon = shapely.Polygon(item.footprint)
            if not polygon.is_valid or polygon.area <= 0:
                raise ValueError(f"{item.id}: đa giác mặt bằng không hợp lệ")
            add(polygon, kind="user", label=item.id, z_min=item.z_min, z_max=item.z_max)
        for index, feature in enumerate(self.buildings or ()):
            properties = feature.get("properties") or {}
            for polygon in _polygons(shapely.geometry.shape(feature["geometry"])):
                if polygon.intersects(window):
                    add(polygon, kind="building", label=_name(properties, _feature_id(feature, "building", index)),
                        height=parse_height(properties.get("height")))
        return found

    def covers(self, points: np.ndarray) -> bool:
        lon, lat = _transformer(self.crs, False).transform(points[:, 0], points[:, 1])
        return all(self.site.manifest.contains(*p) for p in zip(lon.tolist(), lat.tolist(), strict=True))


def _window(values: np.ndarray, reach: int, pick: np.ufunc) -> np.ndarray:
    """Giá trị nhỏ nhất hoặc lớn nhất trong `reach` bước về mỗi phía."""
    edge = np.inf if pick is np.minimum else -np.inf
    padded = np.pad(values, reach, constant_values=edge)
    return pick.reduce(np.lib.stride_tricks.sliding_window_view(padded, 2 * reach + 1), axis=1)


def _hiding(
    road: RoadModel, sta: np.ndarray, count: int, axis: np.ndarray, right: np.ndarray, reach: dict[str, np.ndarray],
    around: _Around, allowed: float | None, sight_height: float,
) -> list[HidingStretch]:
    """Nhà và vật cản chạm vùng dây cung quét qua, trừ thứ chắc chắn nằm dưới mặt đường hoặc trên đường nhìn."""
    ends = {side: axis + sign * right * np.maximum(reach[side] - _TOUCH, 0)[:, None] for side, sign in (("left", -1), ("right", 1))}
    outline = np.vstack([axis, *ends.values()])
    things = around.things((*outline.min(0), *outline.max(0)))
    if not things:
        return []
    low = high = None
    if len(road.alignment.vertical) >= 2:
        points = road.alignment.vertical
        z = np.array([elev_at(road, float(np.clip(s, points[0].sta, points[-1].sta))) for s in sta])
        # Mắt và vật cách chỗ đang xét không quá tầm nhìn yêu cầu, nên đường nhìn nằm giữa hai cao độ này.
        low, high = _window(z, count, np.minimum), _window(z, count, np.maximum)
    shapes = [t.shape for t in things]
    found = []
    for side, tips in ends.items():
        # Bao lồi của bốn điểm giữa hai lý trình liền nhau, để không lọt vật mỏng nằm giữa hai mặt cắt.
        cells = shapely.convex_hull(shapely.multipoints(np.stack([axis[:-1], tips[:-1], axis[1:], tips[1:]], axis=1)))
        cell, which = shapely.STRtree(shapes).query(cells, predicate="intersects")
        for index in np.unique(which):
            thing, at = things[index], cell[which == index]
            base, top = thing.z_min, thing.z_max
            if thing.height is not None and (ground := around.ground.at(*thing.lonlat)) is not None:
                base, top = ground, ground + thing.height
            certain = np.zeros(len(at), dtype=bool)
            if low is not None and base is not None and top is not None:
                under, over = np.minimum(low[at], low[at + 1]), np.maximum(high[at], high[at + 1])
                keep = (top > under + (allowed or 0)) & (base < over + sight_height)
                if thing.kind == "user" and allowed is not None:
                    certain = (top > over + allowed) & (base <= under)
                at, certain = at[keep], certain[keep]
            if not len(at):
                continue
            hit = np.zeros(len(cells), dtype=bool)
            hit[at] = True
            sure = np.zeros(len(cells), dtype=bool)
            sure[at] = certain
            for a, b in _runs(hit):
                # Khoảng cách từ tim tới vật, đo dọc theo từng mặt cắt; vật nằm lọt giữa hai mặt cắt thì đo thẳng.
                rows = np.arange(a, b + 2)
                cut = shapely.intersection(shapely.linestrings(np.stack([axis[rows], tips[rows]], axis=1)), thing.shape)
                away = shapely.distance(shapely.points(axis[rows]), np.where(shapely.is_empty(cut), thing.shape, cut))
                found.append(HidingStretch(
                    kind=thing.kind, label=thing.label, side=side, sta_from=float(sta[a]), sta_to=float(sta[b + 1]),
                    intrusion_m=float(max((reach[side][rows] - away).max(), 0)), certain=bool(sure[a:b + 1].any()),
                ))
    return sorted(found, key=lambda x: (not x.certain, x.sta_from, x.label))


def _plan(
    road: RoadModel, required: float, obstacle_max: float | None, bridge: Bridge | None, around: _Around, sight_height: float,
) -> PlanSight:
    def lacking(reason: str, **found: list) -> PlanSight:
        return PlanSight(status="insufficient_data", reason=reason, **found)

    if _bends(road):
        return lacking("Tuyến gãy góc mà chưa có đường cong, nên chưa đo được trên bình đồ.")
    elements = road.alignment.horizontal
    first, last = road.alignment.start_station, elements[-1].sta_start + elements[-1].length
    sta, count, _ = _grid(first, last, required)
    if len(sta) <= count:
        return lacking(f"Tuyến ngắn hơn tầm nhìn yêu cầu {required:g} m.")
    sections: list[TypicalSection | None] = [
        next((x for x in road.typical_sections if x.sta_from - 1e-6 <= s <= x.sta_to + 1e-6), None) for s in sta
    ]
    if None in sections:
        return lacking(f"Thiếu mặt cắt ngang điển hình tại lý trình {float(sta[sections.index(None)]):g}.")
    sections = [section.at(float(s)) for section, s in zip(sections, sta, strict=True)]
    sides = {side: [_lanes(s, side) for s in sections] for side in ("left", "right")}
    if any(row[0] is None for rows in sides.values() for row in rows):
        return lacking("Mặt cắt ngang có phía không khai làn xe.")

    axis = np.array([point_at(road, float(min(s, last))) for s in sta])
    angle = [radians(tangent_at(road, float(min(s, last)))) for s in sta]
    forward = np.array([(sin(a), cos(a)) for a in angle])
    right = np.array([(cos(a), -sin(a)) for a in angle])
    edges, reach = {}, {}
    for side, sign in (("left", -1), ("right", 1)):
        rows = np.array(sides[side], dtype=float)
        # Dây cung đối xứng theo chiều đi, nên một phép tính dùng cho cả hai chiều.
        spans = [_reach(axis, forward, right, sign * rows[:, i], required) for i in (0, 1)]
        edges[side] = rows[:, 2]
        reach[side] = np.maximum(*(high for _, high in spans)) if sign > 0 else -np.minimum(*(low for low, _ in spans))

    zones = [
        ClearZone(side=side, sta_from=float(sta[a]), sta_to=float(sta[b]), beyond_edge_m=float((reach[side] - edges[side])[a:b + 1].max()))
        for side in ("left", "right") for a, b in _runs(reach[side] - edges[side] > _TOUCH)
    ]
    zones.sort(key=lambda z: z.sta_from)

    hiding = _hiding(road, sta, count, axis, right, reach, around, obstacle_max, sight_height)
    found = {"clear_zones": zones, "hiding": hiding[:_MAX_HIDING]}
    status, reasons, stretches = _barrier(sta, reach, edges, obstacle_max, bridge)
    if sure := sum(x.certain for x in hiding):
        status = "short"
        reasons.append(f"Có {sure} chỗ vật cản bạn vẽ cao quá {obstacle_max:g} m trong phạm vi cần thông thoáng.")
    if maybe := len({(x.kind, x.label) for x in hiding if not x.certain}):
        status = "short" if status == "short" else "may_be_short"
        reasons.append(f"Có {maybe} nhà hoặc vật cản nằm trong phạm vi cần thông thoáng, nhưng chưa đủ dữ liệu để khẳng định là che.")
    if len(hiding) > _MAX_HIDING:
        reasons.append(f"Chỉ liệt kê {_MAX_HIDING} trong {len(hiding)} chỗ.")
    manifest = around.site.manifest if around.site else None
    if around.buildings is None:
        reasons.append("Chưa có dữ liệu nhà ở khu vực này nên chưa xét nhà.")
    elif not around.covers(np.vstack([axis[::_COVER_STEP], axis[-1:]])):
        reasons.append(f"Có đoạn tuyến nằm ngoài vùng phủ của gói hiện trạng {manifest.package_id}, nên chưa xét nhà ở đó.")
    elif not any(x.kind == "building" for x in hiding):
        reasons.append(f"Không thấy nhà nào của gói hiện trạng {manifest.package_id} trong phạm vi cần thông thoáng.")
    if status == "insufficient_data":
        reasons.append("Cây, tường, biển báo và vật trên dải giữa chưa có trong mô hình, nên chưa đủ để kết luận.")
    return PlanSight(status=status, reason=" ".join(reasons), stretches=stretches, **found)


def _barrier(
    sta: np.ndarray, reach: dict[str, np.ndarray], edges: dict[str, np.ndarray], obstacle_max: float | None, bridge: Bridge | None,
) -> tuple[Status, list[str], list[PlanStretch]]:
    """Lan can cầu so với phạm vi cần thông thoáng."""
    barrier = bridge.barrier if bridge else None
    if barrier is None:
        return "insufficient_data", [], []
    start, end = barrier_range(bridge)
    on = (sta >= start) & (sta <= end)
    stretches = [
        PlanStretch(side=side, sta_from=float(sta[a]), sta_to=float(sta[b]), intrusion_m=float((reach[side] - edges[side])[a:b + 1].max())
                    + barrier.width)
        for side in ("left", "right")
        for a, b in _runs(on & (reach[side] - edges[side] + barrier.width > _TOUCH))
    ]
    height = barrier.height + (barrier.rail.height if barrier.rail else 0)
    if not stretches:
        return "insufficient_data", ["Lan can cầu nằm ngoài phạm vi cần thông thoáng."], []
    if obstacle_max is None:
        return "insufficient_data", [
            f"Lan can cao {height:g} m nằm trong phạm vi cần thông thoáng, nhưng quy chuẩn này không ghi chiều cao cho phép."], stretches
    if height <= obstacle_max:
        return "insufficient_data", [f"Lan can trong phạm vi cần thông thoáng cao {height:g} m, không quá {obstacle_max:g} m."], []
    return "short", [(f"Lan can cao {height:g} m nằm trong phạm vi cần thông thoáng. "
                     f"Quy chuẩn không cho công trình ở đó cao quá {obstacle_max:g} m.")], stretches


def check_sight(
    road: RoadModel, limits: list[SightLimit], given: SightRequest, bridge: Bridge | None = None,
    site: SiteProvider | None = None, vertical_datum: str | None = None,
) -> SightReport:
    speed = road.project.design_speed_kmh
    limit = next((x for x in limits if x.road_class == road.project.road_class), None)
    required = limit.stopping_m.get(str(speed)) if limit else None
    if required is None:
        reason = "Chưa có trị số tầm nhìn cho loại đường này." if limit is None else f"Quy chuẩn không cho trị số ở {speed} km/h."
        profile, plan = (kind(status="insufficient_data", reason=reason) for kind in (ProfileSight, PlanSight))
    else:
        # Chưa nhập cao độ thì lấy mức cao nhất cho phép nhập, để không loại nhầm vật nào nằm trên đường nhìn.
        sight_height = 5.0 if given.eye_m is None or given.object_m is None else max(given.eye_m, given.object_m)
        around = _Around(road, given.obstructions, site, vertical_datum)
        profile, plan = _profile(road, required, given), _plan(road, required, limit.obstacle_max_m, bridge, around, sight_height)
    for part in (*profile.stretches, *plan.stretches, *plan.hiding, *plan.clear_zones):
        part.lonlat = to_wgs84(road.project.crs, point_at(road, (part.sta_from + part.sta_to) / 2))
    notes = list(NOTES)
    if any(x.kind == "building" for x in plan.hiding):
        notes.append("Vị trí nhà lấy từ OpenStreetMap, có thể lệch, thiếu hoặc đã đổi, và thường không có chiều cao. Cần đo thực địa.")
    return SightReport(speed_kmh=speed, required_m=required, source=limit.source if limit else None,
                       verified=bool(limit and limit.verified_by), given=given, profile=profile, plan=plan, notes=notes)
