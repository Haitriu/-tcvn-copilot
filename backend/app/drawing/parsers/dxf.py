"""Đọc tim tuyến DXF trong mặt phẳng XY, đơn vị mét."""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO
from itertools import pairwise
from math import atan, degrees, floor, isfinite, radians, remainder, sqrt, tau
from pathlib import Path
from typing import BinaryIO, TextIO

import ezdxf
from app.drawing.models import Alignment, Arc, Horizontal, Line, Project, RoadModel, Source, Spiral
from ezdxf import recover
from ezdxf.entities import Arc as DxfArc
from ezdxf.entities import Line as DxfLine
from ezdxf.entities import LWPolyline, Polyline
from ezdxf.math import Vec2

_TOL = 0.01
_PLAN_ONLY = "DXF chỉ có bình đồ: chưa kiểm trắc dọc và mặt cắt"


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
    layer: str = "TIM_TUYEN",
) -> RoadModel:
    path = Path(source) if isinstance(source, (str, Path)) else None
    try:
        if path:
            data = path.read_bytes()
        else:
            data = source if isinstance(source, bytes) else source.read()
        doc, auditor = recover.read(BytesIO(data.encode() if isinstance(data, str) else data))
        if auditor.has_errors:
            raise ValueError
        parts = list(_segments(doc, layer))
    except Exception as exc:
        raise ValueError("Không đọc được DXF, hãy kiểm tra tệp và số liệu.") from exc
    if not parts:
        raise ValueError(f"Không tìm thấy tim tuyến trên layer {layer} trong DXF.")
    warnings = [_PLAN_ONLY]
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
