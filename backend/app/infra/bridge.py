"""Dựng cầu từ `InfraModel` thành GLB, cùng hệ trục với `build_corridor`.

Hệ trục là Đông, Bắc, cao độ (m), gốc tại đầu tuyến. Gốc WGS84 nằm trong `scene.metadata['origin']`,
bằng gốc của thân đường để hai tệp GLB đặt chồng khít.

Nguyên tắc: không tự đặt kích thước. Mỗi kích thước lấy từ mô hình (nhịp, chiều dày bản,
chân trụ, chiều dài mố) hoặc từ mặt cắt điển hình (bề rộng). Thiếu kích thước bắt buộc thì báo lỗi,
thiếu kích thước của một bộ phận phụ thì bỏ bộ phận đó và ghi cảnh báo.

Giản lược đã biết (ghi trong báo cáo):
- Trụ và mố có đỉnh tại đáy dầm ở tim tuyến, bỏ qua độ chênh do dốc ngang.
- Dầm có khai báo `shape` thì dựng đúng dầm hộp hoặc dầm chữ I; không có thì là khối đặc theo chiều dày bản.
  Chưa có dầm ngang, gối cầu, khe co giãn, cốt thép và cáp.
- Mố đặt tâm tại lý trình khai báo. Đoạn cầu dẫn là khối đắp có hai mặt bên thẳng đứng thay cho tường chắn.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from itertools import pairwise
from math import cos, radians, sin

import numpy as np
import trimesh

from app.drawing.corridor import SEAM, XYZ, corridor_origin, mesh_origin, section_steps, typical_at
from app.drawing.corridor import half_section as _half
from app.drawing.geo import to_wgs84
from app.drawing.geometry import elev_at, point_at, tangent_at
from app.drawing.models import RoadModel, TypicalSection
from app.infra.models import Bridge, GirderShape, InfraModel, Pier
from app.infra.shape import Ring, ShapeError, Solid, foundation_solids, girder_rings, pier_solids, sweep

type Ground = float | Callable[[float, float], float | None] | None
type Point = tuple[float, float, float]
_COLORS = {
    "deck": (170, 170, 168, 255),
    "pier": (140, 140, 138, 255),
    "abutment": (120, 120, 118, 255),
    "approach": (174, 122, 81, 255),
    "barrier": (205, 208, 205, 255),
    "footing": (112, 112, 110, 255),
    "pile": (98, 98, 97, 255),
}
_TOLERANCE = 0.01


#: Chặn mô hình quá lớn làm treo máy chủ, không phải giới hạn kỹ thuật (m).
MAX_LENGTH = 50_000.0
MAX_POSTS, MAX_PILES = 2_500, 6_000  # chặn số liệu gõ nhầm làm nghẽn máy chủ


class BridgeBuildError(ValueError):
    """Thiếu hoặc mâu thuẫn dữ liệu, không dựng được cầu."""


@dataclass
class BridgeBuild:
    glb: bytes
    origin: XYZ
    parts: dict[str, int]
    warnings: list[str] = field(default_factory=list)


@dataclass
class BridgePiece:
    """Một bộ phận đã dựng. `index` là vị trí trong `spans`, `piers`, `abutments` hoặc `approaches`.

    Với `barrier`, 0 là bên trái và 1 là bên phải. Với `footing` và `pile`, `owner` cho biết thuộc trụ hay mố nào.
    """

    kind: str
    index: int
    mesh: trimesh.Trimesh  # số thực 64 bit, đã trừ gốc đầu tuyến như trong GLB
    part: str = ""  # `stem` hoặc `cap` với trụ
    owner: str = ""  # `pier` hoặc `abutment`


@dataclass
class BridgeMeshes:
    pieces: list[BridgePiece]
    origin: XYZ
    warnings: list[str] = field(default_factory=list)


def _section_at(road: RoadModel, sta: float) -> TypicalSection:
    if section := typical_at(road, sta):
        return section
    raise BridgeBuildError(f"Thiếu mặt cắt điển hình tại lý trình {sta:g}, không biết bề rộng mặt cầu.")


def _frame(road: RoadModel, sta: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Tâm tuyến (x, y, z), hướng tiến và pháp tuyến bên phải theo mặt bằng."""
    x, y = point_at(road, sta)
    b = radians(tangent_at(road, sta))
    return np.array((x, y, elev_at(road, sta))), np.array((sin(b), cos(b), 0.0)), np.array((cos(b), -sin(b), 0.0))


def _prism(rings: list[list[Point]]) -> trimesh.Trimesh:
    """Khối kín qua các vòng 4 điểm (trên trái, trên phải, dưới phải, dưới trái)."""
    vertices = np.asarray([p for ring in rings for p in ring], dtype=float)
    faces: list[tuple[int, int, int]] = []
    for i in range(len(rings) - 1):
        for k in range(4):
            a, b = 4 * i + k, 4 * i + (k + 1) % 4
            c, d = b + 4, a + 4
            faces += [(a, b, c), (a, c, d)]
    last = 4 * (len(rings) - 1)
    faces += [(0, 2, 1), (0, 3, 2), (last, last + 1, last + 2), (last, last + 2, last + 3)]
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    if mesh.volume < 0:
        mesh.invert()
    return mesh


def _extrude(top: list[Point], bottom: list[Point]) -> trimesh.Trimesh:
    """Khối kín từ hai vòng 4 điểm cùng thứ tự."""
    vertices = np.asarray([*top, *bottom], dtype=float)
    faces = [(0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6)]
    for k in range(4):
        a, b = k, (k + 1) % 4
        faces += [(b, a, a + 4), (b, a + 4, b + 4)]  # cạnh chung ngược chiều với hai đáy
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    if mesh.volume < 0:
        mesh.invert()
    return mesh


def _column(
    road: RoadModel, ground: Ground, sta: float, length: float, depth: float, left: float, right: float
) -> trimesh.Trimesh:
    """Trụ hoặc mố: hộp từ đất nền lên đáy dầm tại tim tuyến."""
    corners, base, top = column_box(road, ground, sta, length, depth, left, right)
    return _extrude([(x, y, top) for x, y in corners], [(x, y, base) for x, y in corners])


def column_box(
    road: RoadModel, ground: Ground, sta: float, length: float, depth: float, left: float, right: float
) -> tuple[list[tuple[float, float]], float, float]:
    """Bốn góc mặt bằng, cao độ chân và đỉnh của trụ hoặc mố."""
    center, forward, side = _frame(road, sta)
    base = _ground_at(ground, road, center[0], center[1])
    top = center[2] - depth
    if base >= top:
        raise BridgeBuildError(f"Đất nền cao hơn đáy dầm tại lý trình {sta:g}.")
    corners = [
        (center[0] + forward[0] * a * length / 2 + side[0] * w, center[1] + forward[1] * a * length / 2 + side[1] * w)
        for a, w in ((-1, -left), (-1, right), (1, right), (1, -left))
    ]
    return corners, base, top


def deck_ring(road: RoadModel, sta: float, depth: float) -> list[Point]:
    """Bốn góc bản mặt cầu tại một lý trình: trên trái, trên phải, dưới phải, dưới trái."""
    center, _, right = _frame(road, sta)
    section = _section_at(road, sta)
    (lw, ld), (rw, rd) = _half(road, section, sta, "left"), _half(road, section, sta, "right")
    tl = center - right * lw + (0, 0, ld)
    tr = center + right * rw + (0, 0, rd)
    down = np.array((0, 0, depth))
    return [tuple(tl), tuple(tr), tuple(tr - down), tuple(tl - down)]


def deck_points(road: RoadModel, sta: float, depth: float, shape: GirderShape | None) -> tuple[Ring, list[Ring], list[np.ndarray]]:
    """Mặt cắt dầm (đường bao, lỗ rỗng) và tọa độ 3D từng đỉnh. Mặt trên nối thẳng hai mép như `deck_ring`."""
    center, _, side = _frame(road, sta)
    section = _section_at(road, sta)
    (lw, ld), (rw, rd) = _half(road, section, sta, "left"), _half(road, section, sta, "right")
    outer, holes = girder_rings(shape, lw, rw, depth)

    def at(u: float, v: float) -> np.ndarray:
        return center + side * u + (0, 0, ld + (rd - ld) * (u + lw) / (lw + rw) - v)

    return outer, holes, [at(u, v) for ring in (outer, *holes) for u, v in ring]


def barrier_ring(road: RoadModel, sta: float, side: str, width: float, height: float) -> list[Point]:
    """Bốn góc gờ lan can đặt trên mép mặt đường: đỉnh ngoài, đỉnh trong, chân trong, chân ngoài."""
    tl, tr, _, _ = (np.array(p) for p in deck_ring(road, sta, 0))
    span = float(np.hypot(*(tr - tl)[:2]))
    if 2 * width >= span:
        raise BridgeBuildError(f"Hai gờ lan can rộng {width:g} m không nằm vừa mặt cầu {span:g} m.")
    outer, inner = (tl, tl + (tr - tl) * width / span) if side == "left" else (tr, tr + (tl - tr) * width / span)
    up = np.array((0, 0, height))
    return [tuple(outer + up), tuple(inner + up), tuple(inner), tuple(outer)]


def solid_corners(road: RoadModel, sta: float, solid: Solid) -> list[tuple[float, float]]:
    center, forward, side = _frame(road, sta)
    return [(center[0] + forward[0] * a + side[0] * w, center[1] + forward[1] * a + side[1] * w) for a, w in solid.outline]


def support_solids(road: RoadModel, ground: Ground, bridge: Bridge, kind: str, index: int) -> list[Solid]:
    """Các khối của một trụ hoặc phần móng của một mố, cao độ tuyệt đối."""
    support = bridge.piers[index] if kind == "pier" else bridge.abutments[index]
    center = _frame(road, support.sta)[0]
    base, soffit = _ground_at(ground, road, center[0], center[1]), center[2] - depth_at(bridge, support.sta)
    if base >= soffit:
        raise BridgeBuildError(f"Đất nền cao hơn đáy dầm tại lý trình {support.sta:g}.")
    try:
        if isinstance(support, Pier):
            solids = pier_solids(support, base, soffit)
        else:
            solids = foundation_solids(support.foundation, base) if support.foundation else []
    except ShapeError as exc:
        name = "Trụ" if kind == "pier" else "Mố"
        raise BridgeBuildError(f"{name} {index + 1}: {exc}") from exc
    # Dầm nằm giữa mặt cầu. Hai bên rộng khác nhau thì giữa mặt cầu lệch khỏi tim tuyến, trụ và móng phải lệch theo.
    left, right = support_widths(road, bridge, support.sta)
    middle = (right - left) / 2
    return [replace(s, outline=tuple((a, w + middle) for a, w in s.outline)) for s in solids] if middle else solids


def support_widths(road: RoadModel, bridge: Bridge, sta: float) -> tuple[float, float]:
    """Bề rộng trái, phải của mặt cầu trên một trụ hoặc mố. Mố đứng đúng chỗ đổi mặt cắt thì lấy mặt cắt phía cầu."""
    if abs(sta - bridge.sta_to) <= _TOLERANCE:
        sta -= SEAM
    section = _section_at(road, sta)
    return _half(road, section, sta, "left")[0], _half(road, section, sta, "right")[0]


def _solid_mesh(road: RoadModel, sta: float, solid: Solid) -> trimesh.Trimesh:
    corners = solid_corners(road, sta, solid)
    n = len(corners)
    vertices = np.asarray([(x, y, z) for z in (solid.base, solid.top) for x, y in corners])
    faces = [(0, i + 1, i) for i in range(1, n - 1)] + [(n, n + i, n + i + 1) for i in range(1, n - 1)]
    for i in range(n):
        j = (i + 1) % n
        faces += [(i, j, n + j), (i, n + j, n + i)]
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    if mesh.volume < 0:
        mesh.invert()
    return mesh


def approach_ring(road: RoadModel, ground: Ground, sta: float) -> list[Point]:
    """Bốn góc khối đắp cầu dẫn tại một lý trình, cùng thứ tự với `deck_ring`."""
    center = _frame(road, sta)[0]
    tl, tr, _, _ = deck_ring(road, sta, 0)
    base = _ground_at(ground, road, center[0], center[1])
    if base >= min(tl[2], tr[2]):
        raise BridgeBuildError(f"Đất nền cao hơn mặt đường tại lý trình {sta:g}, không dựng được cầu dẫn.")
    return [tl, tr, (tr[0], tr[1], base), (tl[0], tl[1], base)]


def depth_at(bridge: Bridge, sta: float) -> float:
    """Chiều dày bản lớn nhất của các nhịp chạm lý trình này."""
    start, depths = bridge.sta_from, []
    for span in bridge.spans:
        if start - _TOLERANCE <= sta <= start + span.length + _TOLERANCE and span.deck_depth is not None:
            depths.append(span.deck_depth)
        start += span.length
    if not depths:
        raise BridgeBuildError(f"Lý trình {sta:g} nằm ngoài các nhịp cầu.")
    return max(depths)


def _approach(road: RoadModel, ground: Ground, start: float, end: float, step: float) -> trimesh.Trimesh:
    """Khối đắp dưới mặt đường, hai mặt bên thẳng đứng thay cho tường chắn."""
    return _prism([approach_ring(road, ground, sta) for sta in _stations(road, start, end, step)])


def _ground_at(ground: Ground, road: RoadModel, x: float, y: float) -> float:
    if isinstance(ground, (int, float)):
        return float(ground)
    value = ground(*to_wgs84(road.project.crs, (x, y))) if ground is not None else None
    if value is None:
        raise BridgeBuildError("Không có cao độ đất nền tại vị trí trụ, mố hoặc cầu dẫn.")
    return value


def _stations(road: RoadModel, start: float, end: float, step: float) -> list[float]:
    """Chia đều giữa các điểm gãy (đỉnh bình đồ, đỉnh trắc dọc, hai đầu vuốt nối) để mặt cầu không cắt góc qua đỉnh."""
    breaks = {e.sta_start for e in road.alignment.horizontal}
    breaks.update(b for s in road.typical_sections if s.tapered() for b in (s.sta_from, s.sta_to))
    breaks.update(section_steps(road))
    for point in road.alignment.vertical:
        half = (point.curve_length or 0) / 2
        breaks.update((point.sta - half, point.sta + half))
    knots = [start, *sorted(b for b in breaks if start + _TOLERANCE < b < end - _TOLERANCE), end]
    steps = section_steps(road)
    # Chỗ mặt cắt nhảy bậc: thêm điểm ngay trước đó. Ở cuối đoạn thì dừng ngay trước, vì từ đó đã là mặt cắt khác.
    before = [s - SEAM for s in steps if start + _TOLERANCE < s < end - _TOLERANCE]
    if any(abs(s - end) < SEAM for s in steps):
        knots[-1] = end - SEAM
    knots = sorted({*knots, *before})
    result = [start]
    for a, b in pairwise(knots):
        count = max(1, int(np.ceil((b - a) / step - 1e-9)))
        result += [a + (b - a) * i / count for i in range(1, count + 1)]
    return result


def bridge_meshes(infra: InfraModel, bridge_id: str, *, ground: Ground = None, step: float = 5.0) -> BridgeMeshes:
    """Lưới từng bộ phận cầu, dùng chung cho GLB và IFC."""
    bridge = next((s for s in infra.structures if s.id == bridge_id), None)
    if not isinstance(bridge, Bridge):
        raise KeyError(bridge_id)
    if step <= 0:
        raise BridgeBuildError("Bước lấy mẫu phải dương.")
    road = infra.road_view(bridge.alignment_id)
    warnings: list[str] = []

    total = sum(s.length for s in bridge.spans)
    if total > MAX_LENGTH:
        raise BridgeBuildError(f"Cầu dài {total:g} m, vượt giới hạn {MAX_LENGTH:g} m của bộ dựng.")
    if not bridge.spans:
        raise BridgeBuildError("Cầu chưa có nhịp nào.")
    if abs(total - (bridge.sta_to - bridge.sta_from)) > _TOLERANCE:
        raise BridgeBuildError(
            f"Tổng chiều dài nhịp {total:g} m lệch chiều dài cầu {bridge.sta_to - bridge.sta_from:g} m."
        )
    if any(s.deck_depth is None for s in bridge.spans):
        raise BridgeBuildError("Thiếu chiều dày bản mặt cầu (deck_depth) ở một nhịp.")

    piles = sum(p.rows * p.columns for part in (*bridge.piers, *bridge.abutments) if part.foundation and (p := part.foundation.piles))
    if piles > MAX_PILES:
        raise BridgeBuildError(f"Cầu có {piles} cọc, vượt giới hạn {MAX_PILES} của bộ dựng.")

    pieces: list[BridgePiece] = []

    start = bridge.sta_from
    for i, span in enumerate(bridge.spans):
        end = start + span.length
        try:
            cuts = [deck_points(road, s, span.deck_depth, span.shape) for s in _stations(road, start, end, step)]
        except ShapeError as exc:
            raise BridgeBuildError(f"Nhịp {i + 1}: {exc}") from exc
        pieces.append(BridgePiece("deck", i, sweep([c[:2] for c in cuts], [c[2] for c in cuts])))
        start = end

    if bridge.barrier:
        pieces += _barriers(road, bridge, step)

    solid_parts = (bridge.piers, bridge.abutments, bridge.approaches)
    if ground is None and any(solid_parts):
        warnings.append("Thiếu cao độ đất nền, chưa dựng trụ, mố và đoạn cầu dẫn.")
    elif ground is not None:
        for i, pier in enumerate(bridge.piers):
            if pier.footprint is None:
                warnings.append(f"Trụ tại lý trình {pier.sta:g} thiếu footprint, bỏ qua.")
                continue
            pieces += _support(road, ground, bridge, "pier", i)
        for i, abutment in enumerate(bridge.abutments):
            if abutment.length is None:
                warnings.append(f"Mố tại lý trình {abutment.sta:g} thiếu length, bỏ qua.")
                continue
            left, right = support_widths(road, bridge, abutment.sta)
            mesh = _column(road, ground, abutment.sta, abutment.length, depth_at(bridge, abutment.sta), left, right)
            pieces.append(BridgePiece("abutment", i, mesh))
            pieces += _support(road, ground, bridge, "abutment", i)
        for i, approach in enumerate(bridge.approaches):
            pieces.append(BridgePiece("approach", i, _approach(road, ground, approach.sta_from, approach.sta_to, step)))

    origin = corridor_origin(road)
    offset = mesh_origin(road)
    for piece in pieces:
        piece.mesh.vertices = piece.mesh.vertices - offset
    return BridgeMeshes(pieces=pieces, origin=origin, warnings=warnings)


def _support(road: RoadModel, ground: Ground, bridge: Bridge, kind: str, index: int) -> list[BridgePiece]:
    """Gộp các khối cùng loại (nhiều cột, nhiều cọc) của một trụ hoặc mố thành một bộ phận."""
    sta = (bridge.piers if kind == "pier" else bridge.abutments)[index].sta
    groups: dict[str, list[trimesh.Trimesh]] = {}
    for solid in support_solids(road, ground, bridge, kind, index):
        groups.setdefault(solid.part, []).append(_solid_mesh(road, sta, solid))
    return [
        BridgePiece(part if part in ("footing", "pile") else kind, index, trimesh.util.concatenate(meshes),
                    part="" if part in ("footing", "pile") else part, owner=kind if part in ("footing", "pile") else "")
        for part, meshes in groups.items()
    ]


def barrier_range(bridge: Bridge) -> tuple[float, float]:
    return (min([bridge.sta_from, *(a.sta_from for a in bridge.approaches)]),
            max([bridge.sta_to, *(a.sta_to for a in bridge.approaches)]))


def _barriers(road: RoadModel, bridge: Bridge, step: float) -> list[BridgePiece]:
    shape, (start, end) = bridge.barrier, barrier_range(bridge)
    result = []
    for index, side in enumerate(("left", "right")):
        meshes = [_prism([barrier_ring(road, s, side, shape.width, shape.height) for s in _stations(road, start, end, step)])]
        if rail := shape.rail:
            if rail.diameter >= min(shape.width, rail.height):
                raise BridgeBuildError("Ống lan can thép phải nhỏ hơn bề rộng gờ và chiều cao tay vịn.")
            half = rail.diameter / 2

            def middle(sta: float, up: float, side: str = side) -> np.ndarray:
                a, b, _, _ = barrier_ring(road, sta, side, shape.width, shape.height)
                return (np.array(a) + np.array(b)) / 2 + (0, 0, up)

            tube = []
            for sta in _stations(road, start, end, step):
                c, across = middle(sta, rail.height), _frame(road, sta)[2] * half
                up = np.array((0, 0, half))
                tube.append([tuple(c - across + up), tuple(c + across + up), tuple(c + across - up), tuple(c - across - up)])
            meshes.append(_prism(tube))
            count = max(1, int((end - start - rail.diameter) // rail.post_spacing))
            if count > MAX_POSTS:
                raise BridgeBuildError(f"Lan can có {count} cột mỗi bên, vượt giới hạn {MAX_POSTS}. Hãy tăng khoảng cách cột.")
            for k in range(count + 1):
                sta = start + half + (end - start - rail.diameter) * k / count
                _, forward, across = _frame(road, sta)
                low, high = middle(sta, 0), middle(sta, rail.height - half)
                corners = [forward * a * half + across * b * half for a, b in ((-1, -1), (-1, 1), (1, 1), (1, -1))]
                meshes.append(_extrude([tuple(high + c) for c in corners], [tuple(low + c) for c in corners]))
        result.append(BridgePiece("barrier", index, trimesh.util.concatenate(meshes)))
    return result


def build_bridge(infra: InfraModel, bridge_id: str, *, ground: Ground = None, step: float = 5.0) -> BridgeBuild:
    built = bridge_meshes(infra, bridge_id, ground=ground, step=step)
    scene = trimesh.Scene()
    scene.metadata["origin"] = built.origin
    parts: dict[str, int] = {}
    for name, color in _COLORS.items():
        items = [p.mesh for p in built.pieces if p.kind == name]
        if not items:
            continue
        mesh = trimesh.util.concatenate(items)
        mesh.visual.vertex_colors = color
        scene.add_geometry(mesh, geom_name=name, node_name=name)
        parts[name] = len({(p.owner, p.index) for p in built.pieces if p.kind == name})
    return BridgeBuild(glb=scene.export(file_type="glb"), origin=built.origin, parts=parts, warnings=built.warnings)
