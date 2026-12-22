"""Đọc tim tuyến ngữ nghĩa trong IFC 4.3: IfcAlignmentHorizontal và IfcAlignmentVertical.

Chỉ dùng tham số thiết kế (điểm đầu, hướng, bán kính, chiều dài, dốc). Không suy tim tuyến từ hình khối,
không xấp xỉ loại đường cong mà `RoadModel` không biểu diễn được. Siêu cao (IfcAlignmentCant) bị bỏ qua.
"""

import re
from cmath import exp
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from itertools import pairwise
from math import atan2, ceil, degrees, dist, hypot, isclose, isfinite, sqrt, tau
from math import remainder as wrap
from pathlib import Path

import numpy as np
from app.drawing.geo import in_vietnam, to_wgs84
from app.drawing.geometry import _NODES, _WEIGHTS, point_at, sample_stations
from app.drawing.models import (
    Alignment,
    Arc,
    Horizontal,
    Line,
    Project,
    RoadModel,
    Source,
    Spiral,
    TypicalSection,
    VerticalPoint,
)
from app.drawing.parsers.dxf import DxfCandidate, DxfPlan
from app.drawing.parsers.step import Enum, Ref, StepError, StepFile, Typed, Value
from pyproj.exceptions import ProjError

#: Phần mở rộng của dự án trên IfcAlignment: mỗi thuộc tính là một `TypicalSection` dạng JSON, đơn vị mét.
SECTION_PSET = "TCVN_MatCatNgang"
_POSITION_TOL = 0.01  # m, như bộ đọc LandXML
_ANGLE_TOL = 1e-4  # radian
_GRADE_TOL = 1e-5
_ZERO_LENGTH = 1e-6
_MAX_LISTED = 20
_MAX_SEGMENTS = 20_000  # giới hạn thời gian dựng một tuyến
_PREFIX = {
    "EXA": 18, "PETA": 15, "TERA": 12, "GIGA": 9, "MEGA": 6, "KILO": 3, "HECTO": 2, "DECA": 1, "DECI": -1,
    "CENTI": -2, "MILLI": -3, "MICRO": -6, "NANO": -9, "PICO": -12, "FEMTO": -15, "ATTO": -18,
}  # fmt: skip


class IfcError(ValueError):
    """Dữ liệu IFC không hợp lệ hoặc không được hỗ trợ."""


@dataclass(frozen=True)
class _Layout:
    """Một tim tuyến đọc được: bình đồ của chính nó, hoặc của tuyến mẹ khi nhiều trắc dọc dùng chung."""

    id: int
    name: str
    horizontal: int
    vertical: int | None


@dataclass(frozen=True)
class _Frame:
    """Phép đặt trong mặt phẳng: quay quanh trục đứng, nhân tỉ lệ rồi tịnh tiến."""

    origin: complex = 0j
    angle: float = 0.0
    z: float = 0.0
    scale: float = 1.0

    def point(self, p: complex) -> complex:
        return self.origin + self.scale * p * exp(1j * self.angle)

    def then(self, inner: "_Frame") -> "_Frame":
        return _Frame(
            self.point(inner.origin), self.angle + inner.angle, self.z + inner.z, self.scale * inner.scale
        )


@dataclass(frozen=True)
class _Segment:
    kind: str
    start: complex
    angle: float
    curvature: tuple[float, float]  # đầu và cuối đoạn, dương khi rẽ trái
    length: float

    def end(self) -> tuple[complex, float]:
        k0, k1 = self.curvature
        s = (_NODES + 1) * self.length / 2
        turn = s * (k0 + (k1 - k0) * s / self.length / 2)
        move = self.length / 2 * np.dot(_WEIGHTS, np.exp(1j * (self.angle + turn)))
        return self.start + complex(move), self.angle + self.length * (k0 + k1) / 2


def _number(value: Value, what: str) -> float:
    if isinstance(value, Typed):
        value = value.value
    if not isinstance(value, (int, float)) or not isfinite(value):
        raise IfcError(f"Thiếu hoặc sai số liệu {what} trong IFC.")
    return float(value)


def _epsg(name: str) -> str | None:
    match = re.search(r"(?:EPSG:+|^)(\d+)(?!\w)", name.replace(" ", ""), re.IGNORECASE)
    return match[1] if match else None


@dataclass
class _Ifc:
    step: StepFile
    nested: dict[int, list[int]] = field(default_factory=lambda: defaultdict(list))
    parent: dict[int, int] = field(default_factory=dict)
    definitions: dict[int, list[int]] = field(default_factory=lambda: defaultdict(list))

    # -- tra cứu --------------------------------------------------------------------------
    def of(self, name: str) -> list[int]:
        return self.step.ids.get(name, [])

    def get(self, ref: Value, *names: str, count: int) -> list[Value]:
        """Tham số của thực thể được trỏ tới, sau khi kiểm loại và số tham số."""
        found = self.step.name(ref.id) if isinstance(ref, Ref) else ""
        if found not in names:
            raise IfcError(f"IFC cần {names[0]}, tệp ghi {found or 'giá trị rỗng'}.")
        args = self.step.args(ref.id)
        if len(args) < count:
            raise IfcError(f"{found} #{ref.id} thiếu tham số.")
        return args

    def children(self, number: int, name: str) -> list[int]:
        return [child for child in self.nested.get(number, ()) if self.step.name(child) == name]

    def link(self) -> None:
        for relation in ("IFCRELNESTS", "IFCRELAGGREGATES"):
            for number in self.of(relation):
                args = self.get(Ref(number), relation, count=6)
                if not isinstance(args[4], Ref) or not isinstance(args[5], list):
                    raise IfcError(f"{relation} #{number} sai cấu trúc.")
                children = [c.id for c in args[5] if isinstance(c, Ref)]
                if relation == "IFCRELNESTS":
                    self.nested[args[4].id] += children
                if self.step.name(args[4].id) == "IFCALIGNMENT":
                    self.parent |= {c: args[4].id for c in children if self.step.name(c) == "IFCALIGNMENT"}

        for number in self.of("IFCRELDEFINESBYPROPERTIES"):
            objects, definition = self.get(Ref(number), "IFCRELDEFINESBYPROPERTIES", count=6)[4:6]
            if isinstance(definition, Ref) and self.step.name(definition.id) == "IFCPROPERTYSET":
                for target in objects if isinstance(objects, list) else ():
                    if isinstance(target, Ref):
                        self.definitions[target.id].append(definition.id)

    def layouts(self) -> list[_Layout]:
        found = []
        mothers = set(self.parent.values())
        for n, number in enumerate(self.of("IFCALIGNMENT"), start=1):
            horizontal = self.children(number, "IFCALIGNMENTHORIZONTAL") or self.children(
                self.parent.get(number, -1), "IFCALIGNMENTHORIZONTAL"
            )
            vertical = self.children(number, "IFCALIGNMENTVERTICAL")
            if not horizontal or (not vertical and number in mothers):
                continue  # tuyến mẹ chỉ giữ bình đồ chung, trắc dọc nằm ở các tuyến con
            name = self.get(Ref(number), "IFCALIGNMENT", count=7)[2]
            name = name.strip()[:80] if isinstance(name, str) else ""
            name = name or f"Tuyến {n}"
            if len(horizontal) > 1 or len(vertical) > 1:
                raise IfcError(f"Tuyến {name} có nhiều bình đồ hoặc nhiều trắc dọc, không rõ dùng cái nào.")
            found.append(_Layout(number, name, horizontal[0], vertical[0] if vertical else None))
        return found

    # -- đơn vị ---------------------------------------------------------------------------
    def unit(self, ref: Value, depth: int = 0) -> tuple[str, float]:
        """Loại đơn vị và hệ số đổi sang mét hoặc radian."""
        if depth > 4:
            raise IfcError("Đơn vị trong IFC tham chiếu vòng.")
        name = self.step.name(ref.id) if isinstance(ref, Ref) else ""
        if name == "IFCSIUNIT":
            _, kind, prefix, _ = self.get(ref, name, count=4)[:4]
            power = _PREFIX.get(prefix.value) if isinstance(prefix, Enum) else 0
            if not isinstance(kind, Enum) or power is None:
                raise IfcError("IfcSIUnit không hợp lệ.")
            return kind.value, 10.0**power
        args = self.get(ref, "IFCCONVERSIONBASEDUNIT", "IFCCONVERSIONBASEDUNITWITHOFFSET", count=4)
        value, base = self.get(args[3], "IFCMEASUREWITHUNIT", count=2)[:2]
        kind, factor = self.unit(base, depth + 1)
        factor *= _number(value, "hệ số đổi đơn vị")
        if factor <= 0:
            raise IfcError("Hệ số đổi đơn vị trong IFC phải dương.")
        return kind, factor

    def units(self, warnings: list[str]) -> tuple[float, float]:
        projects = self.of("IFCPROJECT")
        if not projects:
            raise IfcError("IFC thiếu IfcProject nên không biết đơn vị.")
        assignment = self.get(Ref(projects[0]), "IFCPROJECT", count=9)[8]
        listed = self.get(assignment, "IFCUNITASSIGNMENT", count=1)[0]
        factors = {}
        for ref in listed if isinstance(listed, list) else ():
            args = self.step.args(ref.id) if isinstance(ref, Ref) else []
            if len(args) > 1 and args[1] in (Enum("LENGTHUNIT"), Enum("PLANEANGLEUNIT")):
                kind, factor = self.unit(ref)
                factors[kind] = factor
        if "LENGTHUNIT" not in factors:
            raise IfcError("IFC không khai báo đơn vị chiều dài.")
        if "PLANEANGLEUNIT" not in factors:
            warnings.append("IFC không khai báo đơn vị góc, đọc theo radian.")
        return factors["LENGTHUNIT"], factors.get("PLANEANGLEUNIT", 1.0)

    # -- vị trí ---------------------------------------------------------------------------
    def coordinates(self, ref: Value, name: str) -> tuple[float, float, float]:
        values = self.get(ref, name, count=1)[0]
        if not isinstance(values, list) or not 2 <= len(values) <= 3:
            raise IfcError(f"{name} trong IFC phải có hai hoặc ba tọa độ.")
        x, y, z = [_number(v, "tọa độ") for v in values] + [0.0] * (3 - len(values))
        return x, y, z

    def axes(self, ref: Value) -> _Frame:
        args = self.get(ref, "IFCAXIS2PLACEMENT3D", "IFCAXIS2PLACEMENT2D", count=2)
        x, y, z = self.coordinates(args[0], "IFCCARTESIANPOINT")
        axis, direction = args[1:3] if len(args) > 2 else (None, args[1])
        tilt = self.coordinates(axis, "IFCDIRECTION") if axis else (0, 0, 1)
        dx, dy, _ = self.coordinates(direction, "IFCDIRECTION") if direction else (1, 0, 0)
        if tilt[2] <= 0 or hypot(*tilt[:2]) > 1e-9 * tilt[2] or not hypot(dx, dy):
            raise IfcError("Tuyến trong IFC được đặt nghiêng so với phương đứng, chưa đọc được.")
        return _Frame(complex(x, y), atan2(dy, dx), z)

    def placement(self, ref: Value) -> _Frame:
        frame = _Frame()
        for _ in range(64):
            if ref is None:
                return frame
            ref, relative = self.get(ref, "IFCLOCALPLACEMENT", count=2)[:2]
            frame = self.axes(relative).then(frame)
        raise IfcError("Chuỗi IfcLocalPlacement quá dài hoặc tham chiếu vòng.")

    def georeference(self, length: float, warnings: list[str]) -> tuple[_Frame, str]:
        """Phép đưa tọa độ mô hình (mét) về hệ lưới chiếu, và tên hệ tọa độ ghi trong tệp."""
        for number in self.of("IFCGEOMETRICREPRESENTATIONCONTEXT"):
            world = self.get(Ref(number), "IFCGEOMETRICREPRESENTATIONCONTEXT", count=5)[4]
            if world is not None and self.axes(world) != _Frame():
                raise IfcError("WorldCoordinateSystem của IFC khác gốc tọa độ, chưa đọc được. Hãy xuất lại từ gốc 0.")
        found = {
            (tuple(args[2:]), args[1])
            for name in ("IFCMAPCONVERSION", "IFCMAPCONVERSIONSCALED", "IFCRIGIDOPERATION")
            for args in (self.get(Ref(n), name, count=5) for n in self.of(name))
        }
        if not found:
            warnings.append(
                "IFC không có IfcMapConversion: coi tọa độ trong tệp đã theo hệ tọa độ của dự án. Hãy kiểm tra vị trí."
            )
            return _Frame(), ""
        if len(found) > 1:
            raise IfcError("IFC có nhiều phép đổi tọa độ khác nhau, không rõ dùng phép nào.")
        ((east, north, height, *rest), target) = found.pop()
        crs = self.get(target, "IFCPROJECTEDCRS", count=7)
        if any(isinstance(v, Typed) and v.name != "IFCLENGTHMEASURE" for v in (east, north)):
            raise IfcError("IFC đặt vị trí bằng kinh, vĩ độ, chưa đọc được. Cần tọa độ lưới chiếu.")
        unit = self.unit(crs[6])[1] if crs[6] else length
        # IfcRigidOperation không có góc xoay và tỉ lệ; IfcMapConversionScaled thêm hệ số theo từng trục.
        ax, ay, scale, fx, fy, _ = [None if v is None else _number(v, "phép đổi tọa độ") for v in [*rest, *[None] * 6][:6]]
        if fx != fy:
            raise IfcError("IFC dùng tỉ lệ khác nhau theo hai trục, chưa đọc được.")
        scale = (1.0 if scale is None else scale) * (1.0 if fx is None else fx)
        ratio = scale * unit / length
        if not 0.99 < ratio < 1.01:
            if scale != 1:
                raise IfcError(f"Tỉ lệ {scale:g} trong IfcMapConversion không khớp đơn vị chiều dài của tệp.")
            ratio = 1.0
            warnings.append(
                "IfcMapConversion không ghi hệ số đổi đơn vị, hệ thống đổi theo đơn vị khai báo. Hãy kiểm tra vị trí."
            )
        elif abs(ratio - 1) > 1e-9:
            warnings.append(f"IFC có tỉ lệ lưới chiếu {ratio:.8g}: chiều dài và bán kính được nhân theo tỉ lệ này.")
        angle = 0.0
        if ax is not None or ay is not None:
            if not hypot(ax or 0, ay or 0):
                raise IfcError("Hướng trục X trong IfcMapConversion không hợp lệ.")
            angle = atan2(ay or 0, ax or 0)
        origin = complex(_number(east, "tọa độ Đông"), _number(north, "tọa độ Bắc")) * unit
        z = 0.0 if height is None else _number(height, "cao độ gốc") * unit
        return _Frame(origin, angle, z, ratio), crs[0] if isinstance(crs[0], str) else ""

    # -- tuyến ----------------------------------------------------------------------------
    def segments(self, layout: int, name: str) -> list[list[Value]]:
        rows = []
        for number in self.nested.get(layout, ()):
            args = self.get(Ref(number), "IFCALIGNMENTSEGMENT", count=8)
            rows.append(self.get(args[7], name, count=9))
        if not 0 < len(rows) <= _MAX_SEGMENTS:
            raise IfcError(f"{self.step.name(layout)} trong tệp có {len(rows)} đoạn, cần từ 1 đến {_MAX_SEGMENTS}.")
        return rows

    def properties(self, number: int, name: str) -> dict[str, Value]:
        """Thuộc tính đơn trong bộ thuộc tính `name` gắn với một đối tượng."""
        found = {}
        for definition in self.definitions.get(number, ()):
            args = self.get(Ref(definition), "IFCPROPERTYSET", count=5)
            for ref in args[4] if args[2] == name and isinstance(args[4], list) else ():
                if isinstance(ref, Ref) and self.step.name(ref.id) == "IFCPROPERTYSINGLEVALUE":
                    prop = self.get(ref, "IFCPROPERTYSINGLEVALUE", count=3)
                    found[str(prop[0])] = prop[2]
        return found

    def start_station(self, layout: _Layout, start: complex, length: float, warnings: list[str]) -> float:
        """Lý trình đầu tuyến theo các IfcReferent có Pset_Stationing. `start` theo mét, tọa độ mô hình."""
        referents = [
            r
            for a in (layout.id, self.parent.get(layout.id, -1))
            for r in self.children(a, "IFCREFERENT")
        ]
        offsets = []
        for referent in referents:
            station = self.properties(referent, "Pset_Stationing").get("Station")
            place = self.get(Ref(referent), "IFCREFERENT", count=7)[5]
            if station is None or not isinstance(place, Ref):
                continue
            if self.step.name(place.id) == "IFCLINEARPLACEMENT":
                axis = self.get(self.step.args(place.id)[1], "IFCAXIS2PLACEMENTLINEAR", count=1)[0]
                along = self.get(axis, "IFCPOINTBYDISTANCEEXPRESSION", count=1)[0]
                if isinstance(along, Typed) and along.name == "IFCPARAMETERVALUE":
                    continue
                distance = _number(along, "vị trí mốc lý trình") * length
            elif abs(self.placement(place).origin * length - start) <= 0.1:
                distance = 0.0
            else:
                continue
            offsets.append((distance, _number(station, "lý trình") * length - distance))
        if not offsets:
            warnings.append("IFC không ghi lý trình đầu tuyến, hệ thống lấy 0.")
            return 0.0
        offsets.sort()
        if any(abs(o - offsets[0][1]) > _POSITION_TOL for _, o in offsets):
            warnings.append(
                "Lý trình trong IFC có chỗ gãy hoặc giảm dần. Hệ thống tính liên tục từ đầu tuyến, nên lý trình phía "
                "sau có thể khác hồ sơ."
            )
        return offsets[0][1]


def _horizontal(rows: list[list[Value]], frame: _Frame, length: float, angle: float) -> list[_Segment]:
    segments = []
    for n, row in enumerate(rows, start=1):
        kind = row[8].value if isinstance(row[8], Enum) else "không rõ loại"
        if kind not in ("LINE", "CIRCULARARC", "CLOTHOID"):
            raise IfcError(f"Đoạn bình đồ {n} là {kind}. Hệ thống mới đọc LINE, CIRCULARARC và CLOTHOID.")
        x, y, _ = row[2]  # type: ignore[misc]
        r0, r1 = (_number(r, "bán kính") * length * frame.scale for r in row[4:6])
        size = _number(row[6], "chiều dài đoạn") * length * frame.scale
        if size < 0:
            raise IfcError(f"Đoạn bình đồ {n} có chiều dài âm.")
        if kind == "LINE":
            r0 = r1 = 0
        elif size > _ZERO_LENGTH and kind == "CIRCULARARC" and (not r0 or not isclose(r0, r1, abs_tol=0.001)):
            raise IfcError(f"Cung tròn ở đoạn bình đồ {n} có bán kính không hợp lệ.")
        elif size > _ZERO_LENGTH and kind == "CLOTHOID" and (not r0) == (not r1):
            raise IfcError(f"Clothoid ở đoạn bình đồ {n} phải nối đoạn thẳng với cung tròn.")
        segments.append(
            _Segment(
                kind,
                frame.point(complex(x, y) * length),  # type: ignore[arg-type]
                frame.angle + _number(row[3], "hướng đầu đoạn") * angle,
                (1 / r0 if r0 else 0.0, 1 / r1 if r1 else 0.0),
                size,
            )
        )
    return segments


def _elements(segments: list[_Segment], sta: float, warnings: list[str]) -> list[Horizontal]:
    elements: list[Horizontal] = []
    used: list[_Segment] = []
    state: tuple[complex, float] | None = None
    for n, segment in enumerate(segments, start=1):
        if state is not None:
            gap = abs(segment.start - state[0])
            if gap > _POSITION_TOL:
                raise IfcError(f"Bình đồ hở {gap:.3f} m tại đầu đoạn {n}, hãy kiểm tra tệp, đơn vị dài và đơn vị góc.")
        if segment.length <= _ZERO_LENGTH:
            continue  # đoạn dài 0 đánh dấu điểm cuối tuyến
        if state is not None and abs(wrap(segment.angle - state[1], tau)) > _ANGLE_TOL:
            if segment.kind != "LINE":
                raise IfcError(f"Hướng tuyến không liên tục tại đầu đoạn cong {n}.")
            warnings.append(f"Bình đồ gãy hướng tại lý trình {sta:g} mà không có đường cong.")
        state = segment.end()
        start = (segment.start.real, segment.start.imag)
        line = Line(type="line", sta_start=sta, length=0, start=start, bearing_deg=(90 - degrees(segment.angle)) % 360)
        k0, k1 = segment.curvature
        if segment.kind == "LINE":
            elements.append(line.model_copy(update={"length": segment.length}))
        else:
            if not used:  # RoadModel lấy gốc và phương vị từ đoạn thẳng đầu tuyến
                elements.append(line)
            if segment.kind == "CIRCULARARC":
                element: Horizontal = Arc(
                    type="arc", sta_start=sta, length=segment.length, radius=1 / abs(k0), dir="left" if k0 > 0 else "right"
                )
            else:
                element = Spiral(type="spiral", sta_start=sta, length=segment.length, A=sqrt(segment.length / abs(k0 + k1)))
            elements.append(element)
        used.append(segment)
        sta += segment.length
    if not used:
        raise IfcError("Bình đồ trong IFC không có chiều dài.")
    for i, segment in enumerate(used):
        if segment.kind != "CLOTHOID":
            continue
        near, far = (i + 1, i - 1) if segment.curvature[1] else (i - 1, i + 1)
        arcs = [used[j] if 0 <= j < len(used) and used[j].kind == "CIRCULARARC" else None for j in (near, far)]
        k = sum(segment.curvature)
        if arcs[0] is None or arcs[1] is not None or not isclose(1 / arcs[0].curvature[0], 1 / k, abs_tol=0.001):
            raise IfcError("Clothoid trong IFC không khớp cung tròn liền kề.")
    return elements


def _arc_as_parabola(n: int, size: float, g0: float, g1: float, radius: float | None) -> float:
    """Độ lệch cao độ lớn nhất giữa cong đứng cung tròn và parabol cùng chiều dài, cùng hai độ dốc."""
    s0, s1 = g0 / hypot(1, g0), g1 / hypot(1, g1)  # sin góc dốc; tính theo x thì sin đổi đều trên cung tròn
    if s0 == s1:
        raise IfcError(f"Cong đứng {n} là cung tròn nhưng hai độ dốc bằng nhau.")
    r = size / (s1 - s0)
    if radius is not None and not isclose(abs(radius), abs(r), rel_tol=0.01):
        raise IfcError(f"Cong đứng {n} ghi bán kính {abs(radius):.0f} m, nhưng chiều dài và độ dốc cho {abs(r):.0f} m.")
    x = np.linspace(0, size, 101)
    circle = r * (np.sqrt(1 - s0**2) - np.sqrt(1 - (s0 + x / r) ** 2))
    return float(np.max(np.abs(circle - (g0 * x + (g1 - g0) * x**2 / (2 * size)))))


def _vertical(
    rows: list[list[Value]], frame: _Frame, length: float, start: float, end: float, warnings: list[str]
) -> list[VerticalPoint]:
    """Đổi các đoạn dốc, parabol và cung tròn thoải sang đỉnh PVI. `start`, `end`: lý trình hai đầu bình đồ."""
    points: list[VerticalPoint] = []
    previous: tuple[float, float, float] | None = None  # lý trình, cao độ, dốc cuối đoạn trước
    circles: list[float] = []
    for n, row in enumerate(rows, start=1):
        kind = row[8].value if isinstance(row[8], Enum) else "không rõ loại"
        if kind not in ("CONSTANTGRADIENT", "PARABOLICARC", "CIRCULARARC"):
            raise IfcError(
                f"Đoạn trắc dọc {n} là {kind}. Hệ thống mới đọc CONSTANTGRADIENT, PARABOLICARC và CIRCULARARC."
            )
        along, size, height = (_number(v, "trắc dọc") * length for v in row[2:5])
        along, size = along * frame.scale, size * frame.scale
        g0, g1 = (_number(v, "độ dốc") / frame.scale for v in row[5:7])
        sta, elev = start + along, height + frame.z
        if size < 0:
            raise IfcError(f"Đoạn trắc dọc {n} có chiều dài âm.")
        if previous and dist(previous[:2], (sta, elev)) > _POSITION_TOL:
            raise IfcError(f"Trắc dọc không liên tục tại lý trình {sta:g}, hãy kiểm tra tệp.")
        if size <= _ZERO_LENGTH:
            continue  # đoạn dài 0 đánh dấu điểm cuối tuyến
        if kind == "CONSTANTGRADIENT" and abs(g1 - g0) > _GRADE_TOL:
            raise IfcError(f"Đoạn dốc đều {n} có hai độ dốc khác nhau.")
        if previous and abs(g0 - previous[2]) <= _GRADE_TOL:
            points.pop()  # hai đoạn tiếp tuyến nhau thì điểm nối không phải đỉnh
        elif previous is None:
            points.append(VerticalPoint(sta=sta, elev=elev))
        if kind == "CIRCULARARC":
            radius = None if row[7] is None else _number(row[7], "bán kính cong đứng") * length * frame.scale
            circles.append(_arc_as_parabola(n, size, g0, g1, radius))
            if circles[-1] > _POSITION_TOL:
                raise IfcError(
                    f"Cong đứng {n} là cung tròn, lệch {circles[-1]:.3f} m so với parabol nên chưa đọc được. "
                    "Hãy xuất lại với cong đứng parabol."
                )
        if kind != "CONSTANTGRADIENT":
            points.append(
                VerticalPoint(sta=sta + size / 2, elev=elev + g0 * size / 2, curve_length=size, curve_type="parabola")
            )
        previous = (sta + size, elev + (g0 + g1) / 2 * size, g1)
        points.append(VerticalPoint(sta=previous[0], elev=previous[1]))
    if not points:
        raise IfcError("Trắc dọc trong IFC không có chiều dài.")
    if circles:
        warnings.append(
            f"{len(circles)} cong đứng dạng cung tròn được đọc thành parabol cùng chiều dài và độ dốc, cao độ lệch "
            f"nhiều nhất {max(circles) * 1000:.1f} mm."
        )
    # Số làm tròn tới milimét không được làm trắc dọc hụt so với bình đồ.
    for point, sta in ((points[0], start), (points[-1], end)):
        if abs(point.sta - sta) <= _POSITION_TOL:
            point.sta = sta
    if any(b.sta <= a.sta for a, b in pairwise(points)):
        raise IfcError("Lý trình trắc dọc trong IFC phải tăng dần.")
    return points


def _sections(values: dict[str, Value]) -> list[TypicalSection]:
    sections = []
    for value in values.values():
        section = TypicalSection.model_validate_json(str(value.value if isinstance(value, Typed) else value))
        if section.sta_to <= section.sta_from or any(e.width <= 0 for e in section.elements):
            raise IfcError(f"Mặt cắt ngang trong {SECTION_PSET} không hợp lệ.")
        sections.append(section)
    return sections


def _road(
    ifc: _Ifc, layout: _Layout, project: Project | None, crs: str | None, design_speed_kmh: int, file: str
) -> RoadModel:
    warnings: list[str] = []
    length, angle = ifc.units(warnings)
    grid, file_crs = ifc.georeference(length, warnings)
    wanted, code = _epsg(project.crs if project else crs or ""), _epsg(file_crs)
    if wanted and code and wanted != code:
        raise IfcError(
            f"Tệp IFC dùng EPSG:{code}, dự án dùng EPSG:{wanted}. Hãy tạo dự án đúng hệ tọa độ của tệp, "
            "hoặc xuất lại tệp theo hệ của dự án."
        )
    if file_crs and not code:
        warnings.append(f"Không đối chiếu được hệ tọa độ “{file_crs[:80]}” của tệp với dự án vì không có mã EPSG.")

    # Tham số tuyến tính theo hệ trục của chính bố trí bình đồ, trắc dọc; không ghi thì theo tuyến.
    own = ifc.placement(ifc.get(Ref(layout.id), "IFCALIGNMENT", count=7)[5])
    frames = []
    for number in (layout.horizontal, layout.vertical):
        place = ifc.step.args(number)[5] if number is not None and len(ifc.step.args(number)) > 5 else None
        frame = ifc.placement(place) if place is not None else own
        if frame != own:
            warnings.append(f"{ifc.step.name(number or 0)} đặt khác IfcAlignment, hệ thống dùng vị trí của bố trí này.")
        frames.append(_Frame(frame.origin * length, frame.angle, frame.z * length))

    rows = ifc.segments(layout.horizontal, "IFCALIGNMENTHORIZONTALSEGMENT")
    rows = [[*r[:2], ifc.coordinates(r[2], "IFCCARTESIANPOINT"), *r[3:]] for r in rows]  # type: ignore[list-item]
    segments = _horizontal(rows, grid.then(frames[0]), length, angle)
    first = frames[0].point(complex(*rows[0][2][:2]) * length)  # type: ignore[index]
    start = ifc.start_station(layout, first, length, warnings)
    horizontal = _elements(segments, start, warnings)
    end = horizontal[-1].sta_start + horizontal[-1].length

    vertical: list[VerticalPoint] = []
    if layout.vertical is None:
        warnings.append("Thiếu dữ liệu trắc dọc (IfcAlignmentVertical)")
    else:
        rows = ifc.segments(layout.vertical, "IFCALIGNMENTVERTICALSEGMENT")
        vertical = _vertical(rows, grid.then(frames[1]), length, start, end, warnings)
        if vertical[0].sta > start or vertical[-1].sta < end:
            warnings.append("Trắc dọc trong IFC không phủ hết chiều dài bình đồ.")
    if ifc.children(layout.id, "IFCALIGNMENTCANT"):
        warnings.append("Bỏ qua siêu cao (IfcAlignmentCant), hệ thống chưa đọc phần này.")
    sections = _sections(ifc.properties(layout.id, SECTION_PSET))
    if not sections:
        warnings.append("Thiếu mặt cắt ngang điển hình, hệ thống chưa đọc được mặt cắt ngang trong IFC")
    if project is None:
        if not (crs or file_crs):
            warnings.append("Thiếu hệ tọa độ dự án")
        project = Project(
            name=layout.name,
            crs=crs or (f"EPSG:{code}" if code else file_crs),
            design_speed_kmh=design_speed_kmh,
            road_class="cao_toc",
            terrain="dong_bang",
        )
    return RoadModel(
        project=project,
        alignment=Alignment(start_station=start, horizontal=horizontal, vertical=vertical, superelevation=[]),
        typical_sections=sections,
        source=Source(file=file, format="ifc", warnings=warnings),
    )


def _open(data: bytes) -> tuple[_Ifc, list[_Layout]]:
    ifc = _Ifc(StepFile(data))
    if not ifc.step.schema.startswith("IFC4X3"):
        raise IfcError(
            f"Tệp dùng lược đồ {ifc.step.schema[:40] or 'không rõ'}, chưa đọc được tim tuyến. Tệp IFC2X3 và IFC4 chỉ có "
            "hình khối. Hãy xuất IFC 4.3 (IFC4X3) có IfcAlignment, hoặc dùng LandXML, DXF."
        )
    ifc.link()
    layouts = ifc.layouts()
    if not layouts:
        raise IfcError(
            "Tệp IFC chỉ có hình khối, chưa đọc được tim tuyến: không có IfcAlignment kèm IfcAlignmentHorizontal. "
            "Hãy xuất lại kèm tim tuyến, hoặc dùng LandXML, DXF."
        )
    return ifc, layouts


@contextmanager
def _guard() -> Iterator[None]:
    """Cấu trúc lạ trong tệp phải thành lỗi đọc được, không thành lỗi máy chủ."""
    try:
        yield
    except (IfcError, StepError):
        raise
    except (OSError, ValueError, ArithmeticError, LookupError, TypeError) as exc:
        raise IfcError("Không đọc được IFC, hãy kiểm tra tệp và số liệu.") from exc


def read_ifc_plan(data: bytes, project: Project) -> DxfPlan:
    """Liệt kê các tuyến để người dùng chọn. `part` là thứ tự tuyến trong tệp, `layer` là tên tuyến."""
    with _guard():
        ifc, layouts = _open(data)
    plan = DxfPlan(default_layer=len(layouts) == 1, candidates=[], warnings=[])
    if len(layouts) > _MAX_LISTED:
        plan.warnings.append(f"Có {len(layouts)} tuyến, chỉ liệt kê {_MAX_LISTED} tuyến đầu.")
    for part, layout in enumerate(layouts[:_MAX_LISTED], start=1):
        try:
            with _guard():
                model = _road(ifc, layout, project, None, 0, "")
        except ValueError as exc:
            if len(layouts) == 1:
                raise
            plan.warnings.append(f"Không dùng được tuyến {layout.name}: {exc}")
            continue
        elements = model.alignment.horizontal
        length = sum(e.length for e in elements)
        stations = sample_stations(model, max(5, length / 200))
        try:
            line = [to_wgs84(project.crs, point_at(model, s)) for s in stations[:: ceil(len(stations) / 400)]]
        except (ValueError, ProjError):
            line = []
        seen = line and all(isfinite(x) and isfinite(y) and in_vietnam(x, y) for x, y in line)
        plan.candidates.append(
            DxfCandidate(
                layer=layout.name,
                part=part,
                length_m=length,
                segments=sum(e.length > 0 for e in elements),
                arcs=sum(isinstance(e, Arc) for e in elements),
                line=line if seen else None,
            )
        )
    return plan


def parse_ifc(
    source: bytes | str | Path,
    project: Project | None = None,
    *,
    crs: str | None = None,
    design_speed_kmh: int = 100,
    part: int | None = None,
) -> RoadModel:
    """Đọc bytes hoặc đường dẫn. `part`: thứ tự tuyến theo `read_ifc_plan`, bắt buộc khi tệp có nhiều tuyến."""
    path = None if isinstance(source, bytes) else Path(source)
    with _guard():
        ifc, layouts = _open(path.read_bytes() if path else source)
        if part is None and len(layouts) > 1:
            names = ", ".join(a.name for a in layouts[:_MAX_LISTED]) + (", …" if len(layouts) > _MAX_LISTED else "")
            raise IfcError(f"Tệp IFC có {len(layouts)} tuyến, cần chọn một: {names}.")
        if part is not None and not 1 <= part <= len(layouts):
            raise IfcError(f"Tệp IFC không có tuyến số {part}.")
        layout = layouts[(part or 1) - 1]
        model = _road(ifc, layout, project, crs, design_speed_kmh, path.name if path else "tuyen.ifc")
        if len(layouts) > 1:
            model.source.warnings.append(f"Tệp có {len(layouts)} tuyến, người dùng chọn {layout.name} (tuyến số {part}).")
        return model
