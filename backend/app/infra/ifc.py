"""Xuất `InfraModel` ra IFC 4.3 (lược đồ `IFC4X3_ADD2`), tệp STEP văn bản ISO 10303-21, mã tự viết.

Nội dung:
- `IfcProject` đơn vị SI (mét, radian), ngữ cảnh hình học 3D, `IfcMapConversion` + `IfcProjectedCRS`
  theo `project.crs`.
- `IfcSite` chứa một `IfcRoad` cho mỗi tuyến và một `IfcBridge` cho mỗi cầu.
- `IfcAlignment` cho mỗi tuyến, gộp vào `IfcProject`, lồng `IfcAlignmentHorizontal` và
  `IfcAlignmentVertical` với các `IfcAlignmentSegment` (tham số nghiệp vụ, chưa có biểu diễn hình học).
- Thân đường (mặt đường, lề, dải phân cách) và bộ phận cầu (bản mặt, trụ, mố, đoạn cầu dẫn) dạng
  `IfcTriangulatedFaceSet` lấy đúng lưới 64 bit mà bộ dựng GLB tạo ra.

Hệ trục: tọa độ mô hình IFC là tọa độ của GLB (Đông, Bắc, cao độ, mét) với gốc tại đầu tuyến đầu tiên.
Gốc đó (Đông, Bắc, cao độ thiết kế) chỉ được cộng một lần, trong `IfcMapConversion`. Các tuyến khác dịch
về cùng gốc này.

Mặt cắt điển hình ghi vào bộ thuộc tính riêng `TCVN_MatCatNgang` trên `IfcAlignment` (JSON, mét), để
`app.drawing.parsers.ifc` đọc lại được. Phần mềm khác chỉ thấy đó là chữ.

Siêu cao ghi bằng `IfcReferent` loại SUPERELEVATIONEVENT với `Pset_Superelevation`, mỗi lý trình một mốc cho mỗi bên.

Nguyên tắc: không tự đặt kích thước. Mái taluy khi thiếu DEM dùng bề rộng cố định của bộ dựng thân
đường, nên không xuất. Kết quả là mô hình sơ bộ, cần kỹ sư kiểm tra.
"""

import itertools
import math
import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

import numpy as np
import trimesh

from app.drawing.corridor import _NO_DEM, _NO_HIT, DEM_WARNING, corridor_meshes
from app.drawing.geo import to_wgs84
from app.drawing.geometry import _curvature, _state, elev_at, point_at
from app.drawing.models import Arc, Line, RoadModel, Spiral, VerticalPoint
from app.drawing.parsers.ifc import SECTION_PSET, SUPER_PSET
from app.infra.bridge import BridgeBuildError, BridgePiece, Ground, bridge_meshes
from app.infra.models import Bridge, InfraModel

SCHEMA = "IFC4X3_ADD2"
MEDIA_TYPE = "application/x-step"
# Dấu thời gian cố định để cùng đầu vào cho cùng byte.
TIMESTAMP = "1970-01-01T00:00:00"
_GUID_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"
_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "urn:tcvn-copilot:infra-ifc")
_ZERO_LENGTH = 1e-9
_PSET = "TCVN_HoSo"
_NO_TALUY = "Chưa xuất mái taluy: bề rộng mái khi thiếu DEM là giá trị cố định của bộ dựng, không có trong hồ sơ."
_ROAD_GROUPS = {
    "mat_duong": ("IFCPAVEMENT", "Mặt đường"),
    "le": ("IFCPAVEMENT", "Lề"),
    "dai_phan_cach": ("IFCBUILDINGELEMENTPROXY", "Dải phân cách"),
}


class IfcExportError(ValueError):
    """Thiếu hoặc mâu thuẫn dữ liệu, không xuất được IFC."""


# ---------------------------------------------------------------------------------------------
# Bộ ghi STEP tối thiểu (ISO 10303-21)
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Ref:
    id: int


@dataclass(frozen=True)
class Enum:
    value: str


@dataclass(frozen=True)
class Typed:
    """Giá trị có kiểu trong SELECT, ví dụ `IFCLENGTHMEASURE(1.5)`."""

    type_name: str
    value: object


class _Derived:
    pass


DERIVED = _Derived()
_ENUM = re.compile(r"[A-Z_][A-Z0-9_]*")
_NAME = re.compile(r"IFC[A-Z0-9_]+")


def step_real(value: float) -> str:
    """Số thực theo ISO 10303-21: luôn có dấu chấm, số mũ dạng `E-05`. Biểu diễn khứ hồi đúng float64."""
    if not math.isfinite(value):
        raise IfcExportError("Giá trị số không hữu hạn, không ghi được vào IFC.")
    if value == 0:
        return "0."
    mantissa, _, exponent = repr(float(value)).partition("e")
    if "." not in mantissa:
        mantissa += "."
    if not exponent:
        return mantissa
    power = int(exponent)
    return f"{mantissa}E{'-' if power < 0 else '+'}{abs(power):02d}"


def _kind(char: str) -> str:
    code = ord(char)
    if 0x20 <= code <= 0x7E:
        return "ascii"
    return "x4" if code > 0xFFFF else "x2"


def step_string(text: str) -> str:
    """Chuỗi STEP: nháy đơn nhân đôi, gạch chéo nhân đôi, ký tự ngoài ASCII in được thành `\\X2\\...\\X0\\`."""
    out = ["'"]
    for kind, run in itertools.groupby(text, key=_kind):
        chars = list(run)
        if kind == "ascii":
            out.extend("''" if c == "'" else "\\\\" if c == "\\" else c for c in chars)
        elif kind == "x2":
            out.append("\\X2\\" + "".join(f"{ord(c):04X}" for c in chars) + "\\X0\\")
        else:
            out.append("\\X4\\" + "".join(f"{ord(c):08X}" for c in chars) + "\\X0\\")
    out.append("'")
    return "".join(out)


def step_value(value: object) -> str:
    if value is None:
        return "$"
    if value is DERIVED:
        return "*"
    if isinstance(value, Ref):
        return f"#{value.id}"
    if isinstance(value, Enum):
        if not _ENUM.fullmatch(value.value):
            raise ValueError(f"Giá trị liệt kê không hợp lệ: {value.value!r}")
        return f".{value.value}."
    if isinstance(value, bool):
        return ".T." if value else ".F."
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)):
        return step_real(float(value))
    if isinstance(value, str):
        return step_string(value)
    if isinstance(value, Typed):
        return f"{value.type_name}({step_value(value.value)})"
    if isinstance(value, (list, tuple, np.ndarray)):
        return "(" + ",".join(step_value(v) for v in value) + ")"
    raise TypeError(f"Kiểu chưa hỗ trợ trong STEP: {type(value).__name__}")


def compress_guid(value: uuid.UUID) -> str:
    """UUID 128 bit thành GlobalId IFC 22 ký tự (ký tự đầu mang 2 bit, 21 ký tự sau mỗi ký tự 6 bit)."""
    number = value.int
    chars = []
    for _ in range(22):
        number, digit = divmod(number, 64)
        chars.append(_GUID_ALPHABET[digit])
    return "".join(reversed(chars))


class StepWriter:
    def __init__(self) -> None:
        self._lines: list[str] = []

    def add(self, name: str, *args: object) -> Ref:
        if not _NAME.fullmatch(name):
            raise ValueError(f"Tên thực thể không hợp lệ: {name!r}")
        ref = Ref(len(self._lines) + 1)
        self._lines.append(f"#{ref.id}={name}({','.join(step_value(a) for a in args)});")
        return ref

    def render(self, *, file_name: str, description: str) -> bytes:
        header = [
            "ISO-10303-21;",
            "HEADER;",
            f"FILE_DESCRIPTION(({step_string(description)}),'2;1');",
            f"FILE_NAME({step_string(file_name)},{step_string(TIMESTAMP)},(''),(''),'tcvn-copilot infra.ifc',"
            + "'tcvn-copilot','');",
            f"FILE_SCHEMA(('{SCHEMA}'));",
            "ENDSEC;",
            "DATA;",
        ]
        footer = ["ENDSEC;", "END-ISO-10303-21;", ""]
        return "\n".join(header + self._lines + footer).encode("ascii")


# ---------------------------------------------------------------------------------------------
# Tham số tuyến
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class HorizontalSegment:
    kind: str  # LINE, CIRCULARARC, CLOTHOID
    start: tuple[float, float]  # Đông, Bắc tuyệt đối
    direction: float  # radian, ngược chiều kim đồng hồ từ trục Đông
    start_radius: float  # dương: rẽ trái, âm: rẽ phải, 0: vô cực
    end_radius: float
    length: float
    sta_start: float


@dataclass(frozen=True)
class VerticalSegment:
    kind: str  # CONSTANTGRADIENT, PARABOLICARC
    sta_start: float
    length: float
    start_height: float
    start_gradient: float
    end_gradient: float


def _radius(curvature: float) -> float:
    return 1 / curvature if curvature else 0.0


def horizontal_segments(road: RoadModel) -> list[HorizontalSegment]:
    """Mỗi yếu tố bình đồ là một đoạn. Điểm đầu và hướng đầu tính bằng chính bộ hình học của dự án."""
    elements = road.alignment.horizontal
    segments = []
    try:
        for i, element in enumerate(elements):
            position, angle, _ = _state(road, element.sta_start)
            k, rate = _curvature(elements, i)
            if isinstance(element, Line):
                kind = "LINE"
            elif isinstance(element, Arc):
                kind = "CIRCULARARC"
            elif isinstance(element, Spiral):
                kind = "CLOTHOID"
            else:  # pragma: no cover - mô hình chỉ có ba loại
                raise IfcExportError(f"Yếu tố bình đồ chưa hỗ trợ: {element!r}")
            segments.append(
                HorizontalSegment(
                    kind=kind,
                    start=(float(position.real), float(position.imag)),
                    direction=angle % math.tau,
                    start_radius=_radius(k),
                    end_radius=_radius(k + rate * element.length),
                    length=element.length,
                    sta_start=element.sta_start,
                )
            )
    except ValueError as exc:
        raise IfcExportError(f"Bình đồ không hợp lệ: {exc}") from exc
    if any(s.length < 0 for s in segments):
        raise IfcExportError("Yếu tố bình đồ có chiều dài âm.")
    return segments


def vertical_segments(points: Sequence[VerticalPoint]) -> list[VerticalSegment]:
    """Đoạn dốc đều giữa các tiếp điểm và đường cong đứng parabol đối xứng quanh PVI (như `elev_at`)."""
    if len(points) < 2:
        return []
    if any(b.sta <= a.sta for a, b in itertools.pairwise(points)):
        raise IfcExportError("Lý trình PVI phải tăng dần.")
    grades = [(b.elev - a.elev) / (b.sta - a.sta) for a, b in itertools.pairwise(points)]
    segments: list[VerticalSegment] = []
    sta, height = points[0].sta, points[0].elev
    for i in range(1, len(points)):
        pvi, incoming = points[i], grades[i - 1]
        curve = (pvi.curve_length or 0) if i < len(points) - 1 else 0
        begin = pvi.sta - curve / 2
        tangent = begin - sta
        if tangent < -_ZERO_LENGTH:
            raise IfcExportError(f"Đường cong đứng tại lý trình {pvi.sta:g} chồng lên đoạn trước.")
        if tangent > _ZERO_LENGTH:
            segments.append(VerticalSegment("CONSTANTGRADIENT", sta, tangent, height, incoming, incoming))
        if curve > 0:
            start_height = pvi.elev - incoming * curve / 2
            segments.append(VerticalSegment("PARABOLICARC", begin, curve, start_height, incoming, grades[i]))
            sta, height = pvi.sta + curve / 2, pvi.elev + grades[i] * curve / 2
        else:
            sta, height = pvi.sta, pvi.elev
    return segments


# ---------------------------------------------------------------------------------------------
# Dựng tệp IFC
# ---------------------------------------------------------------------------------------------


@dataclass
class IfcExport:
    data: bytes
    warnings: list[str] = field(default_factory=list)


def _compound_angle(degrees_value: float) -> list[int]:
    """Độ thập phân thành IfcCompoundPlaneAngleMeasure (độ, phút, giây, phần triệu giây), cùng dấu."""
    sign = -1 if degrees_value < 0 else 1
    micro = round(abs(degrees_value) * 3600 * 10**6)
    deg, rest = divmod(micro, 3600 * 10**6)
    minutes, rest = divmod(rest, 60 * 10**6)
    seconds, millionths = divmod(rest, 10**6)
    return [sign * deg, sign * minutes, sign * seconds, sign * millionths]


class _Builder:
    def __init__(self, infra: InfraModel, project_key: str | None) -> None:
        self.infra = infra
        self.w = StepWriter()
        self.warnings: list[str] = []
        self._key = project_key
        self._root = project_key or infra.project.name
        self._guids: set[str] = set()

    # -- tiện ích -------------------------------------------------------------------------
    def gid(self, key: str) -> str:
        guid = compress_guid(uuid.uuid5(_NAMESPACE, f"{self._root}|{key}"))
        if guid in self._guids:
            raise IfcExportError(f"Khóa đối tượng IFC bị trùng: {key}.")
        self._guids.add(guid)
        return guid

    def placement(self, relative_to: Ref | None) -> Ref:
        return self.w.add("IFCLOCALPLACEMENT", relative_to, self.identity)

    def rel(self, name: str, key: str, relating: Ref, related: list[Ref]) -> None:
        if not related:
            return
        if name in ("IFCRELAGGREGATES", "IFCRELNESTS"):
            self.w.add(name, self.gid(key), None, None, None, relating, related)
        else:  # quan hệ không gian: phần tử trước, cấu trúc sau
            self.w.add(name, self.gid(key), None, None, None, related, relating)

    def pset(self, key: str, objects: list[Ref], name: str, props: Iterable[tuple[str, Typed | list[Typed] | None]]) -> None:
        values = [
            self.w.add("IFCPROPERTYENUMERATEDVALUE" if isinstance(value, list) else "IFCPROPERTYSINGLEVALUE", label, None, value, None)
            for label, value in props
            if value is not None
        ]
        if not values or not objects:
            return
        pset = self.w.add("IFCPROPERTYSET", self.gid(f"{key}/pset/{name}"), None, name, None, values)
        self.w.add("IFCRELDEFINESBYPROPERTIES", self.gid(f"{key}/pset/{name}/rel"), None, None, None, objects, pset)

    def face_set(self, mesh: trimesh.Trimesh, shift: np.ndarray | None) -> Ref:
        vertices = np.asarray(mesh.vertices, dtype=float)
        if shift is not None:
            vertices = vertices + shift
        faces = np.asarray(mesh.faces, dtype=np.int64) + 1
        points = self.w.add("IFCCARTESIANPOINTLIST3D", [tuple(map(float, v)) for v in vertices], None)
        # Normals và Closed để `$` (tùy chọn).
        return self.w.add("IFCTRIANGULATEDFACESET", points, None, None, [tuple(map(int, f)) for f in faces], None)

    def shape(self, items: list[Ref]) -> Ref:
        representation = self.w.add("IFCSHAPEREPRESENTATION", self.body, "Body", "Tessellation", items)
        return self.w.add("IFCPRODUCTDEFINITIONSHAPE", None, None, [representation])

    # -- các phần --------------------------------------------------------------------------
    def build(self, ground: Ground, step: float, corridor: bool) -> IfcExport:
        infra, w = self.infra, self.w
        if not infra.alignments:
            raise IfcExportError("Mô hình chưa có tuyến nào.")
        roads = {entry.id: infra.road_view(entry.id) for entry in infra.alignments}
        first = roads[infra.alignments[0].id]
        try:
            start = first.alignment.start_station
            self.origin = np.array((*point_at(first, start), elev_at(first, start)))
        except ValueError as exc:
            raise IfcExportError(f"Không xác định được gốc đầu tuyến: {exc}") from exc

        zero = w.add("IFCCARTESIANPOINT", (0.0, 0.0, 0.0))
        self.identity = w.add("IFCAXIS2PLACEMENT3D", zero, None, None)
        context = w.add("IFCGEOMETRICREPRESENTATIONCONTEXT", None, "Model", 3, 1.0e-5, self.identity, None)
        self.body = w.add(
            "IFCGEOMETRICREPRESENTATIONSUBCONTEXT",
            "Body", "Model", DERIVED, DERIVED, DERIVED, DERIVED, context, None, Enum("MODEL_VIEW"), None,
        )
        metre = w.add("IFCSIUNIT", DERIVED, Enum("LENGTHUNIT"), None, Enum("METRE"))
        units = [
            metre,
            w.add("IFCSIUNIT", DERIVED, Enum("AREAUNIT"), None, Enum("SQUARE_METRE")),
            w.add("IFCSIUNIT", DERIVED, Enum("VOLUMEUNIT"), None, Enum("CUBIC_METRE")),
            w.add("IFCSIUNIT", DERIVED, Enum("PLANEANGLEUNIT"), None, Enum("RADIAN")),
        ]
        project = w.add(
            "IFCPROJECT",
            self.gid("project"),
            None,
            infra.project.name,
            "Xuất sơ bộ từ InfraModel, cần kỹ sư kiểm tra trước khi dùng.",
            None, None, None,
            [context],
            w.add("IFCUNITASSIGNMENT", units),
        )
        crs = infra.project.crs.strip()
        east, north, height = (float(v) for v in self.origin)
        if crs:
            target = w.add("IFCPROJECTEDCRS", crs, None, None, infra.project.vertical_datum, None, None, metre)
            w.add("IFCMAPCONVERSION", context, target, east, north, height, 1.0, 0.0, None)
        else:
            self.warnings.append(
                f"Không có hệ tọa độ: tọa độ IFC là cục bộ, gốc tại Đông {east:g}, Bắc {north:g}, cao độ {height:g}."
            )

        site_place = self.placement(None)
        latitude = longitude = None
        if crs:
            try:
                lon, lat = to_wgs84(crs, (east, north))
                latitude, longitude = _compound_angle(lat), _compound_angle(lon)
            except Exception:  # noqa: BLE001 - CRS lạ chỉ làm mất vĩ độ, kinh độ tham khảo
                self.warnings.append(f"Không đổi được gốc sang WGS84 theo {crs}, bỏ trống RefLatitude/RefLongitude.")
        site = w.add(
            "IFCSITE", self.gid("site"), None, infra.project.name, None, None, site_place, None,
            None, Enum("ELEMENT"), latitude, longitude, None, None, None,
        )
        self.rel("IFCRELAGGREGATES", "project/site", project, [site])

        alignments: dict[str, Ref] = {}
        for entry in infra.alignments:
            alignments[entry.id] = self.alignment(entry.id, entry.role, roads[entry.id])
        self.rel("IFCRELAGGREGATES", "project/alignments", project, list(alignments.values()))

        facilities: list[Ref] = []
        for entry in infra.alignments:
            facilities.append(self.road(entry.id, entry.role, roads[entry.id], site_place, alignments, step, corridor))
        for structure in infra.structures:
            if isinstance(structure, Bridge):
                facilities.append(self.bridge(structure, roads, site_place, alignments, ground, step))
        self.rel("IFCRELAGGREGATES", "site/facilities", site, facilities)
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", self._key or "").strip("_") or "infra"
        data = w.render(file_name=f"{name}.ifc", description="ViewDefinition [ReferenceView]")
        return IfcExport(data=data, warnings=self.warnings)

    def _shift(self, road: RoadModel) -> np.ndarray | None:
        """Độ dịch từ gốc lưới của một tuyến (đầu tuyến đó) sang gốc chung. Tuyến đầu không dịch."""
        start = road.alignment.start_station
        offset = np.array((*point_at(road, start), elev_at(road, start)))
        shift = offset - self.origin
        return None if not shift.any() else shift

    def alignment(self, key: str, role: str, road: RoadModel) -> Ref:
        w = self.w
        base = f"alignment/{key}"
        ref = w.add(
            "IFCALIGNMENT", self.gid(base), None, key, f"Vai trò: {role}", None, self.placement(None), None,
            Enum("NOTDEFINED"),
        )
        layouts: list[Ref] = []
        start_station = road.alignment.start_station

        horizontal = horizontal_segments(road)
        if not horizontal:
            raise IfcExportError(f"Tuyến {key} chưa có bình đồ.")
        last = horizontal[-1]
        end_sta = last.sta_start + last.length
        try:
            position, angle, _ = _state(road, end_sta)
        except ValueError as exc:
            raise IfcExportError(f"Bình đồ tuyến {key} không hợp lệ: {exc}") from exc
        layout = w.add("IFCALIGNMENTHORIZONTAL", self.gid(f"{base}/horizontal"), None, "Bình đồ", *[None] * 4)
        members = [self._horizontal(f"{base}/horizontal/{i}", f"H{i + 1}", seg) for i, seg in enumerate(horizontal)]
        # Đoạn cuối dài 0 đánh dấu điểm cuối tuyến theo khuyến nghị IFC 4.3.
        end = HorizontalSegment("LINE", (float(position.real), float(position.imag)), angle % math.tau,
                                0.0, 0.0, 0.0, end_sta)
        members.append(self._horizontal(f"{base}/horizontal/end", "Điểm cuối", end))
        self.rel("IFCRELNESTS", f"{base}/horizontal/nests", layout, members)
        layouts.append(layout)

        vertical = vertical_segments(road.alignment.vertical)
        if vertical:
            layout = w.add("IFCALIGNMENTVERTICAL", self.gid(f"{base}/vertical"), None, "Trắc dọc", *[None] * 4)
            members = [
                self._vertical(f"{base}/vertical/{i}", f"V{i + 1}", seg, start_station)
                for i, seg in enumerate(vertical)
            ]
            last = vertical[-1]
            end = VerticalSegment(
                "CONSTANTGRADIENT", last.sta_start + last.length, 0.0,
                road.alignment.vertical[-1].elev, last.end_gradient, last.end_gradient,
            )
            members.append(self._vertical(f"{base}/vertical/end", "Điểm cuối", end, start_station))
            self.rel("IFCRELNESTS", f"{base}/vertical/nests", layout, members)
            layouts.append(layout)
        else:
            self.warnings.append(f"Tuyến {key} thiếu trắc dọc, chưa xuất IfcAlignmentVertical.")
        self.rel("IFCRELNESTS", f"{base}/layouts", ref, layouts)

        referents = [self._referent(f"{base}/referent/start", "Lý trình đầu tuyến", road, start_station, "STATION")]
        # Theo tài liệu IFC 4.3, siêu cao dương ở đường cong rẽ phải và cùng dấu cho hai bên, còn `right_pct`
        # dương khi cao dần ra mép phải, nên bên phải đổi dấu.
        for i, row in enumerate(road.alignment.superelevation):
            for side, name, value in (("LEFT", "trái", row.left_pct), ("RIGHT", "phải", -row.right_pct)):
                key_ = f"{base}/referent/super/{i}/{side}"
                referents.append(self._referent(key_, f"Siêu cao {name} {i + 1}", road, row.sta, "SUPERELEVATIONEVENT"))
                self.pset(key_, referents[-1:], "Pset_Superelevation", [
                    ("Side", [Typed("IFCLABEL", side)]),
                    ("Superelevation", Typed("IFCRATIOMEASURE", value / 100 + 0.0)),
                    ("TransitionSuperelevation", [Typed("IFCLABEL", "LINEAR")]),
                ])
        self.rel("IFCRELNESTS", f"{base}/referents", ref, referents)
        if road.alignment.superelevation:
            self.pset(base, [ref], SUPER_PSET, [
                ("Quy ước dấu", Typed("IFCTEXT", "Dương ở đường cong rẽ phải, cùng dấu cho hai bên, theo tài liệu IFC 4.3"))
            ])
        # Mặt cắt điển hình không có trong tham số tuyến của IFC, ghi kèm để đọc lại được bằng bộ đọc của dự án.
        self.pset(base, [ref], SECTION_PSET, [
            (f"Mặt cắt {i}", Typed("IFCTEXT", section.model_dump_json()))
            for i, section in enumerate(road.typical_sections, start=1)
        ])
        return ref

    def _referent(self, key: str, name: str, road: RoadModel, sta: float, kind: str) -> Ref:
        """Mốc trên tuyến. Quy tắc HasPlacement của IfcPositioningElement: mốc phải có vị trí."""
        # Tuyến thiếu trắc dọc (đã cảnh báo) chỉ có vị trí mặt bằng, nên để ở cao độ gốc chung.
        z = elev_at(road, sta) if road.alignment.vertical else self.origin[2]
        shift = np.array((*point_at(road, sta), z)) - self.origin
        axes = self.identity
        if shift.any():
            axes = self.w.add("IFCAXIS2PLACEMENT3D", self.w.add("IFCCARTESIANPOINT", tuple(map(float, shift))), None, None)
        ref = self.w.add(
            "IFCREFERENT", self.gid(key), None, name, None, None,
            self.w.add("IFCLOCALPLACEMENT", None, axes), None, Enum(kind),
        )
        self.pset(key, [ref], "Pset_Stationing", [("Station", Typed("IFCLENGTHMEASURE", float(sta)))])
        return ref

    def _horizontal(self, key: str, name: str, seg: HorizontalSegment) -> Ref:
        w = self.w
        point = w.add("IFCCARTESIANPOINT", (seg.start[0] - self.origin[0], seg.start[1] - self.origin[1]))
        params = w.add(
            "IFCALIGNMENTHORIZONTALSEGMENT", None, None, point, seg.direction, seg.start_radius, seg.end_radius,
            seg.length, None, Enum(seg.kind),
        )
        return w.add("IFCALIGNMENTSEGMENT", self.gid(key), None, name, None, None, None, None, params)

    def _vertical(self, key: str, name: str, seg: VerticalSegment, start_station: float) -> Ref:
        w = self.w
        params = w.add(
            "IFCALIGNMENTVERTICALSEGMENT", None, None, seg.sta_start - start_station, seg.length,
            seg.start_height - self.origin[2], seg.start_gradient, seg.end_gradient, None, Enum(seg.kind),
        )
        return w.add("IFCALIGNMENTSEGMENT", self.gid(key), None, name, None, None, None, None, params)

    def road(
        self, key: str, role: str, road: RoadModel, site_place: Ref, alignments: dict[str, Ref], step: float,
        corridor: bool,
    ) -> Ref:
        w = self.w
        base = f"road/{key}"
        place = self.placement(site_place)
        ref = w.add(
            "IFCROAD", self.gid(base), None, f"Đường tuyến {key}", f"Vai trò: {role}", None, place, None,
            None, Enum("ELEMENT"), None,
        )
        self.rel("IFCRELREFERENCEDINSPATIALSTRUCTURE", f"{base}/alignment", ref, [alignments[key]])
        if not corridor:
            return ref
        if not road.typical_sections:
            self.warnings.append(f"Tuyến {key} chưa có mặt cắt điển hình, chưa xuất thân đường.")
            return ref
        try:
            built = corridor_meshes(road, None, step)
        except ValueError as exc:
            self.warnings.append(f"Tuyến {key}: không dựng được thân đường: {exc}")
            return ref
        if "taluy" in built.meshes and _NO_TALUY not in self.warnings:
            self.warnings.append(_NO_TALUY)
        # Cảnh báo về DEM và mái taluy không áp dụng vì mái taluy không được xuất.
        skipped = {_NO_DEM, _NO_HIT, DEM_WARNING}
        self.warnings.extend(f"Tuyến {key}: {m}" for m in sorted(built.warnings - skipped))
        shift = self._shift(road)
        elements = []
        for group, (entity, label) in _ROAD_GROUPS.items():
            mesh = built.meshes.get(group)
            if mesh is None:
                continue
            shape = self.shape([self.face_set(mesh, shift)])
            gid = self.gid(f"{base}/{group}")
            element_place = self.placement(place)
            predefined = Enum("NOTDEFINED")
            elements.append(w.add(entity, gid, None, label, None, None, element_place, shape, None, predefined))
        self.rel("IFCRELCONTAINEDINSPATIALSTRUCTURE", f"{base}/contains", ref, elements)
        return ref

    def bridge(
        self, bridge: Bridge, roads: dict[str, RoadModel], site_place: Ref, alignments: dict[str, Ref],
        ground: Ground, step: float,
    ) -> Ref:
        w = self.w
        base = f"bridge/{bridge.id}"
        place = self.placement(site_place)
        ref = w.add(
            "IFCBRIDGE", self.gid(base), None, bridge.id, f"Cầu trên tuyến {bridge.alignment_id}", None, place,
            None, None, Enum("ELEMENT"), None,
        )
        self.rel("IFCRELREFERENCEDINSPATIALSTRUCTURE", f"{base}/alignment", ref, [alignments[bridge.alignment_id]])
        self.pset(base, [ref], _PSET, [
            ("Lý trình đầu", Typed("IFCLENGTHMEASURE", bridge.sta_from)),
            ("Lý trình cuối", Typed("IFCLENGTHMEASURE", bridge.sta_to)),
            ("Số nhịp", Typed("IFCCOUNTMEASURE", len(bridge.spans))),
        ])
        try:
            built = bridge_meshes(self.infra, bridge.id, ground=ground, step=step)
        except (BridgeBuildError, ValueError) as exc:
            self.warnings.append(f"Cầu {bridge.id}: chưa xuất hình học: {exc}")
            return ref
        self.warnings.extend(f"Cầu {bridge.id}: {m}" for m in built.warnings)
        shift = self._shift(roads[bridge.alignment_id])

        def element(piece: BridgePiece, part_place: Ref, entity: str, name: str, object_type: str | None,
                    predefined: str, *extra: object) -> Ref:
            shape = self.shape([self.face_set(piece.mesh, shift)])
            return w.add(
                entity, self.gid(key(piece)), None, name, None, object_type,
                self.placement(part_place), shape, None, Enum(predefined), *extra,
            )

        def key(piece: BridgePiece) -> str:
            tail = "" if piece.part in ("", "stem") else f"/{piece.part}"
            return f"{base}/{piece.owner + '/' if piece.owner else ''}{piece.kind}/{piece.index}{tail}"

        def under(kind: str, index: int, part_place: Ref) -> list[Ref]:
            """Xà mũ, bệ và cọc của một trụ hoặc mố."""
            name = f"{'trụ' if kind == 'pier' else 'mố'} {index + 1}"
            found = []
            for p in built.pieces:
                if p.index != index:
                    continue
                if (p.kind, p.part) == (kind, "cap"):
                    found.append(element(p, part_place, "IFCBEAM", f"Xà mũ {name}", None, "PIERCAP"))
                elif (p.kind, p.owner) == ("footing", kind):
                    found.append(element(p, part_place, "IFCFOOTING", f"Bệ {name}", None, "NOTDEFINED"))
                elif (p.kind, p.owner) == ("pile", kind):
                    found.append(element(p, part_place, "IFCPILE", f"Nhóm cọc {name}", None, "NOTDEFINED", None))
            return found

        def part(key: str, name: str, predefined: str) -> tuple[Ref, Ref]:
            part_place = self.placement(place)
            part_ref = w.add(
                "IFCBRIDGEPART", self.gid(f"{base}/part/{key}"), None, name, None, None, part_place, None,
                None, Enum("PARTIAL"), Enum("NOTDEFINED"), Enum(predefined),
            )
            return part_ref, part_place

        parts: list[Ref] = []
        loose: list[Ref] = []
        decks = [p for p in built.pieces if p.kind == "deck"]
        if decks:
            deck_part, deck_place = part("superstructure", "Kết cấu nhịp", "SUPERSTRUCTURE")
            parts.append(deck_part)
            slabs = []
            starts = list(itertools.accumulate((s.length for s in bridge.spans), initial=bridge.sta_from))
            for piece in decks:
                span = bridge.spans[piece.index]
                entity, name = ("IFCBEAM", "Dầm và bản mặt cầu nhịp") if span.shape else ("IFCSLAB", "Bản mặt cầu nhịp")
                slab = element(piece, deck_place, entity, f"{name} {piece.index + 1}", None, "NOTDEFINED")
                slabs.append(slab)
                self.pset(f"{base}/deck/{piece.index}", [slab], _PSET, [
                    ("Lý trình đầu", Typed("IFCLENGTHMEASURE", starts[piece.index])),
                    ("Lý trình cuối", Typed("IFCLENGTHMEASURE", starts[piece.index + 1])),
                    ("Chiều dài nhịp", Typed("IFCLENGTHMEASURE", span.length)),
                    ("Loại dầm", Typed("IFCLABEL", span.girder_type)),
                    ("Chiều dày bản", Typed("IFCLENGTHMEASURE", span.deck_depth) if span.deck_depth else None),
                ])
            self.rel("IFCRELCONTAINEDINSPATIALSTRUCTURE", f"{base}/part/superstructure/contains", deck_part,
                     slabs + [element(p, deck_place, "IFCRAILING", f"Lan can {('trái', 'phải')[p.index]}", None, "GUARDRAIL")
                              for p in built.pieces if p.kind == "barrier"])

        for piece in built.pieces:
            if piece.kind == "pier" and piece.part == "stem":
                pier = bridge.piers[piece.index]
                part_ref, part_place = part(f"pier/{piece.index}", f"Trụ {piece.index + 1}", "PIER")
                item = element(piece, part_place, "IFCCOLUMN", f"Thân trụ {piece.index + 1}", None, "PIERSTEM")
                footprint = pier.footprint or (None, None)
                self.pset(f"{base}/pier/{piece.index}", [item], _PSET, [
                    ("Lý trình", Typed("IFCLENGTHMEASURE", pier.sta)),
                    ("Loại trụ", Typed("IFCLABEL", pier.type)),
                    ("Kích thước chân dọc tuyến", Typed("IFCLENGTHMEASURE", footprint[0]) if footprint[0] else None),
                    ("Kích thước chân ngang tuyến", Typed("IFCLENGTHMEASURE", footprint[1]) if footprint[1] else None),
                ])
            elif piece.kind == "abutment":
                abutment = bridge.abutments[piece.index]
                part_ref, part_place = part(f"abutment/{piece.index}", f"Mố {piece.index + 1}", "ABUTMENT")
                kind = ("USERDEFINED", abutment.type) if abutment.type.strip() else ("NOTDEFINED", None)
                item = element(piece, part_place, "IFCBUILDINGELEMENTPROXY", f"Thân mố {piece.index + 1}",
                               kind[1], kind[0])
                self.pset(f"{base}/abutment/{piece.index}", [item], _PSET, [
                    ("Lý trình", Typed("IFCLENGTHMEASURE", abutment.sta)),
                    ("Loại mố", Typed("IFCLABEL", abutment.type)),
                    ("Chiều dài", Typed("IFCLENGTHMEASURE", abutment.length) if abutment.length else None),
                ])
            elif piece.kind == "approach":
                approach = bridge.approaches[piece.index]
                fill = element(piece, place, "IFCEARTHWORKSFILL", f"Đoạn cầu dẫn {piece.index + 1}", None,
                               "EMBANKMENT")
                loose.append(fill)
                self.pset(f"{base}/approach/{piece.index}", [fill], _PSET, [
                    ("Lý trình đầu", Typed("IFCLENGTHMEASURE", approach.sta_from)),
                    ("Lý trình cuối", Typed("IFCLENGTHMEASURE", approach.sta_to)),
                    ("Loại", Typed("IFCLABEL", approach.type)),
                ])
                continue
            else:
                continue
            parts.append(part_ref)
            self.rel("IFCRELCONTAINEDINSPATIALSTRUCTURE", f"{base}/part/{piece.kind}/{piece.index}/contains",
                     part_ref, [item, *under(piece.kind, piece.index, part_place)])
        self.rel("IFCRELAGGREGATES", f"{base}/parts", ref, parts)
        self.rel("IFCRELCONTAINEDINSPATIALSTRUCTURE", f"{base}/contains", ref, loose)
        return ref


def build_ifc(
    infra: InfraModel,
    *,
    ground: Ground = None,
    project_key: str | None = None,
    step: float = 5.0,
    corridor: bool = True,
) -> IfcExport:
    """Dựng tệp IFC kèm cảnh báo. `project_key` (mã dự án) làm hạt giống GlobalId; thiếu thì dùng tên dự án.

    `ground`: cao độ đất nền như `build_bridge`; thiếu thì chỉ xuất bản mặt cầu.
    """
    if step <= 0 or not math.isfinite(step):
        raise IfcExportError("Bước lấy mẫu phải dương.")
    # Bộ dựng thân đường ghi cảnh báo vào mô hình, nên làm việc trên bản sao.
    return _Builder(infra.model_copy(deep=True), project_key).build(ground, step, corridor)


def export_ifc(infra: InfraModel, **options: object) -> bytes:
    """Byte của tệp IFC (STEP). Tùy chọn như `build_ifc`."""
    return build_ifc(infra, **options).data  # type: ignore[arg-type]
