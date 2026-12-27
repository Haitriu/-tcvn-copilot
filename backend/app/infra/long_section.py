"""Mặt cắt dọc cầu triển khai theo tuyến, tính từ mô hình như `section.py`, không cắt lưới tam giác.

Mặt cắt thẳng đứng, chạy song song với tim tuyến và cách tim `offset` mét (dương bên phải). Trục ngang là lý trình
của tim, trục đứng là cao độ, nên đường cong được trải phẳng. Bộ phận không bị cắt nhưng nằm bên phải mặt cắt là phần
nhìn thấy phía sau, vẽ theo hình chiếu và không có diện tích.
"""

import io
from itertools import groupby

import ezdxf
import numpy as np
from pydantic import BaseModel
from shapely import get_parts
from shapely.geometry import LineString, Polygon

from app.drawing.models import RoadModel
from app.infra.bridge import (
    BridgeBuildError,
    _frame,
    _half,
    _section_at,
    _stations,
    approach_ring,
    barrier_range,
    deck_points,
    deck_ring,
    depth_at,
    support_solids,
    support_widths,
)
from app.infra.models import Bridge
from app.infra.section import _LAYERS, Pair, _area, _surface
from app.infra.shape import ShapeError, Solid

_EDGE = 1e-6
_NAMES = {"stem": "thân", "cap": "xà mũ", "footing": "bệ", "pile": "cọc"}
NOTE = "Hình trải phẳng theo tuyến. Chưa có gờ lan can, dầm ngang, cốt thép và gối cầu."


class LongBody(BaseModel):
    kind: str
    label: str
    cut: bool  # sai: nhìn thấy phía sau mặt cắt
    outline: list[Pair]
    area_m2: float | None = None


class LongSpan(BaseModel):
    index: int
    sta_from: float
    sta_to: float
    depth_m: float | None = None
    soffit_m: float | None = None  # đáy dầm thấp nhất trên mặt cắt này
    soffit_sta: float | None = None
    clear_m: float | None = None  # từ đáy dầm thấp nhất tới nền phẳng, không phải tĩnh không theo quy chuẩn


class LongSection(BaseModel):
    structure: str
    offset_m: float
    sta_from: float
    sta_to: float
    surface: list[Pair]
    spans: list[LongSpan]
    bodies: list[LongBody]
    ground_m: float | None = None
    warnings: list[str] = []


def _slices(rings: list[list[Pair]], offset: float) -> list[Pair]:
    """Các khoảng cao độ (đáy, đỉnh) mà đường thẳng đứng đi qua một mặt cắt ngang, từ trên xuống."""
    shape = Polygon(rings[0], rings[1:])
    _, low, _, high = shape.bounds
    hits = get_parts(shape.intersection(LineString([(offset, low - 1), (offset, high + 1)])))
    ranges = [(g.bounds[1], g.bounds[3]) for g in hits if g.length > _EDGE]
    return sorted(ranges, reverse=True)


def _ribbons(columns: list[tuple[float, list[Pair]]]) -> list[list[Pair]]:
    """Nối các khoảng cao độ qua từng lý trình thành đường bao kín. Số khoảng đổi thì ngắt thành đoạn mới."""
    rings = []
    for count, group in groupby(columns, key=lambda c: len(c[1])):
        run = list(group)
        if len(run) > 1:
            rings += [[(s, r[i][1]) for s, r in run] + [(s, r[i][0]) for s, r in reversed(run)] for i in range(count)]
    return rings


def station_of(road: RoadModel, xy: tuple[float, float], guess: float) -> float:
    """Lý trình có pháp tuyến đi qua một điểm gần tuyến."""
    sta = guess
    for _ in range(60):
        center, forward, _ = _frame(road, sta)
        step = (xy[0] - center[0]) * forward[0] + (xy[1] - center[1]) * forward[1]
        sta += step
        if abs(step) < 1e-7:
            break
    return float(sta)


def _crossing(road: RoadModel, solid: Solid, sta: float, offset: float, limits: Pair) -> tuple[bool, float, float] | None:
    """Đoạn lý trình mặt cắt đi qua khối, hoặc hình chiếu của khối nếu nó nằm phía sau. None: nằm phía trước, không vẽ."""
    center, forward, side = _frame(road, sta)
    reach = max(abs(a) for a, _ in solid.outline) + 1
    path = []
    for s in np.linspace(max(limits[0], sta - reach), min(limits[1], sta + reach), max(9, int(reach * 8))):
        point, _, right = _frame(road, s)
        d = point + right * offset - center
        path.append((float(d @ forward), float(d @ side), float(s)))
    hit = Polygon(solid.outline).intersection(LineString([p[:2] for p in path]))
    along, stations = [p[0] for p in path], [p[2] for p in path]
    if hit.length > _EDGE:
        return True, float(np.interp(hit.bounds[0], along, stations)), float(np.interp(hit.bounds[2], along, stations))
    if min(w for _, w in solid.outline) < offset:
        return None
    ends = [station_of(road, tuple((center + forward * a + side * w)[:2]), sta + a) for a, w in solid.outline]
    return False, min(ends), max(ends)


def long_section(road: RoadModel, bridge: Bridge, ground: float | None = None, offset: float = 0.0) -> LongSection:
    """`ground`: cao độ đất nền phẳng (m). Không có thì không vẽ trụ, mố, cầu dẫn và ghi cảnh báo."""
    lines = road.alignment.horizontal
    limits = (road.alignment.start_station, lines[-1].sta_start + lines[-1].length)
    low, high = barrier_range(bridge)
    if low < limits[0] - _EDGE or high > limits[1] + _EDGE:
        raise BridgeBuildError(f"Cầu nằm ngoài tuyến ({limits[0]:g} đến {limits[1]:g}).")
    step = max(1.0, (high - low) / 400)
    bodies: list[LongBody] = []
    spans: list[LongSpan] = []
    warnings: list[str] = []

    def across(sta: float) -> tuple[float, float]:
        section = _section_at(road, sta)
        left, right = (_half(road, section, sta, side)[0] for side in ("left", "right"))
        if not -left < offset < right:
            raise BridgeBuildError(f"Mặt cắt cách tim {offset:g} m nằm ngoài mặt cầu tại lý trình {sta:g} (trái {left:g} m, phải {right:g} m).")
        return left, right

    def add(kind: str, label: str, rings: list[list[Pair]]) -> None:
        bodies.extend(LongBody(kind=kind, label=label, cut=True, outline=r, area_m2=_area(r)) for r in rings)

    def surface(sta: float) -> float:
        """Mặt đường thật tại mặt cắt, có dốc ngang từng dải."""
        across(sta)
        side = "left" if offset < 0 else "right"
        strips = [s for s in _surface(road, sta) if s.side == side]
        return float(np.interp(abs(offset), [abs(strips[0].start[0]), *(abs(s.end[0]) for s in strips)], [strips[0].start[1], *(s.end[1] for s in strips)]))

    def top(sta: float) -> float:
        """Đỉnh khối đắp cầu dẫn: nối thẳng hai mép như mô hình 3D."""
        left, right = across(sta)
        tl, tr, _, _ = deck_ring(road, sta, 0)
        return tl[2] + (tr[2] - tl[2]) * (offset + left) / (left + right)

    start = bridge.sta_from
    for i, span in enumerate(bridge.spans, start=1):
        end, row = start + span.length, LongSpan(index=i, sta_from=start, sta_to=start + span.length, depth_m=span.deck_depth)
        spans.append(row)
        if span.deck_depth is None:
            warnings.append(f"Nhịp {i} thiếu chiều dày bản, không vẽ được bản mặt cầu.")
        else:
            columns = []
            for sta in _stations(road, start, end, step):
                across(sta)
                try:
                    outer, holes, points = deck_points(road, sta, span.deck_depth, span.shape)
                except ShapeError as exc:
                    raise BridgeBuildError(f"Nhịp {i}: {exc}") from exc
                rings, at = [], 0
                for ring in (outer, *holes):
                    rings.append([(u, float(p[2])) for (u, _), p in zip(ring, points[at:at + len(ring)], strict=True)])
                    at += len(ring)
                columns.append((sta, _slices(rings, offset)))
            add("deck", f"Nhịp {i} · {span.girder_type}", _ribbons(columns))
            row.soffit_sta, row.soffit_m = min(((s, r[-1][0]) for s, r in columns if r), key=lambda c: c[1])
            if ground is not None:
                row.clear_m = row.soffit_m - ground
        start = end

    supports: list[tuple[str, int, str, float, list[Solid]]] = []
    for i, pier in enumerate(bridge.piers):
        if pier.footprint is None:
            warnings.append(f"Trụ {i + 1} thiếu kích thước, không vẽ.")
        elif ground is not None:
            supports.append(("pier", i, f"Trụ {i + 1} · {pier.type}", pier.sta, support_solids(road, ground, bridge, "pier", i)))
    for i, abutment in enumerate(bridge.abutments):
        if abutment.length is None:
            warnings.append(f"Mố {i + 1} thiếu chiều dài, không vẽ.")
        elif ground is not None:
            left, right = support_widths(road, bridge, abutment.sta)
            half, sta = abutment.length / 2, abutment.sta
            soffit = float(_frame(road, sta)[0][2]) - depth_at(bridge, sta)
            if ground >= soffit:
                raise BridgeBuildError(f"Đất nền cao hơn đáy dầm tại lý trình {sta:g}.")
            body = Solid("abutment", ((-half, -left), (-half, right), (half, right), (half, -left)), ground, soffit)
            supports.append(("abutment", i, f"Mố {i + 1} · {abutment.type}", sta, [body, *support_solids(road, ground, bridge, "abutment", i)]))
    seen = set()
    for kind, _, label, sta, solids in supports:
        for solid in solids:
            if not (hit := _crossing(road, solid, sta, offset, limits)):
                continue
            cut, a, b = hit
            name = label if solid.part == "abutment" or len(solids) == 1 else f"{label} · {_NAMES[solid.part]}"
            key = (name, cut, round(a, 3), round(b, 3), solid.base)
            if key in seen:  # cọc, cột cùng hàng ngang che nhau
                continue
            seen.add(key)
            ring = [(a, solid.top), (b, solid.top), (b, solid.base), (a, solid.base)]
            bodies.append(LongBody(kind=solid.part if solid.part in ("footing", "pile") else kind, label=name, cut=cut,
                                   outline=ring, area_m2=_area(ring) if cut else None))
    for i, approach in enumerate(bridge.approaches):
        if ground is not None:
            columns = [(s, [(approach_ring(road, ground, s)[2][2], top(s))]) for s in _stations(road, approach.sta_from, approach.sta_to, step)]
            add("approach", f"Cầu dẫn {i + 1} · {approach.type}", _ribbons(columns))
    if ground is None:
        warnings.append("Thiếu cao độ đất nền, chưa vẽ trụ, mố và đoạn cầu dẫn.")
    return LongSection(
        structure=bridge.id, offset_m=offset, sta_from=low, sta_to=high, surface=[(s, surface(s)) for s in _stations(road, low, high, step)],
        spans=spans, bodies=bodies, ground_m=ground, warnings=[*warnings, NOTE],
    )


def long_section_dxf(section: LongSection) -> bytes:
    """Bản vẽ tỉ lệ 1:1, đơn vị mét. Trục ngang là lý trình, trục đứng là cao độ."""
    doc = ezdxf.new("R2010", units=6)
    space = doc.modelspace()
    doc.linetypes.add("KHUAT", pattern=[0.75, 0.5, -0.25])
    for name, color in (("MAT-DUONG", 7), ("DAT-NEN", 3), ("GHI-CHU", 2), *((n, 8) for n in _LAYERS.values())):
        doc.layers.add(name, color=color)
    doc.layers.add("NHIN-THAY", color=9, linetype="KHUAT")
    space.add_lwpolyline(section.surface, dxfattribs={"layer": "MAT-DUONG"})
    for body in section.bodies:
        space.add_lwpolyline(body.outline, close=True, dxfattribs={"layer": _LAYERS[body.kind] if body.cut else "NHIN-THAY"})
    if section.ground_m is not None:
        space.add_line((section.sta_from - 2, section.ground_m), (section.sta_to + 2, section.ground_m), dxfattribs={"layer": "DAT-NEN"})
    bottom = min(p[1] for ring in (section.surface, *(b.outline for b in section.bodies)) for p in ring)
    note = [f"Mặt cắt dọc cầu {section.structure}, cách tim {section.offset_m:g} m (dương bên phải), trải phẳng theo lý trình",
            "Nét đứt: phần nhìn thấy phía sau. Bản sơ bộ, cần kỹ sư kiểm tra.", *section.warnings]
    for i, text in enumerate(note):
        space.add_text(text, height=0.5, dxfattribs={"layer": "GHI-CHU", "insert": (section.sta_from, bottom - 2 - 0.9 * i)})
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode("utf-8")
