"""Hình dạng chi tiết của bộ phận cầu: mặt cắt dầm và các khối của trụ, mố, bệ, cọc.

Dùng chung cho lưới 3D (`bridge.py`), mặt cắt ngang (`section.py`) và ước tính uốn (`strength.py`) để ba nơi
không lệch nhau. Mọi kích thước do người dùng khai báo; thiếu hoặc mâu thuẫn thì báo lỗi, không tự sửa.

Hệ trục mặt cắt dầm: `u` ngang tính từ tim tuyến (dương bên phải), `v` sâu tính từ mặt cầu xuống (m).
"""

from dataclasses import dataclass
from math import cos, pi, sin

import numpy as np
import shapely
import trimesh
from shapely.geometry import Polygon

from app.infra.models import BeamShape, BoxShape, Foundation, GirderShape, Pier

type UV = tuple[float, float]
type Ring = list[UV]
_GAP = 1e-3
#: Số cạnh thay cho hình tròn. Diện tích thật của cọc, trụ tròn lớn hơn khoảng 1%.
SIDES = 24


class ShapeError(ValueError):
    """Kích thước chi tiết thiếu hoặc mâu thuẫn."""


def girder_rings(shape: GirderShape | None, left: float, right: float, depth: float) -> tuple[Ring, list[Ring]]:
    """Đường bao và các lỗ rỗng của dầm. Số đỉnh chỉ phụ thuộc loại dầm nên nối được giữa các lý trình."""
    if shape is None:
        return [(-left, 0.0), (right, 0.0), (right, depth), (-left, depth)], []
    return (_box if isinstance(shape, BoxShape) else _beams)(shape, left, right, depth)


def _need(ok: bool, message: str) -> None:
    if not ok:
        raise ShapeError(message)


def _box(s: BoxShape, left: float, right: float, depth: float) -> tuple[Ring, list[Ring]]:
    width, c = left + right, (right - left) / 2
    _need(s.top_width < width - _GAP, f"Dầm hộp: bề rộng hộp phía trên {s.top_width:g} m phải nhỏ hơn mặt cầu {width:g} m.")
    _need(s.bottom_width <= s.top_width, "Dầm hộp: đáy hộp phải không rộng hơn phía trên.")
    _need(s.edge_slab <= s.top_slab, "Dầm hộp: mép cánh phải không dày hơn bản trên.")
    _need(s.top_slab + s.bottom_slab < depth - _GAP, f"Dầm hộp: bản trên và bản đáy cộng lại phải nhỏ hơn chiều cao {depth:g} m.")

    def half(v: float) -> float:
        return (s.top_width + (s.bottom_width - s.top_width) * (v - s.top_slab) / (depth - s.top_slab)) / 2

    outer = [(-left, 0.0), (right, 0.0), (right, s.edge_slab), (c + half(s.top_slab), s.top_slab), (c + half(depth), depth),
             (c - half(depth), depth), (c - half(s.top_slab), s.top_slab), (-left, s.edge_slab)]
    levels = (s.top_slab, depth - s.bottom_slab)
    clear = [(2 * half(v) - (s.cells + 1) * s.web) / s.cells for v in levels]
    _need(min(clear) > _GAP, "Dầm hộp: sườn quá dày hoặc quá nhiều khoang, không còn khoang rỗng.")
    holes = []
    for k in range(s.cells):
        (a, b), (d, e) = ((c - half(v) + s.web + k * (w + s.web), c - half(v) + s.web + k * (w + s.web) + w)
                          for v, w in zip(levels, clear, strict=True))
        holes.append([(a, levels[0]), (b, levels[0]), (e, levels[1]), (d, levels[1])])
    return outer, holes


def _beams(s: BeamShape, left: float, right: float, depth: float) -> tuple[Ring, list[Ring]]:
    width, c = left + right, (right - left) / 2
    flange = max(s.top_flange, s.bottom_flange)
    _need(s.web < min(s.top_flange, s.bottom_flange) - _GAP, "Dầm chữ I: sườn phải mỏng hơn hai cánh.")
    _need(s.count == 1 or s.spacing > flange + _GAP, "Dầm chữ I: khoảng cách dầm phải lớn hơn bề rộng cánh.")
    _need((s.count - 1) * s.spacing + flange < width - _GAP, f"Dầm chữ I: {s.count} dầm không nằm vừa mặt cầu rộng {width:g} m.")
    _need(s.slab + s.top_thick + s.bottom_thick < depth - _GAP, f"Dầm chữ I: bản và hai cánh cộng lại phải nhỏ hơn chiều cao {depth:g} m.")
    half = [(s.top_flange / 2, s.slab), (s.top_flange / 2, s.slab + s.top_thick), (s.web / 2, s.slab + s.top_thick),
            (s.web / 2, depth - s.bottom_thick), (s.bottom_flange / 2, depth - s.bottom_thick), (s.bottom_flange / 2, depth)]
    ring: Ring = [(-left, 0.0), (right, 0.0), (right, s.slab)]
    for i in reversed(range(s.count)):
        x = c + (i - (s.count - 1) / 2) * s.spacing
        ring += [(x + w, v) for w, v in half] + [(x - w, v) for w, v in reversed(half)]
    return [*ring, (-left, s.slab)], []


def _area2(ring: Ring) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1], strict=True))


@dataclass(frozen=True)
class SectionProperties:
    area: float  # m²
    centroid: float  # từ mặt cầu xuống trọng tâm (m)
    inertia: float  # quanh trục ngang qua trọng tâm (m⁴)


def section_properties(outer: Ring, holes: list[Ring]) -> SectionProperties:
    """Diện tích, trọng tâm, mô men quán tính của tiết diện nguyên, chưa xét nứt, cốt thép hay bề rộng hữu hiệu."""
    area = first = second = 0.0
    for ring, sign in ((outer, 1), *((h, -1) for h in holes)):
        turn = sign * (1 if _area2(ring) > 0 else -1)
        for (u1, v1), (u2, v2) in zip(ring, ring[1:] + ring[:1], strict=True):
            cross = turn * (u1 * v2 - u2 * v1)
            area += cross / 2
            first += cross * (v1 + v2) / 6
            second += cross * (v1 * v1 + v1 * v2 + v2 * v2) / 12
    centroid = first / area
    return SectionProperties(area, centroid, second - area * centroid**2)


def sweep(sections: list[tuple[Ring, list[Ring]]], stations: list[list[np.ndarray]]) -> trimesh.Trimesh:
    """Khối kín qua các mặt cắt cùng số đỉnh. `stations[i]` là tọa độ 3D ứng với mọi đỉnh của mặt cắt `i`."""
    rings = [sections[0][0], *sections[0][1]]
    size = sum(len(r) for r in rings)
    faces: list[tuple[int, int, int]] = []
    base = 0
    for k, ring in enumerate(rings):
        n, flip = len(ring), (_area2(ring) > 0) == (k > 0)
        for i in range(len(stations) - 1):
            for j in range(n):
                a, b = i * size + base + j, i * size + base + (j + 1) % n
                quad = [(a, b, b + size), (a, b + size, a + size)]
                faces += [(x, z, y) for x, y, z in quad] if flip else quad
        base += n
    for i, reverse in ((0, True), (len(stations) - 1, False)):
        outer, holes = sections[i]
        index = {p: i * size + k for k, p in enumerate(q for r in (outer, *holes) for q in r)}
        for triangle in shapely.get_parts(shapely.constrained_delaunay_triangles(Polygon(outer, holes))):
            points = list(triangle.exterior.coords)[:3]
            a, b, c = (index[p] for p in points)
            faces.append((a, c, b) if (_area2(points) > 0) == reverse else (a, b, c))
    mesh = trimesh.Trimesh(vertices=np.asarray([p for s in stations for p in s], dtype=float), faces=faces, process=False)
    if mesh.volume < 0:
        mesh.invert()
    return mesh


@dataclass(frozen=True)
class Solid:
    """Khối đứng, tọa độ (dọc, ngang) so với tâm trụ hoặc mố, cao độ thật."""

    part: str
    outline: tuple[UV, ...]
    base: float
    top: float


def _rect(along: float, left: float, right: float, at: UV = (0.0, 0.0)) -> tuple[UV, ...]:
    return tuple((at[0] + a * along / 2, at[1] + w) for a, w in ((-1, -left), (-1, right), (1, right), (1, -left)))


def _circle(diameter: float, at: UV) -> tuple[UV, ...]:
    return tuple((at[0] + cos(2 * pi * k / SIDES) * diameter / 2, at[1] + sin(2 * pi * k / SIDES) * diameter / 2)
                 for k in range(SIDES))


def pier_solids(pier: Pier, ground: float, soffit: float) -> list[Solid]:
    along, across = pier.footprint  # type: ignore[misc]  # bên gọi đã kiểm
    if pier.round:
        along = across
    solids, top = [], soffit
    base = ground - (pier.foundation.cover if pier.foundation else 0)
    if pier.cap:
        reach = (pier.columns - 1) * (pier.spacing or 0) + across
        _need(pier.cap.across >= reach - 1e-9, f"Xà mũ rộng {pier.cap.across:g} m không phủ hết các cột ({reach:g} m).")
        _need(pier.cap.along >= along - 1e-9, "Xà mũ phải không hẹp hơn cột theo phương dọc tuyến.")
        top = soffit - pier.cap.depth
        solids.append(Solid("cap", _rect(pier.cap.along, pier.cap.across / 2, pier.cap.across / 2), top, soffit))
    _need(top > base + _GAP, "Không còn chỗ cho thân trụ giữa đất nền và đáy dầm.")
    if pier.columns > 1:
        _need((pier.spacing or 0) > across + _GAP, "Khoảng cách cột trụ phải lớn hơn bề rộng cột.")
    for i in range(pier.columns):
        at = (0.0, (i - (pier.columns - 1) / 2) * (pier.spacing or 0))
        outline = _circle(across, at) if pier.round else _rect(along, across / 2, across / 2, at)
        solids.append(Solid("stem", outline, base, top))
    if pier.foundation:
        _need(pier.foundation.across >= (pier.columns - 1) * (pier.spacing or 0) + across - 1e-9
              and pier.foundation.along >= along - 1e-9, "Bệ trụ nhỏ hơn chân trụ.")
        solids += foundation_solids(pier.foundation, base)
    return solids


def foundation_solids(f: Foundation, top: float) -> list[Solid]:
    solids = [Solid("footing", _rect(f.along, f.across / 2, f.across / 2), top - f.depth, top)]
    if p := f.piles:
        for count, spacing, size in ((p.rows, p.spacing, f.along), (p.columns, p.spacing, f.across)):
            _need(count == 1 or spacing > p.diameter + _GAP, "Khoảng cách cọc phải lớn hơn đường kính cọc.")
            _need((count - 1) * spacing + p.diameter <= size + 1e-9, "Nhóm cọc không nằm vừa dưới bệ.")
        for r in range(p.rows):
            for c in range(p.columns):
                at = ((r - (p.rows - 1) / 2) * p.spacing, (c - (p.columns - 1) / 2) * p.spacing)
                solids.append(Solid("pile", _circle(p.diameter, at), top - f.depth - p.length, top - f.depth))
    return solids
