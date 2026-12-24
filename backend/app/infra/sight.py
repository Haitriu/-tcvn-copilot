"""Tầm nhìn dừng xe trên trắc dọc và bình đồ, so với chiều dài tối thiểu trong quy chuẩn.

Trắc dọc: đường thẳng nối mắt người lái với vật trên mặt đường không được bị mặt đường ở giữa che. Quy chuẩn không cho
cao độ mắt và cao độ vật, nên thiếu hai số đó thì không kết luận.

Bình đồ: dây cung nối hai điểm cách nhau đúng tầm nhìn yêu cầu dọc tim làn. Vùng các dây cung quét qua là phạm vi phải
thông thoáng. Mô hình chỉ biết lan can cầu; nhà, cây, tường, biển báo và vật trên dải giữa thì không, vì vậy phần này
không bao giờ trả "bảo đảm".
"""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from itertools import pairwise
from math import ceil, cos, radians, sin
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.drawing.corridor import _GROUPS
from app.drawing.geo import to_wgs84
from app.drawing.geometry import elev_at, point_at, tangent_at
from app.drawing.models import Arc, Line, RoadModel, TypicalSection
from app.drawing.rules import SightLimit
from app.infra.bridge import barrier_range
from app.infra.models import Bridge

STEP = 1.0
MAX_POINTS = 30_000
_TOUCH = 0.01  # lấn dưới 1 cm coi là sai số của phép tính
NOTES = [
    "Số đo hình học theo bản vẽ, chưa phải kết luận tuân thủ. Trị số quy chuẩn chưa có kỹ sư duyệt.",
    "Trên bình đồ, mắt và vật đặt ở giữa làn xe. Đây là quy ước của phần mềm, quy chuẩn không ghi vị trí.",
    ("Chưa xét nhà, cây, tường, biển báo, vật trên dải giữa, mái taluy, công trình phía trên đường cong lõm, tầm nhìn ban "
    "đêm, tầm nhìn vượt xe và tầm nhìn tại nút giao."),
]

type Status = Literal["met", "short", "insufficient_data"]
type Height = Annotated[float, Field(ge=0, le=5, allow_inf_nan=False)]


class SightRequest(BaseModel):
    """Hai cao độ tính từ mặt đường. Người dùng chịu trách nhiệm về nguồn; hệ thống không có giá trị mặc định."""

    model_config = ConfigDict(extra="forbid")

    eye_m: Annotated[float, Field(gt=0, le=5, allow_inf_nan=False)] | None = None
    object_m: Height | None = None
    source: str = Field(default="", max_length=500)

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


class PlanSight(BaseModel):
    status: Status
    reason: str
    stretches: list[PlanStretch] = []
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
    for direction, heights, at in (("forward", z, sta), ("backward", z[::-1], sta[::-1])):
        seen = _available(heights, count, step, given.eye_m, given.object_m)
        lowest = min(lowest, float(seen.min()))
        for a, b in _runs(seen < required - _TOUCH):
            low, high = sorted((float(at[a]), float(at[b])))
            stretches.append(ProfileStretch(direction=direction, sta_from=low, sta_to=high, available_m=float(seen[a:b + 1].min())))
    if stretches:
        return ProfileSight(status="short", reason="Có đoạn người lái không thấy đủ xa vì đỉnh dốc che.", available_min_m=lowest,
                            stretches=stretches)
    return ProfileSight(status="met", reason="Mặt đường không che tầm nhìn yêu cầu ở cả hai chiều.", available_min_m=lowest)


def _lanes(section: TypicalSection, side: str) -> tuple[float | None, float | None, float]:
    """Khoảng cách từ tim tới giữa làn trong cùng, giữa làn ngoài cùng và mép ngoài của một phía."""
    at, middles = 0.0, []
    for element in sorted(section.elements, key=lambda e: e.side != "center"):
        if element.side not in ("center", "both", side) or element.name not in _GROUPS:
            continue
        for _ in range(element.count or 1):
            width = element.width / 2 if element.side == "center" else element.width
            if element.name == "lan_xe":
                middles.append(at + (0 if element.side == "center" else width / 2))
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


def _plan(road: RoadModel, required: float, obstacle_max: float | None, bridge: Bridge | None) -> PlanSight:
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

    unseen = "Nhà, cây, tường, biển báo và vật trên dải giữa chưa có trong mô hình, nên chưa đủ để kết luận."
    barrier = bridge.barrier if bridge else None
    if barrier is None:
        return lacking(unseen, clear_zones=zones)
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
        return lacking(f"Lan can cầu nằm ngoài phạm vi cần thông thoáng. {unseen}", clear_zones=zones)
    if obstacle_max is None:
        return lacking(f"Lan can cao {height:g} m nằm trong phạm vi cần thông thoáng, nhưng quy chuẩn này không ghi chiều cao cho phép.",
                       stretches=stretches, clear_zones=zones)
    if height <= obstacle_max:
        return lacking(f"Lan can trong phạm vi cần thông thoáng cao {height:g} m, không quá {obstacle_max:g} m. {unseen}",
                       clear_zones=zones)
    return PlanSight(
        status="short", stretches=stretches, clear_zones=zones,
        reason=f"Lan can cao {height:g} m nằm trong phạm vi cần thông thoáng. Quy chuẩn không cho công trình ở đó cao quá {obstacle_max:g} m.",
    )


def check_sight(road: RoadModel, limits: list[SightLimit], given: SightRequest, bridge: Bridge | None = None) -> SightReport:
    speed = road.project.design_speed_kmh
    limit = next((x for x in limits if x.road_class == road.project.road_class), None)
    required = limit.stopping_m.get(str(speed)) if limit else None
    if required is None:
        reason = "Chưa có trị số tầm nhìn cho loại đường này." if limit is None else f"Quy chuẩn không cho trị số ở {speed} km/h."
        profile, plan = (kind(status="insufficient_data", reason=reason) for kind in (ProfileSight, PlanSight))
    else:
        profile, plan = _profile(road, required, given), _plan(road, required, limit.obstacle_max_m, bridge)
    for part in (*profile.stretches, *plan.stretches, *plan.clear_zones):
        part.lonlat = to_wgs84(road.project.crs, point_at(road, (part.sta_from + part.sta_to) / 2))
    return SightReport(speed_kmh=speed, required_m=required, source=limit.source if limit else None,
                       verified=bool(limit and limit.verified_by), given=given, profile=profile, plan=plan)
