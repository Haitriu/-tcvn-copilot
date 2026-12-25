"""Mặt cắt ngang tại một lý trình, tính trực tiếp từ mô hình chứ không cắt lưới tam giác hay ảnh hiển thị.

Mặt phẳng cắt thẳng đứng, vuông góc tim tuyến. Tọa độ là khoảng cách ngang tính từ tim (m, dương bên phải
theo hướng tuyến) và cao độ thiết kế (m).

Chỉ thể hiện những gì mô hình khai báo. Nhịp chưa khai báo hình dạng dầm thì vẽ khối đặc theo chiều dày bản.
Không suy ra cốt thép, dầm ngang, gối cầu hay kết cấu áo đường.
"""

import io
import math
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
    barrier_range,
    barrier_ring,
    column_box,
    deck_points,
    depth_at,
    solid_corners,
    support_solids,
)
from app.infra.models import Bridge
from app.infra.shape import ShapeError

type Pair = tuple[float, float]
_EDGE = 1e-6
_LAYERS = {"deck": "BAN-MAT-CAU", "pier": "TRU", "abutment": "MO", "approach": "DAP-CAU-DAN", "barrier": "LAN-CAN",
           "footing": "BE-MONG", "pile": "COC"}
NOTES = {
    True: "Dầm vẽ theo mặt cắt khai báo, chưa có dầm ngang, cốt thép, gối cầu và tay vịn thép.",
    False: "Bản mặt cầu vẽ đặc theo chiều dày khai báo, chưa có khoang rỗng và cốt thép.",
}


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
    holes: list[list[Pair]] = []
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
                if not width:
                    continue  # đầu đoạn vuốt nối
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

    def add(kind: str, label: str, outline: list[Pair], holes: list[list[Pair]] = []) -> None:  # noqa: B006
        area = _area(outline) - sum(_area(h) for h in holes)
        bodies.append(Body(kind=kind, label=label, outline=outline, holes=holes, area_m2=area))

    def flat(ring: list[Point]) -> list[Pair]:
        return [((x - origin[0]) * right[0] + (y - origin[1]) * right[1], z) for x, y, z in ring]

    if bridge is not None:
        _bridge(road, sta, bridge, ground, add, flat, lambda c: _cut(c, origin, forward, right), warnings, origin)
    deck = next((b for b in bodies if b.kind == "deck"), None)
    if deck:
        warnings.append(NOTES[len(deck.outline) > 4])
    return CrossSection(
        sta=sta, lonlat=to_wgs84(road.project.crs, origin), axis_elev=elev_at(road, sta), surface=_surface(road, sta),
        bodies=bodies, ground_m=ground, warnings=warnings,
    )


def _bridge(road, sta, bridge: Bridge, ground: Ground, add, flat, cut, warnings: list[str], origin: Pair) -> None:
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
        try:
            outer, holes, points = deck_points(road, sta, span.deck_depth, span.shape)
        except ShapeError as exc:
            raise BridgeBuildError(f"Nhịp {i}: {exc}") from exc
        rings, at = [], 0
        for ring in (outer, *holes):
            rings.append(flat([tuple(p) for p in points[at:at + len(ring)]]))
            at += len(ring)
        add("deck", f"Nhịp {i} · {span.girder_type}", rings[0], rings[1:])
        if len(touching) > 1:
            warnings.append(f"Đúng vị trí nối hai nhịp, bản mặt cầu vẽ theo nhịp {i}.")

    low, high = barrier_range(bridge)
    if bridge.barrier and low - _EDGE <= sta <= high + _EDGE:
        for side, name in (("left", "trái"), ("right", "phải")):
            add("barrier", f"Gờ lan can {name}", flat(barrier_ring(road, sta, side, bridge.barrier.width, bridge.barrier.height)))

    # Tầm với theo phương dọc tuyến của từng trụ, mố, gồm cả bệ.
    columns, supports = [], []
    for i, pier in enumerate(bridge.piers):
        if pier.footprint is None:
            warnings.append(f"Trụ {i + 1} thiếu kích thước, không vẽ.")
        else:
            supports.append(("pier", i, f"Trụ {i + 1} · {pier.type}", pier.sta))
    for i, abutment in enumerate(bridge.abutments):
        if abutment.length is None:
            warnings.append(f"Mố {i + 1} thiếu chiều dài, không vẽ.")
        else:
            section = _section_at(road, abutment.sta)
            left, right = (_half(road, section, abutment.sta, side)[0] for side in ("left", "right"))
            supports.append(("abutment", i, f"Mố {i + 1}", abutment.sta))
            columns.append(("abutment", f"Mố {i + 1} · {abutment.type}", abutment.sta, abutment.length, left, right))
    # Chỉ xét trụ, mố ở gần: tuyến vòng lại có thể làm mặt phẳng kéo dài chạm một trụ ở xa.
    near = [c for c in columns if abs(c[2] - sta) <= c[3] + c[4] + c[5]]
    fills = [(i, a) for i, a in enumerate(bridge.approaches) if a.sta_from - _EDGE <= sta <= a.sta_to + _EDGE]
    beside = [s for s in supports if abs(s[3] - sta) <= 60]
    if ground is None:
        if near or fills or any(s[0] == "pier" and abs(s[3] - sta) <= sum(bridge.piers[s[1]].footprint) for s in beside):
            warnings.append("Thiếu cao độ đất nền, chưa vẽ trụ, mố và đoạn cầu dẫn.")
        return
    for kind, label, at, length, left, right in near:
        corners, base, top = column_box(road, ground, at, length, depth_at(bridge, at), left, right)
        if span := cut(corners):
            a, b = span
            add(kind, label, [(a, top), (b, top), (b, base), (a, base)])
    names = {"stem": "thân", "cap": "xà mũ", "footing": "bệ", "pile": "cọc"}
    for kind, i, label, at in beside:
        solids = support_solids(road, ground, bridge, kind, i)
        for solid in solids:
            corners = solid_corners(road, at, solid)
            if math.dist(corners[0], origin) > 100 or not (span := cut(corners)):
                continue
            a, b = span
            plain = kind == "pier" and len(solids) == 1
            add(solid.part if solid.part in ("footing", "pile") else kind, label if plain else f"{label} · {names[solid.part]}",
                [(a, solid.top), (b, solid.top), (b, solid.base), (a, solid.base)])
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
        for ring in (body.outline, *body.holes):
            space.add_lwpolyline(ring, close=True, dxfattribs={"layer": _LAYERS[body.kind]})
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
