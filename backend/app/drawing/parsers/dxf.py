"""Đọc tim tuyến DXF trong mặt phẳng XY, đơn vị mét."""

from cmath import exp
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from heapq import nlargest
from io import BytesIO
from itertools import pairwise
from math import atan, ceil, degrees, dist, floor, inf, isfinite, radians, remainder, sin, sqrt, tau
from pathlib import Path
from typing import Annotated, BinaryIO, Literal, TextIO

import ezdxf
import numpy as np
from app.drawing.geo import from_wgs84, in_vietnam, to_wgs84
from app.drawing.geometry import point_at, sample_stations
from app.drawing.models import Alignment, Arc, Horizontal, Line, Project, RoadModel, Source, Spiral
from app.drawing.parsers.tangent_fit import fit_tangent
from ezdxf import recover
from ezdxf.entities import Arc as DxfArc
from ezdxf.entities import DXFEntity, Ellipse, Insert, LWPolyline, Polyline
from ezdxf.entities import Line as DxfLine
from ezdxf.entities import Spline as DxfSpline
from ezdxf.math import BSpline, Vec2
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat
from pyproj.exceptions import ProjError
from scipy.optimize import least_squares
from scipy.spatial import cKDTree

_TOL = 0.01
# Tham số hình học của bộ đọc, giả định minh họa, chưa duyệt. Không phải ngưỡng tiêu chuẩn.
_SPIRAL_TOL = 0.05  # m, đường cong chuyển tiếp ước tính lệch nét quá mức này thì giữ nguyên dây cung
_MAX_CURVES = 200  # số nét SPLINE và ELLIPSE tối đa đọc trên một lớp
_EXACT = 0.002  # m, đường SPLINE lệch đường thẳng hoặc cung tròn chưa tới mức này thì coi là đúng dạng đó
_KINK_DEG = 0.1  # góc gãy nhỏ hơn thì không báo, tuyến vẫn bám nét
_TOO_LONG = 10_000  # m, các đoạn dài nhất cỡ này trở lên thì bản vẽ khai milimét không thể đang dùng mét
_MM_SIZE = 50_000  # bản vẽ khai milimét rộng từ mức này thì đúng là milimét, không phải khai nhầm
_LOOSE = 0.05  # phần nét không dùng dài hơn tỉ lệ này của tuyến thì phải để người dùng tự chọn
_NODES, _WEIGHTS = np.polynomial.legendre.leggauss(24)
_PLAN_ONLY = "DXF chỉ có bình đồ: chưa kiểm trắc dọc và mặt cắt"
DEFAULT_LAYER = "TIM_TUYEN"
_MAX_CANDIDATES = 20
_MAX_SEGMENTS = 100_000  # giới hạn thời gian dò trên bản vẽ lớn
_MAX_BLOCK_ENTITIES = 20_000  # tổng nét đọc trong khối, tránh khối lồng nhau phình ra vô hạn
_MAX_DEPTH = 8
_UNITS = {
    1: ("inch", 0.0254), 2: ("foot", 0.3048), 4: ("milimét", 0.001),
    5: ("xentimét", 0.01), 7: ("kilômét", 1000), 14: ("đêximét", 0.1),
}  # fmt: skip


@dataclass(frozen=True)
class _Segment:
    start: Vec2
    end: Vec2
    length: float
    turn: float = 0  # Radian có dấu, dương khi rẽ trái.
    curve: BSpline | None = None  # nét SPLINE hoặc ELLIPSE chưa đổi thành thẳng, cung (xem `_resolve`)

    @property
    def heading(self) -> float:
        return (self.end - self.start).angle - self.turn / 2

    def reverse(self) -> "_Segment":
        return _Segment(self.end, self.start, self.length, -self.turn, self.curve and self.curve.reverse())


def _measured(curve: BSpline) -> tuple[np.ndarray, np.ndarray]:
    """Tham số và chiều dài cộng dồn tương ứng, chia nhỏ từng nhịp nút."""
    knots = np.unique(np.asarray(curve.knots(), dtype=float))
    t = np.unique(np.concatenate([np.linspace(a, b, 17) for a, b in pairwise(knots)]))
    half = np.diff(t) / 2
    at = (t[:-1] + half)[:, None] + half[:, None] * np.array([-sqrt(0.6), 0, sqrt(0.6)])
    speed = np.array([Vec2(d[1]).magnitude for d in curve.derivatives(at.ravel(), 1)]).reshape(at.shape)
    return t, np.concatenate([[0], np.cumsum(half * (speed @ [5 / 9, 8 / 9, 5 / 9]))])


def _curve_segment(entity: DxfSpline | Ellipse) -> _Segment | None:
    if isinstance(entity, DxfSpline) and entity.closed:
        return None
    tool = entity.construction_tool()
    curve = tool if isinstance(tool, BSpline) else BSpline.from_ellipse(tool)
    knots, p = curve.knots(), curve.order - 1
    if knots[p] - knots[0] > 1e-9 * curve.max_t or knots[-1] - knots[-1 - p] > 1e-9 * curve.max_t:
        raise ValueError  # hai đầu không kẹp: đường cong thật ngắn hơn khoảng 0 tới max_t
    start, end = Vec2(curve.point(0)), Vec2(curve.point(curve.max_t))
    length = float(_measured(curve)[1][-1])
    if not isfinite(length):
        raise ValueError
    # Nét khép kín không thể là tim tuyến.
    return _Segment(start, end, length, 0, curve) if start.distance(end) > _TOL else None


def _spread(vertices: list[tuple[Vec2, float]]) -> list[tuple[Vec2, float]]:
    """Bỏ các đỉnh gần như trùng đỉnh trước, vì ba đầu mút sát nhau bị hiểu là chỗ rẽ nhánh. Giữ đúng hai đầu nét."""
    out: list[tuple[Vec2, float]] = []
    for point, bulge in vertices:
        if out and out[-1][0].distance(point) <= _TOL and abs(out[-1][1]) <= 1:
            out[-1] = (point if len(out) > 1 else out[-1][0], bulge)
        else:
            out.append((point, bulge))
    return out


def _entity_segments(entity: DXFEntity) -> Iterator[_Segment]:
    if isinstance(entity, DxfLine):
        a, b = Vec2(entity.dxf.start), Vec2(entity.dxf.end)
        yield _Segment(a, b, a.distance(b))
    elif isinstance(entity, DxfArc):
        sweep = radians((entity.dxf.end_angle - entity.dxf.start_angle) % 360)
        sign = -1 if entity.dxf.extrusion.z < 0 else 1
        yield _Segment(
            Vec2(entity.start_point), Vec2(entity.end_point), entity.dxf.radius * sweep, sign * sweep
        )
    elif isinstance(entity, (LWPolyline, Polyline)):
        if isinstance(entity, LWPolyline):
            points = entity.vertices_in_wcs()
            bulges = (v[0] for v in entity.get_points("b"))
        else:
            if not (entity.is_2d_polyline or entity.is_3d_polyline):
                return
            # Cờ 16 là đỉnh khung điều khiển của đường làm trơn (PEDIT), không nằm trên nét.
            drawn = [(p, v) for p, v in zip(entity.points_in_wcs(), entity.vertices) if not v.dxf.flags & 16]
            points = [p for p, _ in drawn]
            bulges = (v.dxf.bulge for _, v in drawn)
        vertices = _spread([(Vec2(p), bulge) for p, bulge in zip(points, bulges)])
        if entity.is_closed and vertices:
            vertices.append(vertices[0])
        sign = -1 if entity.dxf.extrusion.z < 0 else 1
        for (a, bulge), (b, _) in pairwise(vertices):
            chord = a.distance(b)
            if not chord:
                continue
            turn = sign * 4 * atan(bulge)
            radius = chord * (1 + bulge**2) / (4 * abs(bulge)) if bulge else 0
            yield _Segment(a, b, radius * abs(turn) if bulge else chord, turn)


@dataclass
class _Layer:
    name: str
    direct: list[_Segment] = field(default_factory=list)
    inside: list[_Segment] = field(default_factory=list)  # nét nằm trong khối
    tol: float = _TOL  # khoảng hở lớn nhất vẫn coi là nối nhau, theo đơn vị của tọa độ đang giữ

    def lines(self) -> list[_Segment]:
        """Nét dùng khi người dùng không chỉ rõ cụm: ưu tiên nét vẽ trực tiếp, không trộn với ký hiệu trong khối.

        Nét SPLINE rời khỏi tuyến không làm hỏng tuyến đã nối liền bằng các nét còn lại.
        """
        for segments in sorted((self.direct, self.inside), key=lambda s: not _plain(s)):
            plain = _plain(segments)
            if len(plain) < len(segments) and not _continuous(segments, self.tol) and _continuous(plain, self.tol):
                # Nét cong nối vào đầu tuyến là một phần của tuyến, không phải nét rời.
                whole = next(g for g in _groups(segments, self.tol) if any(s is plain[0] for s in g))
                return whole if _continuous(whole, self.tol) else plain
            if segments:
                return segments
        return []

    def groups(self) -> "list[list[_Segment]]":
        """Các cụm nét liền; cụm vẽ trực tiếp đứng trước để số thứ tự đã lưu của dự án cũ không đổi.

        Cụm có nét SPLINE, rồi cụm nối cả nét trong khối với nét ngoài khối đứng sau cùng, cũng vì lý do đó.
        """
        both = [[s for s in part if isfinite(s.length) and s.length > 0] for part in (self.direct, self.inside)]
        plain = [group for segments in both for group in _groups(_plain(segments), self.tol)]
        curved = [
            group
            for segments in both
            if any(s.curve for s in segments)
            for group in _groups(segments, self.tol)
            if any(s.curve for s in group)
        ]
        mixed = []
        if all(both):
            direct = {id(s) for s in both[0]}
            mixed = [g for g in _groups([*both[0], *both[1]], self.tol) if 0 < sum(id(s) in direct for s in g) < len(g)]
        return plain + curved + mixed

    def unused(self, chain: list[_Segment]) -> list[_Segment]:
        used = {id(s) for s in chain}
        return [s for s in [*self.direct, *self.inside] if id(s) not in used and isfinite(s.length) and s.length > 0]

    def clear(self) -> bool:
        """Lớp chỉ có một tuyến rõ ràng: phần còn lại chỉ là ký hiệu nhỏ, không nối vào hai đầu tuyến."""
        try:
            lines = self.lines()
            chain = _chain(lines, self.tol)
        except ValueError:
            return False
        rest, ends = self.unused(lines), (chain[0].start, chain[-1].end)
        if any(p.distance(e) <= self.tol for s in rest for p in (s.start, s.end) for e in ends):
            return False
        longest = max((sum(s.length for s in g) for g in _groups(rest, self.tol)), default=0.0)
        return longest <= _LOOSE * sum(s.length for s in chain)


def _plain(segments: list[_Segment]) -> list[_Segment]:
    return [s for s in segments if not s.curve]


def _continuous(segments: list[_Segment], tol: float = _TOL) -> bool:
    try:
        return bool(_chain(segments, tol))
    except ValueError:
        return False


@dataclass
class _Drawing:
    layers: dict[str, _Layer]
    skipped: int = 0  # khối chưa đọc hết
    external: int = 0  # bản vẽ tham chiếu ngoài, nét không có trong tệp
    notes: list[str] = field(default_factory=list)  # nét cong không đọc

    def segments(self) -> Iterator[_Segment]:
        for layer in self.layers.values():
            yield from layer.direct
            yield from layer.inside

    def apply(self, frame: "_Frame") -> None:
        for layer in self.layers.values():
            layer.direct, layer.inside = frame.apply(layer.direct), frame.apply(layer.inside)
            layer.tol = frame.tol

    def missing(self) -> list[str]:
        """Phần của bản vẽ không đọc được, có thể chứa tim tuyến."""
        notes = []
        if self.skipped:
            notes.append(
                f"Bỏ qua {self.skipped} khối (block) vì quá nhiều nét hoặc bị lỗi. Nếu tim tuyến thiếu đoạn hoặc không "
                "thấy trong danh sách, hãy phá khối chứa nó (EXPLODE) rồi lưu lại."
            )
        if self.external:
            notes.append(
                f"Bản vẽ tham chiếu {self.external} tệp ngoài (XREF), nét trong đó không có ở đây. "
                "Nếu tim tuyến nằm trong tệp đó, hãy tải chính tệp đó."
            )
        return notes


def _block_entities(insert: Insert, room: int) -> tuple[list[tuple[str, DXFEntity]] | None, int]:
    """Nét trong khối đã đưa về tọa độ bản vẽ, kèm tên lớp, và số bước đã đọc.

    Trả None thay cho nét khi khối quá lớn hoặc lồng quá sâu.
    """
    out: list[tuple[str, DXFEntity]] = []
    stack = [(insert, 1)]
    seen = 0
    while stack:
        parent, depth = stack.pop()
        if depth > _MAX_DEPTH or parent.mcount > room:
            return None, seen
        copies = parent.multi_insert() if parent.mcount > 1 else (parent,)
        for copy in copies:
            seen += 1
            if seen > room:
                return None, seen
            for entity in copy.virtual_entities():
                seen += 1
                if seen > room:
                    return None, seen
                if entity.dxf.layer == "0":  # nét ở lớp 0 trong khối mang lớp của khối
                    entity.dxf.layer = parent.dxf.layer
                if isinstance(entity, Insert):
                    stack.append((entity, depth + 1))
                else:
                    out.append((entity.dxf.layer, entity))
    return out, seen


def _read(doc: ezdxf.document.Drawing, limit: float = inf) -> _Drawing:
    """Gom nét theo lớp. Khối ít lần chèn đọc trước, vì tim tuyến không phải ký hiệu lặp lại."""
    drawing = _Drawing({})
    curves: dict[str, list[tuple[bool, DxfSpline | Ellipse]]] = defaultdict(list)  # kèm: nét vẽ trực tiếp hay trong khối
    inserts: list[Insert] = []
    total = 0

    def layer(name: str) -> _Layer:
        return drawing.layers.setdefault(name.casefold(), _Layer(name))

    for entity in doc.modelspace():
        if isinstance(entity, Insert):
            inserts.append(entity)
            continue
        if isinstance(entity, (DxfSpline, Ellipse)):
            curves[entity.dxf.layer].append((True, entity))
            continue
        for segment in _entity_segments(entity):
            total += 1
            if total > limit:
                raise _TooLarge
            layer(entity.dxf.layer).direct.append(segment)
    uses = Counter(i.dxf.name.casefold() for i in inserts)
    room, too_big = _MAX_BLOCK_ENTITIES, set()
    for insert in sorted(inserts, key=lambda i: uses[i.dxf.name.casefold()]):
        block = insert.block()
        if block is not None and block.block.dxf.flags & 4:
            drawing.external += 1
            continue
        name = insert.dxf.name.casefold()
        found = None
        if room > 0 and name not in too_big:
            try:
                found, seen = _block_entities(insert, room)
                lines = [(on, list(_entity_segments(entity))) for on, entity in found or ()]
                bent = [(on, entity) for on, entity in found or () if isinstance(entity, (DxfSpline, Ellipse))]
            except (ezdxf.DXFError, ArithmeticError, ValueError, TypeError):
                found, seen = None, 1
            # Khối quá lớn chỉ thử một lần và vẫn tính một phần công, để tệp cố ý phình to không làm treo máy.
            room -= seen if found is not None else min(seen, _MAX_BLOCK_ENTITIES // 20)
        if found is None:
            too_big.add(name)
            drawing.skipped += 1
            continue
        for on, segments in lines:
            if segments:
                layer(on).inside.extend(segments)
        for on, entity in bent:
            curves[on].append((False, entity))
    for name, entities in curves.items():
        if len(entities) > _MAX_CURVES:  # đường đồng mức, cây xanh: đọc hết thì rất chậm mà không phải tim tuyến
            drawing.notes.append(
                f"Lớp {name} có {len(entities)} nét SPLINE hoặc ELLIPSE nên không đọc các nét đó. "
                "Nếu tim tuyến nằm trong lớp này, hãy chuyển nó sang lớp riêng."
            )
            continue
        broken = 0
        for direct, entity in entities:
            try:
                segment = _curve_segment(entity)
            except (ezdxf.DXFError, ArithmeticError, ValueError, TypeError, IndexError):
                broken += 1
                continue
            if segment:
                on = layer(name)
                (on.direct if direct else on.inside).append(segment)
        if broken:
            drawing.notes.append(f"Lớp {name} có {broken} nét SPLINE hoặc ELLIPSE bị lỗi hoặc thuộc dạng chưa hỗ trợ, không đọc được.")
    return drawing


def _chain(parts: list[_Segment], tol: float = _TOL) -> list[_Segment]:
    """Nối các nét thành một chuỗi, đi theo chiều mà phần lớn chiều dài đã được vẽ."""
    # Đầu mút 2*i và 2*i+1 thuộc cùng đoạn. Tìm cả các ô kề biên dung sai.
    grid = defaultdict(list)
    links = {}
    error = "Tim tuyến DXF phải là một chuỗi liên tục, không phân nhánh hoặc khép kín."
    for i, part in enumerate(parts):
        if not isfinite(part.length) or part.length <= 0 or not isfinite(part.turn):
            raise ValueError("Chiều dài đoạn tim tuyến DXF không hợp lệ.")
        for j, p in enumerate((part.start, part.end)):
            idx = 2 * i + j
            x, y = floor(p.x / tol), floor(p.y / tol)
            for u in range(x - 1, x + 2):
                for v in range(y - 1, y + 2):
                    for other, q in grid.get((u, v), ()):
                        if other // 2 != i and p.distance(q) <= tol:
                            if idx in links or other in links:
                                raise ValueError(error)
                            links[idx], links[other] = other, idx
            grid[x, y].append((idx, p))
    free = [i for i in range(2 * len(parts)) if i not in links]
    if len(free) != 2:
        raise ValueError(error)
    idx = free[0]
    ordered = []
    while True:
        part = parts[idx // 2]
        ordered.append(part.reverse() if idx % 2 else part)
        if (idx ^ 1) not in links:
            break
        idx = links[idx ^ 1]
    if len(ordered) != len(parts):
        raise ValueError(error)
    kept = {id(p) for p in parts}
    against = sum(p.length for p in ordered if id(p) not in kept)
    if against > sum(p.length for p in ordered) / 2 * (1 + 1e-9):
        ordered = [p.reverse() for p in reversed(ordered)]
    return ordered


# Nửa số ô lân cận có thể chứa điểm trong dung sai; nửa kia được xét từ phía ô bên kia.
_NEAR = [(u, v) for u in range(3) for v in range(-2, 3) if (u, v) > (0, 0)]


def _touch(a: set[tuple[float, float]], b: set[tuple[float, float]], tol: float) -> bool:
    """Có hai điểm của a và b cách nhau không quá dung sai. Ô dày dùng cây k-d để không so từng cặp."""
    if len(a) * len(b) <= 64:
        return any(dist(p, q) <= tol for p in a for q in b)
    distance, _ = cKDTree(list(a)).query(list(b), distance_upper_bound=tol * 1.001)
    return bool(distance.min() <= tol)


def _groups(parts: list[_Segment], tol: float = _TOL) -> list[list[_Segment]]:
    """Tách nét trên một lớp thành các cụm nối nhau, cụm dài nhất đứng trước."""
    parent = list(range(len(parts)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # Ô có đường chéo bằng dung sai: hai điểm cùng ô luôn nối nhau, chỉ cần một phép nối mỗi điểm.
    size = tol / sqrt(2)
    grid: dict[tuple[int, int], tuple[int, set[tuple[float, float]]]] = {}
    for i, part in enumerate(parts):
        for p in (part.start, part.end):
            first, points = grid.setdefault((floor(p.x / size), floor(p.y / size)), (i, set()))
            points.add((p.x, p.y))
            parent[root(i)] = root(first)
    for (x, y), (i, points) in grid.items():
        for u, v in _NEAR:
            near = grid.get((x + u, y + v))
            if near and root(i) != root(near[0]) and _touch(points, near[1], tol):
                parent[root(i)] = root(near[0])
    groups = defaultdict(list)
    for i, part in enumerate(parts):
        groups[root(i)].append(part)
    # Sắp xếp ổn định: cùng tệp luôn ra cùng thứ tự, để lựa chọn của người dùng trỏ đúng cụm.
    return sorted(groups.values(), key=lambda g: -sum(p.length for p in g))


def _outline(chain: list[_Segment]) -> list[Vec2]:
    """Điểm để vẽ xem trước; cung chia nhỏ mỗi 5 độ."""
    points = [chain[0].start]
    for part in chain:
        if part.turn:
            steps = ceil(abs(degrees(part.turn)) / 5)
            radius = part.length / part.turn
            for n in range(1, steps):
                half = part.turn * n / steps / 2
                points.append(part.start + Vec2.from_angle(part.heading + half, 2 * radius * sin(half)))
        elif part.curve:
            points += [Vec2(p) for p in part.curve.points(np.linspace(0, part.curve.max_t, 42)[1:-1])]
        points.append(part.end)
    step = ceil(len(points) / 400)
    return [*points[:-1:step], points[-1]]


class DxfCandidate(BaseModel):
    """Một nét liền có thể là tim tuyến. `part` là thứ tự cụm trên lớp, dài nhất là 1."""

    layer: str
    part: int
    length_m: float
    segments: int
    arcs: int
    line: list[tuple[float, float]] | None  # kinh, vĩ độ; None khi tọa độ không khớp hệ dự án
    # Hình nét tính từ điểm đầu, theo đơn vị bản vẽ (IFC, LandXML: mét). Chỉ có khi không nét nào khớp hệ dự án, để người dùng tự đặt lên bản đồ.
    shape: list[tuple[float, float]] | None = None


type _LonLat = tuple[Annotated[FiniteFloat, Field(ge=-180, le=180)], Annotated[FiniteFloat, Field(ge=-90, le=90)]]


class DxfPlacement(BaseModel):
    """Chỗ đặt bản vẽ dùng tọa độ cục bộ, do người dùng chọn. Chỉ xoay và tịnh tiến, không co giãn theo hai điểm."""

    model_config = ConfigDict(extra="forbid")

    start: _LonLat  # điểm đầu nét, kinh và vĩ độ WGS84
    toward: _LonLat  # điểm chỉ hướng về cuối nét
    unit_m: Literal[1, 0.1, 0.01, 0.001] = 1  # một đơn vị bản vẽ dài bao nhiêu mét
    swap_axes: bool = False  # bản vẽ ghi X là hướng Bắc nên hình bị lật so với thực địa


class DxfPlan(BaseModel):
    default_layer: bool  # có lớp TIM_TUYEN đọc được, dùng ngay không cần chọn
    candidates: list[DxfCandidate]
    warnings: list[str]


def road_candidate(model: RoadModel, name: str, part: int) -> DxfCandidate:
    """Tóm tắt một tuyến đọc được từ IFC hoặc LandXML để người dùng đối chiếu trên bản đồ."""
    elements = model.alignment.horizontal
    length = sum(e.length for e in elements)
    stations = sample_stations(model, max(5, length / 200))
    try:
        line = [to_wgs84(model.project.crs, point_at(model, s)) for s in stations[:: ceil(len(stations) / 400)]]
    except (ValueError, ProjError):
        line = []
    seen = line and all(isfinite(x) and isfinite(y) and in_vietnam(x, y) for x, y in line)
    # Hình để tự đặt phải tới đúng điểm cuối, vì khoảng cách hai đầu là thứ người dùng đối chiếu.
    drawn = [] if seen else [point_at(model, s) for s in [*stations[: -1 : ceil(len(stations) / 400)], stations[-1]]]
    return DxfCandidate(
        layer=name,
        part=part,
        length_m=length,
        segments=sum(e.length > 0 for e in elements),
        arcs=sum(isinstance(e, Arc) for e in elements),
        line=line if seen else None,
        shape=[(x - drawn[0][0], y - drawn[0][1]) for x, y in drawn] or None,
    )


def settle_routes(plan: DxfPlan, project: Project) -> DxfPlan:
    """Chỉ giữ hình nét để tự đặt khi không tuyến nào trong tệp khớp hệ dự án, giống bản vẽ DXF."""
    if not plan.candidates:
        return plan
    if not project.crs or any(c.line for c in plan.candidates):
        for candidate in plan.candidates:
            candidate.shape = None
        return plan
    plan.warnings.append(
        f"Tọa độ trong tệp không khớp hệ {project.crs}, có thể là tọa độ cục bộ. Chọn tuyến rồi đặt lên bản đồ. "
        "Nếu tệp có tọa độ thật, hãy kiểm tra lại hệ tọa độ của dự án."
    )
    return plan


class _TooLarge(Exception):
    pass


def _open(source: bytes) -> tuple[ezdxf.document.Drawing, list[str]]:
    """Bản vẽ và cảnh báo về các nét cong mà bộ đọc đã phải xóa vì hỏng."""
    doc, auditor = recover.read(BytesIO(source))
    if auditor.has_errors:
        raise ValueError
    removed = sum(fix.message.startswith(("Removed SPLINE", "Removed ELLIPSE")) for fix in auditor.fixes)
    note = f"Tệp có {removed} nét SPLINE hoặc ELLIPSE bị lỗi, đã bỏ qua. Hãy đối chiếu tim tuyến với bản vẽ."
    return doc, [note] if removed else []


def _lonlat(crs: str, points: list[Vec2]) -> list[tuple[float, float]] | None:
    """Kinh, vĩ độ của các điểm; None khi có điểm nằm ngoài vùng hợp lý của hệ tọa độ dự án."""
    try:
        line = [to_wgs84(crs, (p.x, p.y)) for p in points]
    except (ValueError, ProjError):
        return None
    return line if all(isfinite(x) and isfinite(y) and in_vietnam(x, y) for x, y in line) else None


def _swap(p: Vec2) -> Vec2:
    return Vec2(p.y, p.x)


def _moved(s: _Segment, move: Callable[[Vec2], Vec2], scale: float, sign: int = 1) -> _Segment:
    """Nét sau phép đồng dạng `move`."""
    curve = s.curve and BSpline(
        [move(Vec2(p)) for p in s.curve.control_points], s.curve.order, s.curve.knots(), s.curve.weights() or None
    )
    return _Segment(move(s.start), move(s.end), s.length * scale, sign * s.turn, curve)


@dataclass(frozen=True)
class _Frame:
    """Cách đưa tọa độ bản vẽ về mét theo trục Đông, Bắc."""

    scale: float = 1
    swapped: bool = False
    tol: float = _TOL
    local: bool = False  # biết chắc tọa độ không phải mét của hệ dự án, dù số có rơi vào Việt Nam

    def apply(self, segments: list[_Segment]) -> list[_Segment]:
        k, sign = self.scale, -1 if self.swapped else 1  # đổi chỗ hai trục là phép lật nên chiều rẽ cũng đảo
        if k == 1 and not self.swapped:
            return segments

        def move(p: Vec2) -> Vec2:
            return (_swap(p) if self.swapped else p) * k

        return [_moved(s, move, k, sign) for s in segments]


def _frame(units: int, crs: str, segments: Iterable[_Segment]) -> tuple[_Frame, list[str]]:
    """Khung tọa độ của cả bản vẽ, khác mặc định chỉ khi có đổi mới khớp hệ dự án.

    Đơn vị khai trong tệp hay sai (AutoCAD tự ghi milimét cho bản vẽ bằng mét), nên tọa độ mới là căn cứ.
    """
    name, declared = _UNITS.get(units, ("", 1))
    longest = nlargest(200, (s for s in segments if isfinite(s.length)), key=lambda s: s.length)
    spots = [p for s in longest for p in (s.start, s.end)]
    size = max((max(v) - min(v) for v in zip(*((p.x, p.y) for p in spots))), default=0.0)
    # Bản vẽ khai milimét có thể mang số trùng ngẫu nhiên với tọa độ thật, khi đó tuyến 1 km thành 1.000 km.
    huge = units == 4 and bool(longest) and longest[len(longest) // 2].length > _TOO_LONG
    scales = [*([] if huge else [("mét", 1)]), *([(name, declared)] if name else []), ("milimét", 0.001)]
    for swapped in (False, True):
        for unit, k in scales:
            frame = _Frame(k, swapped)
            if not crs or not any(_lonlat(crs, [s.start, s.end]) for s in frame.apply(longest)):
                continue
            notes = []
            if swapped:
                notes.append(
                    "Bản vẽ ghi X là hướng Bắc, Y là hướng Đông: đã đổi chỗ hai trục vì chỉ khi đó mới khớp hệ dự án. "
                    "Hãy đối chiếu vị trí và chiều rẽ của tuyến trên bản đồ."
                )
            if k != 1:
                notes.append(
                    f"Bản vẽ dùng {unit}: đã đổi tọa độ sang mét vì chỉ khi đó mới khớp hệ dự án. "
                    "Hãy đối chiếu chiều dài tuyến."
                )
            elif name:
                notes.append(
                    f"Tệp khai báo đơn vị {name} nhưng tọa độ khớp hệ dự án khi đọc là mét, nên giữ nguyên là mét."
                )
            return frame, notes
    note = f"Tệp khai báo đơn vị {name}, hệ thống đọc tọa độ như mét. Hãy kiểm tra chiều dài tuyến."
    # Tọa độ cục bộ bằng milimét: nét hở dưới 1 mm vẫn là nối nhau.
    return _Frame(tol=1.0 if units == 4 and size >= _MM_SIZE else _TOL, local=huge), [note] if name else []


def _place_warning(project: Project, points: list[Vec2]) -> list[str]:
    """Cảnh báo khi tuyến nằm ngoài vùng hợp lý của hệ dự án, sau khi đã thử đổi đơn vị và đổi trục."""
    if not project.crs or _lonlat(project.crs, points):
        return []
    p = points[0]
    hint = "Hãy kiểm tra đơn vị bản vẽ (cần mét), gốc tọa độ và hệ tọa độ dự án."
    where = f"Tọa độ bản vẽ (X={p.x:.0f}, Y={p.y:.0f}) nằm ngoài vùng hợp lý của hệ {project.crs}"
    return [f"{where}; chiều dài và vị trí tuyến có thể sai. {hint}"]


def _mover(origin: Vec2, end: Vec2, crs: str, place: DxfPlacement) -> tuple[Callable[[Vec2], Vec2], float, str]:
    """Phép đưa tọa độ cục bộ về hệ dự án, góc xoay (rad), và số liệu để người dùng tự đối chiếu."""
    if not crs:
        raise ValueError("Dự án chưa có hệ tọa độ nên không đặt được bản vẽ lên bản đồ.")
    if not in_vietnam(*place.start) or not in_vietnam(*place.toward):
        raise ValueError("Điểm chọn nằm ngoài vùng hỗ trợ (khung bao Việt Nam).")
    start, toward = (Vec2(from_wgs84(crs, p)) for p in (place.start, place.toward))
    chord = end - origin
    drawn, picked = chord.magnitude * place.unit_m, start.distance(toward)
    if min(drawn, picked) < 1:
        raise ValueError("Hai đầu nét hoặc hai điểm trên bản đồ gần trùng nhau nên không xác định được hướng đặt.")
    turn = (toward - start).angle - chord.angle

    def move(p: Vec2) -> Vec2:
        return start + ((p - origin) * place.unit_m).rotate(turn)

    note = (
        f"Bản vẽ dùng tọa độ cục bộ, vị trí và hướng do người dùng chọn trên bản đồ, một đơn vị bản vẽ là "
        f"{place.unit_m:g} m. Hai điểm chọn cách nhau {picked:.2f} m, hai đầu nét trên bản vẽ cách nhau {drawn:.2f} m, "
        f"chênh {(picked - drawn) / drawn * 100:+.2f}%. Tuyến giữ đúng chiều dài bản vẽ, không co giãn theo hai điểm."
        + (" Người dùng đã lật hình vì bản vẽ ghi X là hướng Bắc." if place.swap_axes else "")
    )
    return move, turn, note


def _placed(chain: list[_Segment], crs: str, place: DxfPlacement) -> tuple[list[_Segment], str]:
    """Đưa nét có tọa độ cục bộ về hệ dự án."""
    chain = _Frame(1, place.swap_axes).apply(chain)
    move, _, note = _mover(chain[0].start, chain[-1].end, crs, place)
    return [_moved(s, move, place.unit_m) for s in chain], note


def place_road(model: RoadModel, place: DxfPlacement) -> RoadModel:
    """Đặt tuyến đọc từ IFC hoặc LandXML theo hai điểm trên bản đồ. Lý trình, bán kính và cao độ giữ nguyên."""
    if place.unit_m != 1 or place.swap_axes:
        raise ValueError("Tệp IFC và LandXML đã ghi đơn vị và thứ tự tọa độ, không đổi đơn vị hay lật hình được.")
    elements = model.alignment.horizontal
    first, last = elements[0].sta_start, elements[-1].sta_start + elements[-1].length
    move, turn, note = _mover(Vec2(point_at(model, first)), Vec2(point_at(model, last)), model.project.crs, place)
    # Chỉ Line giữ gốc và phương vị, cung và chuyển tiếp nối tiếp từ yếu tố trước.
    moved = []
    for e in elements:
        if isinstance(e, Line):
            p = move(Vec2(e.start))
            e = e.model_copy(update={"start": (p.x, p.y), "bearing_deg": (e.bearing_deg - degrees(turn)) % 360})
        moved.append(e)
    model.alignment.horizontal = moved
    model.source.warnings += [note, "Cao độ giữ nguyên như trong tệp. Nếu là cao độ giả định, hãy đối chiếu với mặt đất."]
    return model


def read_dxf_plan(data: bytes, project: Project) -> DxfPlan:
    """Liệt kê các nét liền trên mọi lớp để người dùng chọn tim tuyến. Không tự kết luận nét nào là tim."""
    try:
        doc, damaged = _open(data)
        drawing = _read(doc, _MAX_SEGMENTS)
    except _TooLarge:
        raise ValueError(
            f"Bản vẽ có hơn {_MAX_SEGMENTS} đoạn nét. Hãy lưu riêng lớp tim tuyến rồi tải lại."
        ) from None
    except Exception as exc:
        raise ValueError("Không đọc được DXF, hãy kiểm tra tệp và số liệu.") from exc
    frame, units = _frame(doc.units, project.crs, drawing.segments())
    drawing.apply(frame)
    warnings = [*units, *damaged, *drawing.notes]
    found: list[tuple[float, DxfCandidate, list[_Segment]]] = []
    ready = False
    for layer in drawing.layers.values():
        groups = layer.groups()
        # Nét đã nằm trong một tuyến dài hơn (có SPLINE, hoặc nối cả trong và ngoài khối) thì không liệt kê riêng nữa.
        joined: dict[int, int] = {}
        for group in groups:
            if len(group) > 1 and any(len(group) > joined.get(id(s), 1) for s in group) and _continuous(group, layer.tol):
                joined |= {id(s): max(len(group), joined.get(id(s), 0)) for s in group}
        for n, group in enumerate(groups, start=1):
            if joined.get(id(group[0]), 0) > len(group):
                continue
            try:
                chain = _chain(group, layer.tol)
            except ValueError:
                continue  # phân nhánh hoặc khép kín, không thể là tim tuyến
            length = sum(s.length for s in chain)
            arcs = sum(bool(s.turn) for s in chain)
            found.append(
                (
                    length,
                    DxfCandidate(
                        layer=layer.name, part=n, length_m=length, segments=len(chain), arcs=arcs, line=None
                    ),
                    chain,
                )
            )
    if main := drawing.layers.get(DEFAULT_LAYER.casefold()):
        ready = main.clear()
        if stuck := sum(not _continuous(g, main.tol) for g in _groups([*main.direct, *main.inside], main.tol)):
            warnings.append(
                f"Lớp {main.name} có {stuck} cụm nét phân nhánh, chồng nhau hoặc khép kín nên có thể thiếu trong danh sách."
            )
    found.sort(key=lambda f: -f[0])
    if len(found) > _MAX_CANDIDATES:
        warnings.append(f"Có {len(found)} nét liền, chỉ liệt kê {_MAX_CANDIDATES} nét dài nhất.")
    warnings += drawing.missing()
    outlines = [(candidate, _outline(chain)) for _, candidate, chain in found[:_MAX_CANDIDATES]]
    for candidate, points in outlines:
        candidate.line = None if frame.local else _lonlat(project.crs, points)
    # Có nét khớp dự án thì bản vẽ đã có vị trí thật, nét lạc ở gốc tọa độ không phải thứ cần đặt.
    if project.crs and outlines and not any(candidate.line for candidate, _ in outlines):
        for candidate, points in outlines:
            candidate.shape = [(p.x - points[0].x, p.y - points[0].y) for p in points]
        p = outlines[0][1][0]
        warnings = [w for w in warnings if w not in units] + [
            (
                f"Tọa độ bản vẽ (X={p.x:.0f}, Y={p.y:.0f}) không khớp hệ {project.crs}, có thể là tọa độ cục bộ. Chọn tim "
                "tuyến rồi đặt lên bản đồ. Nếu bản vẽ có tọa độ thật, hãy kiểm tra lại hệ tọa độ của dự án."
            )
        ]
    elif found:  # nét phụ ở gốc bản vẽ là chuyện thường và đã báo ở từng dòng, chỉ xét nét dài nhất
        warnings.extend(_place_warning(project, _outline(found[0][2])))
    return DxfPlan(
        default_layer=ready, candidates=[c for _, c, _ in found[:_MAX_CANDIDATES]], warnings=warnings
    )


def _resolve(chain: list[_Segment], warnings: list[str]) -> list[_Segment]:
    """Đổi nét SPLINE, ELLIPSE thành đoạn thẳng, cung tròn hoặc dây cung của đường cong chuyển tiếp. Tọa độ bằng mét."""
    simple = [_simple(s) if s.curve else s for s in chain]
    out: list[_Segment] = []
    sta = 0.0
    for i, part in enumerate(simple):
        if not part.curve:
            out.append(part)
            sta += part.length
            continue
        before, after = simple[i - 1] if i else None, simple[i + 1] if i + 1 < len(simple) else None
        out += _transition(part, before, after) or _whole_curve(part, before, sta, warnings) or _pieces(part, sta, warnings)
        sta += part.length
    return out


def _along(part: _Segment, count: int) -> tuple[np.ndarray, np.ndarray]:
    """`count` + 1 điểm cách đều theo chiều dài, và hướng tiếp tuyến ở hai đầu."""
    t, total = _measured(part.curve)
    rows = part.curve.derivatives(np.interp(np.linspace(0, total[-1], count + 1), total, t), 1)
    rows = [[Vec2(v) for v in row] for row in rows]
    return np.array([tuple(p) for p, _ in rows]), np.array([rows[0][1].angle, rows[-1][1].angle])


def _simple(part: _Segment) -> _Segment:
    """Đoạn thẳng hoặc cung tròn nếu nét đúng là dạng đó, nếu không thì trả lại nguyên nét."""
    points, _ = _along(part, 64)
    a, b = points[0], points[-1]
    chord = b - a
    size = float(np.hypot(*chord))
    off = ((points - a) @ [-chord[1], chord[0]]) / size
    if np.abs(off).max() <= _EXACT:
        return _Segment(part.start, part.end, size)
    rise = float(off[32])  # độ vồng ở giữa, dương khi cung nằm bên trái dây
    if not rise:
        return part
    radius = (size**2 / 4 + rise**2) / (2 * abs(rise))
    normal = np.array([-chord[1], chord[0]]) / size
    center = points[32] - normal * radius * np.sign(rise)
    if np.abs(np.hypot(*(points - center).T) - radius).max() > _EXACT:
        return part
    return _Segment(part.start, part.end, part.length, -float(np.sign(rise)) * part.length / radius)


def _transition(part: _Segment, before: _Segment | None, after: _Segment | None) -> list[_Segment] | None:
    """Dây cung của clothoid nối đường thẳng với đúng một cung kề, nếu nét bám clothoid đó trong dung sai."""
    arcs = [s for s in (before, after) if s and s.turn]
    if len(arcs) != 1:
        return None
    count = max(3, ceil(part.length / 2))
    points, (angle, _) = _along(part, count)
    angle = _heading_after(before, angle)
    step, bend = part.length / count, arcs[0].turn / arcs[0].length
    k, rate = (bend, -bend / part.length) if arcs[0] is before else (0.0, bend / part.length)
    _, _, chords = _spiral_chords(_xy(part.start), angle, k, rate, step, count)
    drawn = [_xy(c.end) for c in chords]
    if max(abs(p - complex(*q)) for p, q in zip(drawn, points[1:], strict=True)) > _SPIRAL_TOL / 2:
        return None
    return chords


def _heading_after(before: _Segment | None, angle: float) -> float:
    """Hướng cuối của nét trước. SPLINE vẽ qua các điểm thường sai hướng ở đầu mút, nét thẳng và cung thì không."""
    if before is None or before.curve:
        return angle
    known = before.heading + before.turn
    return known if abs(remainder(known - angle, tau)) < radians(2) else angle


def _spiral_chords(
    at: complex, angle: float, k: float, rate: float, step: float, count: int
) -> tuple[complex, float, list[_Segment]]:
    chords = []
    for _ in range(count):
        ahead, angle = _advance(at, angle, k, rate, step)
        k += rate * step
        a, b = Vec2(at.real, at.imag), Vec2(ahead.real, ahead.imag)
        chords.append(_Segment(a, b, a.distance(b)))
        at = ahead
    return at, angle, chords


def _whole_curve(part: _Segment, before: _Segment | None, sta: float, warnings: list[str]) -> list[_Segment] | None:
    """Một nét vẽ trọn đường cong: thẳng, chuyển tiếp, cung tròn, chuyển tiếp, thẳng (phần nào cũng có thể vắng)."""
    total = part.length
    points, (first, last) = _along(part, 128)
    first = _heading_after(before, first)
    # Tổng góc đổi hướng cộng theo từng dây, để cung quá nửa vòng không bị hiểu ngược chiều.
    steps = np.diff(points, axis=0) @ [1, 1j]
    drift = [remainder(np.angle(steps[0]) - first, tau), remainder(last - np.angle(steps[-1]), tau)]
    turn = float(np.angle(steps[1:] / steps[:-1]).sum() + sum(drift))
    if abs(turn) < 1e-4:
        return None
    drawn = points @ [1, 1j]
    at = np.linspace(0, total, len(points))

    def build(shares: np.ndarray, bend: float) -> np.ndarray:
        """Vị trí dọc nét khi độ cong là hình thang có các mốc theo tỉ lệ `shares`."""
        marks = np.concatenate([[0], np.cumsum(shares)]) * total
        fine = np.linspace(0, total, 1025)
        k = np.interp(fine, marks[1:5], [0, 1, 1, 0], left=0, right=0) if shares[1] > 0 or shares[3] > 0 else (
            ((fine >= marks[1]) & (fine <= marks[4])).astype(float))
        h = fine[1]
        angle = first + bend * np.concatenate([[0], np.cumsum((k[1:] + k[:-1]) / 2)]) * h
        middle = (angle[1:] + angle[:-1]) / 2
        path = np.concatenate([[0], np.cumsum(np.exp(1j * middle))]) * h
        return drawn[0] + np.interp(at, fine, path.real) + 1j * np.interp(at, fine, path.imag)

    def split(v: np.ndarray) -> np.ndarray:
        """Năm tỉ lệ chiều dài không âm, tổng bằng 1."""
        size = np.concatenate([v[:4] ** 2, [0.0]])
        size = size / max(1.0, size.sum() / 0.98)
        size[4] = 1 - size.sum()
        return size[[0, 1, 4, 2, 3]]

    def miss(v: np.ndarray) -> np.ndarray:
        gap = build(split(v), v[4] / total) - drawn
        return np.concatenate([gap.real, gap.imag])

    best = None
    for guess in ([0.05, 0.4, 0.4, 0.05], [0.4, 0.4, 0.4, 0.4], [0.05, 0.05, 0.05, 0.05]):
        fit = least_squares(miss, [*guess, turn * 1.3], x_scale=[1, 1, 1, 1, abs(turn)], max_nfev=60)
        if best is None or fit.cost < best.cost:
            best = fit
        if np.abs(best.fun).max() < _SPIRAL_TOL / 5:
            break
    lengths = split(best.x) * total
    lengths[lengths < 0.5] = 0  # đoạn chưa tới nửa mét chỉ là phần dư của phép khớp
    lengths[2] += total - lengths.sum()
    bend = float(best.x[4] / total)
    spot, angle, out = _xy(part.start), first, []
    for kind, length in enumerate(lengths):
        if not length:
            continue
        if kind in (1, 3):
            count = max(3, ceil(length / 2))
            k, rate = (0.0, bend / length) if kind == 1 else (bend, -bend / length)
            spot, angle, chords = _spiral_chords(spot, angle, k, rate, length / count, count)
            out += chords
        else:
            k = bend if kind == 2 else 0.0
            ahead, angle = _advance(spot, angle, k, 0, length)
            out.append(_Segment(Vec2(spot.real, spot.imag), Vec2(ahead.real, ahead.imag), length, k * length))
            spot = ahead
    # Đo lại trên hình thật sự dùng, sau khi đã bỏ các đoạn quá ngắn.
    offset = max(
        float(np.abs(build(lengths / total, bend) - drawn).max()), Vec2(spot.real, spot.imag).distance(part.end)
    )
    if offset > _SPIRAL_TOL:
        return None
    parts = [f"{name} {length:.1f} m" for name, length in zip(
        ("đoạn thẳng", "chuyển tiếp", "cung tròn", "chuyển tiếp", "đoạn thẳng"), lengths, strict=True) if length]
    warnings.append(_guessed(sta, part.length, ", ".join(parts), offset, 1 / abs(bend)))
    return out


def _guessed(sta: float, length: float, what: str, offset: float, radius: float | None) -> str:
    note = f", bán kính nhỏ nhất {radius:.1f} m" if radius else ""
    return (
        f"Lý trình {sta:g} m: nét SPLINE hoặc ELLIPSE dài {length:.1f} m được đổi thành {what}; lệch nét vẽ tối đa "
        f"{offset:.3f} m{note}. Bán kính là số suy ra, không phải số ghi trên bản vẽ."
    )


def _pieces(part: _Segment, sta: float, warnings: list[str]) -> list[_Segment]:
    """Nét cong tự do: khớp thành đoạn thẳng và cung tròn, bán kính là số suy ra nên phải báo."""
    points, _ = _along(part, min(600, max(40, ceil(part.length / 2))))
    found = fit_tangent(points, _SPIRAL_TOL)
    if found is None:
        raise ValueError(
            f"Nét SPLINE hoặc ELLIPSE ở lý trình {sta:.0f} m cong tự do, không đổi được thành đoạn thẳng và cung tròn. "
            "Hãy vẽ lại tim tuyến bằng LINE, ARC hoặc POLYLINE."
        )
    arcs = [1 / abs(p.curvature) for p in found if p.curvature]
    what, offset = f"{len(found)} đoạn thẳng và cung tròn", max(p.residual for p in found)
    warnings.append(_guessed(sta, part.length, what, offset, min(arcs, default=None)))
    return [_Segment(Vec2(p.start), Vec2(p.end), p.length, p.length * p.curvature) for p in found]


def _deflection(a: _Segment, b: _Segment) -> float:
    return remainder(b.heading - a.heading, tau)


def _line_run(parts: list[_Segment], i: int) -> tuple[int, float]:
    """Trả về chỉ số sau nhóm và góc đổi hướng cuối (0 nếu thẳng)."""
    j = i + 1
    while j < len(parts) and not parts[j].turn and abs(_deflection(parts[i], parts[j])) < 1e-7:
        j += 1
    if j > i + 1 or parts[i].length > 2 + _TOL:
        return j, 0

    # Cần ít nhất ba dây cung ngắn đổi hướng từ từ và cùng dấu.
    direction = 0.0
    while j < len(parts) and not parts[j].turn and parts[j].length <= 2 + _TOL:
        delta = _deflection(parts[j - 1], parts[j])
        if not 1e-7 <= abs(delta) <= 0.05 or delta * direction < 0:
            break
        direction = delta
        j += 1
    return (j, direction) if j - i >= 3 else (i + 1, 0)


def _advance(point: complex, angle: float, k: float, rate: float, length: float) -> tuple[complex, float]:
    """Điểm và hướng sau khi đi `length` với độ cong đầu `k` và đạo hàm `rate`, cùng cách tính với geometry."""
    s = (_NODES + 1) * length / 2
    step = length / 2 * np.dot(_WEIGHTS, np.exp(1j * (angle + s * (k + rate * s / 2))))
    return point + complex(step), angle + length * (k + rate * length / 2)


def _xy(p: Vec2) -> complex:
    return complex(p.x, p.y)


def _arc_offset(point: complex, angle: float, arc: _Segment) -> float:
    """Độ lệch lớn nhất (cận trên) so với cung trên bản vẽ nếu dựng cung từ trạng thái đang có."""
    turned = abs(remainder(arc.heading - angle, tau))
    return abs(_xy(arc.start) - point) + turned * min(arc.length, 2 * arc.length / abs(arc.turn))


def _spiral_offset(
    point: complex, angle: float, k: float, rate: float, chords: list[_Segment], after: _Segment | None
) -> float:
    """Độ lệch lớn nhất giữa đường cong chuyển tiếp ước tính (và cung đi sau nó) với nét vẽ."""
    offset = 0.0
    for chord in chords:
        point, angle = _advance(point, angle, k, rate, chord.length)
        k += rate * chord.length
        offset = max(offset, abs(point - _xy(chord.end)))
    return max(offset, _arc_offset(point, angle, after)) if after else offset


def _horizontal(parts: list[_Segment], warnings: list[str]) -> list[Horizontal]:
    """Dựng yếu tố bình đồ bám nét vẽ trong `_TOL` (`_SPIRAL_TOL` cho đường cong chuyển tiếp ước tính).

    Chỉ Line giữ gốc và hướng riêng, cung nối tiếp từ yếu tố trước. Cung không tiếp tuyến vì thế có thêm
    một Line dài 0 m ngay trước để đặt lại gốc và hướng, thay vì bị xoay theo yếu tố trước.
    """
    elements: list[Horizontal] = []
    kinks: list[tuple[float, float]] = []  # góc gãy (độ), lý trình
    sta = 0.0
    point, angle = _xy(parts[0].start), parts[0].heading
    i = 0

    def line(part: _Segment, length: float) -> None:
        nonlocal point, angle
        bearing = (90 - degrees(part.heading)) % 360
        elements.append(
            Line(
                type="line",
                sta_start=sta,
                length=length,
                start=(part.start.x, part.start.y),
                bearing_deg=bearing,
            )
        )
        point, angle = _xy(part.start), part.heading

    while i < len(parts):
        part = parts[i]
        j, direction = (i + 1, 0) if part.turn else _line_run(parts, i)
        length = sum(p.length for p in parts[i:j])
        if not direction and (kink := abs(degrees(remainder(part.heading - angle, tau)))) > _KINK_DEG:
            kinks.append((kink, sta))
        # RoadModel chỉ lưu gốc và phương vị trên Line, kể cả khi tuyến bắt đầu bằng cung.
        if not elements and (part.turn or direction):
            line(part, 0)
        if part.turn:
            # Sau Spiral thì cung đã được kiểm cùng Spiral, và Spiral cần cung kề trực tiếp.
            if not isinstance(elements[-1], Spiral) and _arc_offset(point, angle, part) > _TOL:
                line(part, 0)
            radius = length / abs(part.turn)
            elements.append(
                Arc(
                    type="arc",
                    sta_start=sta,
                    length=length,
                    radius=radius,
                    dir="left" if part.turn > 0 else "right",
                )
            )
            half = part.turn / 2
            point += 2 * length / part.turn * sin(half) * exp(1j * (angle + half))
            angle += part.turn
        elif direction:
            arcs = [parts[k] for k in (i - 1, j) if 0 <= k < len(parts) and parts[k].turn]
            offset = None
            # Hình học Spiral yêu cầu đúng một cung kề, đầu còn lại có độ cong 0.
            if len(arcs) == 1 and arcs[0].turn * direction > 0:
                curve = arcs[0].turn / arcs[0].length
                before = i > 0 and bool(parts[i - 1].turn)
                k, rate = (curve, -curve / length) if before else (0.0, curve / length)
                offset = _spiral_offset(point, angle, k, rate, parts[i:j], None if before else arcs[0])
            if offset is not None and offset <= _SPIRAL_TOL:
                elements.append(
                    Spiral(type="spiral", sta_start=sta, length=length, A=sqrt(length / abs(curve)))
                )
                warnings.append(f"Lý trình {sta:g} m: ước tính đường cong chuyển tiếp từ dây cung DXF.")
                point, angle = _advance(point, angle, k, rate, length)
            else:
                reason = (
                    "thiếu cung kề phù hợp"
                    if offset is None
                    else f"đường cong chuyển tiếp ước tính lệch nét vẽ {offset:.2f} m"
                )
                warnings.append(
                    f"Lý trình {sta:g} m: {reason}, giữ nguyên {j - i} dây cung là các đoạn thẳng."
                )
                for chord in parts[i:j]:
                    if (kink := abs(degrees(remainder(chord.heading - angle, tau)))) > _KINK_DEG:
                        kinks.append((kink, sta))
                    line(chord, chord.length)
                    point = _xy(chord.end)
                    sta += chord.length
                length = 0
        else:
            line(part, length)
            point = _xy(parts[j - 1].end)
        sta += length
        i = j
    if kinks:
        worst, at = max(kinks)
        warnings.append(
            f"Tim tuyến có {len(kinks)} điểm gãy góc (các yếu tố không tiếp tuyến), lớn nhất {worst:.2f}° "
            f"tại lý trình {at:.2f} m. Tuyến tính giữ đúng nét vẽ; hãy kiểm tra lại bản vẽ tại các điểm này."
        )
    return elements


def parse_dxf(
    source: str | Path | bytes | BinaryIO | TextIO,
    project: Project | None = None,
    *,
    crs: str | None = None,
    design_speed_kmh: int = 100,
    layer: str = DEFAULT_LAYER,
    part: int | None = None,
    place: DxfPlacement | None = None,
) -> RoadModel:
    path = Path(source) if isinstance(source, (str, Path)) else None
    try:
        if path:
            data = path.read_bytes()
        else:
            data = source if isinstance(source, bytes) else source.read()
        doc, damaged = _open(data.encode() if isinstance(data, str) else data)
        drawing = _read(doc)
        frame, units = _frame(doc.units, project.crs if project else crs or "", drawing.segments())
        drawing.apply(frame)
    except Exception as exc:
        raise ValueError("Không đọc được DXF, hãy kiểm tra tệp và số liệu.") from exc
    chosen = drawing.layers.get(layer.casefold())
    if chosen is None or not (parts := chosen.lines()):
        raise ValueError(f"Không tìm thấy tim tuyến trên layer {layer} trong DXF.")
    if part is not None:
        groups = chosen.groups()
        if not 1 <= part <= len(groups):
            raise ValueError(f"Lớp {layer} không có nét số {part}.")
        parts = groups[part - 1]
    mine = f"lớp {layer} có ".casefold()
    warnings = [_PLAN_ONLY, *units, *damaged, *(n for n in drawing.notes if n.casefold().startswith(mine))]
    warnings += drawing.missing()
    if part is None and (left := _plain(chosen.unused(parts))):
        warnings.append(
            f"Lớp {layer} còn {len(left)} nét dài tổng cộng {sum(s.length for s in left) * (place.unit_m if place else 1):.1f} m "
            "không nằm trong tuyến (trong khối hoặc vẽ rời). Hãy kiểm tra tuyến có thiếu đoạn không."
        )
    if part is None and (loose := sum(bool(s.curve) for s in [*chosen.direct, *chosen.inside]) - sum(bool(s.curve) for s in parts)):
        warnings.append(f"Lớp {layer} còn {loose} nét SPLINE hoặc ELLIPSE không nằm trong tuyến, không được dùng.")
    if part is not None or layer.casefold() != DEFAULT_LAYER.casefold():
        warnings.append(
            f"Tim tuyến do người dùng chọn: lớp {layer}, nét số {part or 1}. Cần đối chiếu với bản vẽ gốc."
        )
    if project is None:
        if not crs:
            warnings.append("Thiếu hệ tọa độ dự án")
        project = Project(
            name=path.stem if path else "Tuyến",
            crs=crs or "",
            design_speed_kmh=design_speed_kmh,
            road_class="cao_toc",
            terrain="dong_bang",
        )
    chain = _chain(parts, chosen.tol)
    drawn = {id(s) for s in parts}
    if any(id(s) not in drawn for s in chain) and any(id(s) in drawn for s in chain):
        warnings.append(
            "Các nét của tim tuyến vẽ ngược chiều nhau: lý trình tăng theo chiều của phần dài hơn. Hãy kiểm tra điểm đầu tuyến."
        )
    if place:
        chain, note = _placed(chain, project.crs, place)
        warnings = [w for w in warnings if w not in units] + [note]
    warnings.extend(_place_warning(project, _outline(chain)))
    chain = _resolve(chain, warnings)
    return RoadModel(
        project=project,
        alignment=Alignment(
            start_station=0, horizontal=_horizontal(chain, warnings), vertical=[], superelevation=[]
        ),
        typical_sections=[],
        source=Source(file=path.name if path else "tuyen.dxf", format="dxf", warnings=warnings),
    )
