"""Mặt cắt ngang tại một lý trình, tính trực tiếp từ mô hình chứ không cắt lưới tam giác hay ảnh hiển thị.

Mặt phẳng cắt thẳng đứng, vuông góc tim tuyến. Tọa độ là khoảng cách ngang tính từ tim (m, dương bên phải
theo hướng tuyến) và cao độ thiết kế (m).

Chỉ thể hiện những gì mô hình khai báo: bản mặt cầu là khối đặc theo chiều dày bản, trụ và mố là khối hộp.
Không suy ra khoang rỗng của dầm hộp, cốt thép, bệ, cọc hay kết cấu áo đường.
"""

import io
from math import cos, radians, sin

import ezdxf
from pydantic import BaseModel

from app.drawing.corridor import _GROUPS, _crossfall
from app.drawing.geo import to_wgs84
from app.drawing.geometry import elev_at, point_at, tangent_at
from app.drawing.models import RoadModel
from app.infra.bridge import (
    BridgeBuildError,
    Ground,
    Point,
    _half,
    _section_at,
    approach_ring,
    column_box,
    deck_ring,
    depth_at,
)
from app.infra.models import Bridge

type Pair = tuple[float, float]
_EDGE = 1e-6
_LAYERS = {"deck": "BAN-MAT-CAU", "pier": "TRU", "abutment": "MO", "approach": "DAP-CAU-DAN"}
NOTES = [
    "Bản mặt cầu vẽ đặc theo chiều dày khai báo, chưa có khoang rỗng, cốt thép, lan can, bệ và cọc.",
]


class Strip(BaseModel):
    """Một dải mặt đường từ mép trong ra mép ngoài."""

    name: str
    side: str
    start: Pair
    end: Pair
    slope_pct: float


class Body(BaseModel):
    kind: str
    label: str
    outline: list[Pair]
    area_m2: float


class CrossSection(BaseModel):
    sta: float
    lonlat: Pair
    axis_elev: float
    surface: list[Strip]
    bodies: list[Body]
    ground_m: float | None = None
    warnings: list[str] = []


def _area(ring: list[Pair]) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1], strict=True))) / 2


def _surface(road: RoadModel, sta: float) -> list[Strip]:
    strips = []
    elements = sorted(_section_at(road, sta).elements, key=lambda e: e.side != "center")
    for side, sign in (("left", -1), ("right", 1)):
        pct = _crossfall(road, sta, side)
        at = (0.0, elev_at(road, sta))
        for element in elements:
            if element.side not in ("center", "both", side) or element.name not in _GROUPS:
                continue
            slope = pct if pct is not None else element.slope_pct or 0
            for _ in range(element.count or 1):
                width = element.width / 2 if element.side == "center" else element.width
                end = (at[0] + sign * width, at[1] + width * slope / 100)
                strips.append(Strip(name=element.name, side=side, start=at, end=end, slope_pct=slope))
                at = end
    return strips


def _cut(corners: list[Pair], origin: Pair, forward: Pair, right: Pair) -> tuple[float, float] | None:
    """Khoảng ngang mà mặt phẳng cắt đi qua một đa giác lồi trên mặt bằng."""
    local = [((x - origin[0]) * forward[0] + (y - origin[1]) * forward[1],
              (x - origin[0]) * right[0] + (y - origin[1]) * right[1]) for x, y in corners]
    hits = [w for d, w in local if abs(d) <= _EDGE]
    for (d1, w1), (d2, w2) in zip(local, local[1:] + local[:1], strict=True):
        if min(d1, d2) < -_EDGE and max(d1, d2) > _EDGE:
            hits.append(w1 + (w2 - w1) * d1 / (d1 - d2))
    return (min(hits), max(hits)) if hits and max(hits) - min(hits) > _EDGE else None


def cross_section(road: RoadModel, sta: float, bridge: Bridge | None = None, ground: float | None = None) -> CrossSection:
    """`ground`: cao độ đất nền phẳng (m). Không có thì không vẽ trụ, mố, cầu dẫn và ghi cảnh báo."""
    lines = road.alignment.horizontal
    first, last = road.alignment.start_station, lines[-1].sta_start + lines[-1].length
    if not first - _EDGE <= sta <= last + _EDGE:
        raise BridgeBuildError(f"Lý trình {sta:g} nằm ngoài tuyến ({first:g} đến {last:g}).")
    origin = point_at(road, sta)
    b = radians(tangent_at(road, sta))
    forward, right = (sin(b), cos(b)), (cos(b), -sin(b))
    bodies: list[Body] = []
    warnings: list[str] = []

    def add(kind: str, label: str, outline: list[Pair]) -> None:
        bodies.append(Body(kind=kind, label=label, outline=outline, area_m2=_area(outline)))

    def flat(ring: list[Point]) -> list[Pair]:
        return [((x - origin[0]) * right[0] + (y - origin[1]) * right[1], z) for x, y, z in ring]

    if bridge is not None:
        _bridge(road, sta, bridge, ground, add, flat, lambda c: _cut(c, origin, forward, right), warnings)
    return CrossSection(
        sta=sta, lonlat=to_wgs84(road.project.crs, origin), axis_elev=elev_at(road, sta), surface=_surface(road, sta),
        bodies=bodies, ground_m=ground, warnings=warnings + (NOTES if any(b.kind == "deck" for b in bodies) else []),
    )


def _bridge(road, sta, bridge: Bridge, ground: Ground, add, flat, cut, warnings: list[str]) -> None:
    start, touching = bridge.sta_from, []
    for i, span in enumerate(bridge.spans, start=1):
        end = start + span.length
        if start - _EDGE <= sta <= end + _EDGE:
            touching.append((i, span))
            if span.deck_depth is None:
                warnings.append(f"Nhịp {i} thiếu chiều dày bản, không vẽ được bản mặt cầu.")
        start = end
    if sized := [t for t in touching if t[1].deck_depth is not None]:
        # Đúng vị trí nối hai nhịp thì vẽ nhịp dày hơn, vì đỉnh trụ nằm dưới nhịp đó.
        i, span = max(sized, key=lambda t: t[1].deck_depth)
        add("deck", f"Nhịp {i} · {span.girder_type}", flat(deck_ring(road, sta, span.deck_depth)))
        if len(touching) > 1:
            warnings.append(f"Đúng vị trí nối hai nhịp, bản mặt cầu vẽ theo nhịp {i}.")

    columns = []
    for i, pier in enumerate(bridge.piers):
        if pier.footprint is None:
            warnings.append(f"Trụ {i + 1} thiếu kích thước, không vẽ.")
        else:
            half = pier.footprint[1] / 2
            columns.append(("pier", f"Trụ {i + 1} · {pier.type}", pier.sta, pier.footprint[0], half, half))
    for i, abutment in enumerate(bridge.abutments):
        if abutment.length is None:
            warnings.append(f"Mố {i + 1} thiếu chiều dài, không vẽ.")
        else:
            section = _section_at(road, abutment.sta)
            left, right = (_half(road, section, abutment.sta, side)[0] for side in ("left", "right"))
            columns.append(("abutment", f"Mố {i + 1} · {abutment.type}", abutment.sta, abutment.length, left, right))
    # Chỉ xét trụ, mố ở gần: tuyến vòng lại có thể làm mặt phẳng kéo dài chạm một trụ ở xa.
    near = [c for c in columns if abs(c[2] - sta) <= c[3] + c[4] + c[5]]
    fills = [(i, a) for i, a in enumerate(bridge.approaches) if a.sta_from - _EDGE <= sta <= a.sta_to + _EDGE]
    if ground is None:
        if near or fills:
            warnings.append("Thiếu cao độ đất nền, chưa vẽ trụ, mố và đoạn cầu dẫn.")
        return
    for kind, label, at, length, left, right in near:
        corners, base, top = column_box(road, ground, at, length, depth_at(bridge, at), left, right)
        if span := cut(corners):
            a, b = span
            add(kind, label, [(a, top), (b, top), (b, base), (a, base)])
    for i, approach in fills:
        add("approach", f"Cầu dẫn {i + 1} · {approach.type}", flat(approach_ring(road, ground, sta)))


def section_dxf(section: CrossSection) -> bytes:
    """Bản vẽ mặt cắt tỉ lệ 1:1, đơn vị mét. Trục ngang là khoảng cách tới tim, trục đứng là cao độ."""
    doc = ezdxf.new("R2010", units=6)
    space = doc.modelspace()
    for name, color in (("MAT-DUONG", 7), ("TIM", 1), ("DAT-NEN", 3), ("GHI-CHU", 2), *((n, 8) for n in _LAYERS.values())):
        doc.layers.add(name, color=color)
    for strip in section.surface:
        space.add_line(strip.start, strip.end, dxfattribs={"layer": "MAT-DUONG"})
    for body in section.bodies:
        space.add_lwpolyline(body.outline, close=True, dxfattribs={"layer": _LAYERS[body.kind]})
    points = [p for s in section.surface for p in (s.start, s.end)] + [p for b in section.bodies for p in b.outline]
    left, right = min(p[0] for p in points), max(p[0] for p in points)
    low, high = min(p[1] for p in points), max(p[1] for p in points)
    space.add_line((0, low - 1), (0, high + 1), dxfattribs={"layer": "TIM"})
    if section.ground_m is not None:
        space.add_line((left - 2, section.ground_m), (right + 2, section.ground_m), dxfattribs={"layer": "DAT-NEN"})
    note = [f"Mặt cắt ngang tại lý trình {section.sta:.3f} m, nhìn theo hướng tuyến",
            f"Cao độ tim {section.axis_elev:.3f} m. Bản sơ bộ, cần kỹ sư kiểm tra.", *section.warnings]
    for i, text in enumerate(note):
        space.add_text(text, height=0.25, dxfattribs={"layer": "GHI-CHU", "insert": (left, low - 2 - 0.45 * i)})
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode("utf-8")
