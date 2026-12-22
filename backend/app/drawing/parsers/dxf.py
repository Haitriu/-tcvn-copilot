"""Đọc tim tuyến DXF trong mặt phẳng XY, đơn vị mét."""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO
from itertools import pairwise
from math import atan, ceil, degrees, floor, isfinite, radians, remainder, sin, sqrt, tau
from pathlib import Path
from typing import BinaryIO, TextIO

import ezdxf
from app.drawing.geo import in_vietnam, to_wgs84
from app.drawing.models import Alignment, Arc, Horizontal, Line, Project, RoadModel, Source, Spiral
from ezdxf import recover
from ezdxf.entities import Arc as DxfArc
from ezdxf.entities import Line as DxfLine
from ezdxf.entities import LWPolyline, Polyline
from ezdxf.math import Vec2
from pydantic import BaseModel
from pyproj.exceptions import ProjError

_TOL = 0.01
_PLAN_ONLY = "DXF chỉ có bình đồ: chưa kiểm trắc dọc và mặt cắt"
DEFAULT_LAYER = "TIM_TUYEN"
_MAX_CANDIDATES = 20
_MAX_SEGMENTS = 100_000  # giới hạn thời gian dò trên bản vẽ lớn
_UNITS = {1: "inch", 2: "foot", 4: "milimét", 5: "xentimét", 7: "kilômét", 14: "đêximét"}


@dataclass(frozen=True)
class _Segment:
    start: Vec2
    end: Vec2
    length: float
    turn: float = 0  # Radian có dấu, dương khi rẽ trái.

    @property
    def heading(self) -> float:
        return (self.end - self.start).angle - self.turn / 2

    def reverse(self) -> "_Segment":
        return _Segment(self.end, self.start, self.length, -self.turn)


def _segments(doc: ezdxf.document.Drawing, layer: str) -> Iterator[_Segment]:
    for entity in doc.modelspace():
        if entity.dxf.layer.casefold() != layer.casefold():
            continue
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
                    continue
                points = entity.points_in_wcs()
                bulges = (v.dxf.bulge for v in entity.vertices)
            vertices = [(Vec2(p), bulge) for p, bulge in zip(points, bulges)]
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


def _chain(parts: list[_Segment]) -> list[_Segment]:
    # Đầu mút 2*i và 2*i+1 thuộc cùng đoạn. Tìm cả các ô kề biên dung sai.
    grid = defaultdict(list)
    links = {}
    error = "Tim tuyến DXF phải là một chuỗi liên tục, không phân nhánh hoặc khép kín."
    for i, part in enumerate(parts):
        if not isfinite(part.length) or part.length <= 0 or not isfinite(part.turn):
            raise ValueError("Chiều dài đoạn tim tuyến DXF không hợp lệ.")
        for j, p in enumerate((part.start, part.end)):
            idx = 2 * i + j
            x, y = floor(p.x / _TOL), floor(p.y / _TOL)
            for u in range(x - 1, x + 2):
                for v in range(y - 1, y + 2):
                    for other, q in grid.get((u, v), ()):
                        if other // 2 != i and p.distance(q) <= _TOL:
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
    return ordered


def _groups(parts: list[_Segment]) -> list[list[_Segment]]:
    """Tách nét trên một lớp thành các cụm nối nhau, cụm dài nhất đứng trước."""
    parent = list(range(len(parts)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    grid = defaultdict(list)
    for i, part in enumerate(parts):
        for p in (part.start, part.end):
            x, y = floor(p.x / _TOL), floor(p.y / _TOL)
            for u in range(x - 1, x + 2):
                for v in range(y - 1, y + 2):
                    for other, q in grid.get((u, v), ()):
                        if p.distance(q) <= _TOL:
                            parent[root(i)] = root(other)
            grid[x, y].append((i, p))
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


class DxfPlan(BaseModel):
    default_layer: bool  # có lớp TIM_TUYEN đọc được, dùng ngay không cần chọn
    candidates: list[DxfCandidate]
    warnings: list[str]


def _open(source: bytes) -> ezdxf.document.Drawing:
    doc, auditor = recover.read(BytesIO(source))
    if auditor.has_errors:
        raise ValueError
    return doc


def _unit_warning(doc: ezdxf.document.Drawing) -> list[str]:
    unit = _UNITS.get(doc.units)
    return (
        [f"Tệp khai báo đơn vị {unit}, hệ thống đọc tọa độ như mét. Hãy kiểm tra chiều dài tuyến."]
        if unit
        else []
    )


def read_dxf_plan(data: bytes, project: Project) -> DxfPlan:
    """Liệt kê các nét liền trên mọi lớp để người dùng chọn tim tuyến. Không tự kết luận nét nào là tim."""
    try:
        doc = _open(data)
        layers: dict[str, str] = {}
        blocks = 0
        for entity in doc.modelspace():
            name = entity.dxf.layer
            layers.setdefault(name.casefold(), name)
            blocks += entity.dxftype() == "INSERT"
        parts = {name: list(_segments(doc, name)) for name in layers.values()}
    except Exception as exc:
        raise ValueError("Không đọc được DXF, hãy kiểm tra tệp và số liệu.") from exc
    warnings = _unit_warning(doc)
    if sum(map(len, parts.values())) > _MAX_SEGMENTS:
        raise ValueError(f"Bản vẽ có hơn {_MAX_SEGMENTS} đoạn nét. Hãy lưu riêng lớp tim tuyến rồi tải lại.")
    found: list[tuple[float, DxfCandidate, list[_Segment]]] = []
    ready = False
    for name, segments in parts.items():
        usable = [s for s in segments if isfinite(s.length) and s.length > 0]
        for n, group in enumerate(_groups(usable), start=1):
            try:
                chain = _chain(group)
            except ValueError:
                continue  # phân nhánh hoặc khép kín, không thể là tim tuyến
            length = sum(s.length for s in chain)
            arcs = sum(bool(s.turn) for s in chain)
            found.append(
                (
                    length,
                    DxfCandidate(
                        layer=name, part=n, length_m=length, segments=len(chain), arcs=arcs, line=None
                    ),
                    chain,
                )
            )
            ready |= name.casefold() == DEFAULT_LAYER.casefold() and len(group) == len(segments)
    found.sort(key=lambda f: -f[0])
    if len(found) > _MAX_CANDIDATES:
        warnings.append(f"Có {len(found)} nét liền, chỉ liệt kê {_MAX_CANDIDATES} nét dài nhất.")
    if blocks:
        warnings.append(
            f"Bỏ qua {blocks} khối (block). Nếu tim tuyến nằm trong khối, hãy phá khối (EXPLODE) rồi lưu lại."
        )
    for _, candidate, chain in found[:_MAX_CANDIDATES]:
        try:
            line = [to_wgs84(project.crs, (p.x, p.y)) for p in _outline(chain)]
        except (ValueError, ProjError):
            continue
        if all(isfinite(x) and isfinite(y) and in_vietnam(x, y) for x, y in line):
            candidate.line = line
    return DxfPlan(
        default_layer=ready, candidates=[c for _, c, _ in found[:_MAX_CANDIDATES]], warnings=warnings
    )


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


def _horizontal(parts: list[_Segment], warnings: list[str]) -> list[Horizontal]:
    elements: list[Horizontal] = []
    sta = 0.0
    i = 0
    while i < len(parts):
        part = parts[i]
        j, direction = (i + 1, 0) if part.turn else _line_run(parts, i)
        length = sum(p.length for p in parts[i:j])
        bearing = (90 - degrees(part.heading)) % 360
        start = (part.start.x, part.start.y)
        element: Horizontal
        if part.turn:
            element = Arc(
                type="arc",
                sta_start=sta,
                length=length,
                radius=length / abs(part.turn),
                dir="left" if part.turn > 0 else "right",
            )
        else:
            element = Line(type="line", sta_start=sta, length=length, start=start, bearing_deg=bearing)
            if direction:
                arcs = [parts[k] for k in (i - 1, j) if 0 <= k < len(parts) and parts[k].turn]
                # Hình học Spiral yêu cầu đúng một cung kề, đầu còn lại có độ cong 0.
                if len(arcs) == 1 and arcs[0].turn * direction > 0:
                    radius = arcs[0].length / abs(arcs[0].turn)
                    element = Spiral(type="spiral", sta_start=sta, length=length, A=sqrt(length * radius))
                    warnings.append(f"Lý trình {sta:g} m: ước tính đường cong chuyển tiếp từ dây cung DXF.")
                else:
                    warnings.append(
                        f"Lý trình {sta:g} m: thiếu cung kề phù hợp, coi chuỗi dây cung là đoạn thẳng."
                    )

        # RoadModel chỉ lưu gốc và phương vị trên Line, kể cả khi tuyến bắt đầu bằng cung.
        if not elements and not isinstance(element, Line):
            elements.append(Line(type="line", sta_start=0, length=0, start=start, bearing_deg=bearing))
        elements.append(element)
        sta += length
        i = j
    return elements


def parse_dxf(
    source: str | Path | bytes | BinaryIO | TextIO,
    project: Project | None = None,
    *,
    crs: str | None = None,
    design_speed_kmh: int = 100,
    layer: str = DEFAULT_LAYER,
    part: int | None = None,
) -> RoadModel:
    path = Path(source) if isinstance(source, (str, Path)) else None
    try:
        if path:
            data = path.read_bytes()
        else:
            data = source if isinstance(source, bytes) else source.read()
        doc = _open(data.encode() if isinstance(data, str) else data)
        parts = list(_segments(doc, layer))
    except Exception as exc:
        raise ValueError("Không đọc được DXF, hãy kiểm tra tệp và số liệu.") from exc
    if not parts:
        raise ValueError(f"Không tìm thấy tim tuyến trên layer {layer} trong DXF.")
    if part is not None:
        groups = _groups([s for s in parts if isfinite(s.length) and s.length > 0])
        if not 1 <= part <= len(groups):
            raise ValueError(f"Lớp {layer} không có nét số {part}.")
        parts = groups[part - 1]
    warnings = [_PLAN_ONLY, *_unit_warning(doc)]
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
    return RoadModel(
        project=project,
        alignment=Alignment(
            start_station=0, horizontal=_horizontal(_chain(parts), warnings), vertical=[], superelevation=[]
        ),
        typical_sections=[],
        source=Source(file=path.name if path else "tuyen.dxf", format="dxf", warnings=warnings),
    )
