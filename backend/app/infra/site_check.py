"""Kiểm cầu đã đặt với hiện trạng: nhà, tim đường và vật cản người dùng khai.

Nguyên tắc: không bịa cao độ. Nhà OSM chỉ có khoảng cao độ khi có thẻ `height` **và** biết cao độ chân
nhà trong đúng mốc cao độ của thiết kế. Số tầng không được quy đổi thành mét. DEM chỉ dùng khi là mô hình
mặt đất (`dtm`) và khai cùng mốc cao độ với thiết kế; người dùng cũng có thể nhập cao độ nền giả định.
"""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, FiniteFloat, model_validator
from pyproj import Transformer
from shapely.geometry import LineString, Polygon, box, shape
from shapely.ops import transform, unary_union

from app.drawing.geo import _transformer
from app.infra.bridge import build_bridge
from app.infra.clearance import Finding, Obstruction, bridge_parts, check
from app.infra.models import Bridge, InfraModel
from app.site import SiteProvider

DISCLAIMER = "Số đo hình học, chưa phải kết luận về tĩnh không hay tuân thủ tiêu chuẩn. Cần kỹ sư kiểm tra."
#: Nửa bề rộng dải dùng để đo tại tim đường (m). Không phải bề rộng đường.
ROAD_PROBE = 0.05
#: Lớp mỏng trên mặt nền đại diện cho mặt đường: trụ, mố, khối đắp đứng trên tim đường phải thành giao nhau.
_ROAD_DEPTH = 0.01
#: Hạn thời gian cho một lần kiểm (giây).
TIME_LIMIT = 20.0

type LonLat = tuple[Annotated[float, Field(ge=-180, le=180)], Annotated[float, Field(ge=-90, le=90)]]
type Kind = Literal["user", "building", "road"]


class UserObstruction(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    footprint: list[LonLat] = Field(min_length=3, max_length=500)
    z_min: FiniteFloat | None = None  # cao độ theo mốc của mô hình thiết kế
    z_max: FiniteFloat | None = None


class RequiredClearance(BaseModel):
    """Giá trị do người dùng nhập và chịu trách nhiệm về nguồn; hệ thống không có giá trị mặc định."""

    value_m: float = Field(gt=0, allow_inf_nan=False)
    source: str = Field(min_length=3, max_length=500)


class ClearanceRequest(BaseModel):
    obstructions: list[UserObstruction] = Field(default_factory=list, max_length=500)
    use_site: bool = True
    ground_m: FiniteFloat | None = None  # cao độ nền phẳng giả định
    required_clearance: RequiredClearance | None = None

    @model_validator(mode="after")
    def unique_ids(self) -> ClearanceRequest:
        ids = [o.id for o in self.obstructions]
        if len(ids) != len(set(ids)):
            raise ValueError("Mã vật cản bị trùng")
        return self


class ClearanceFinding(BaseModel):
    part_id: str
    obstruction_id: str
    kind: Kind
    label: str
    geometric_result: Literal["intersects", "no_intersection", "insufficient_data"]
    plan_overlap_m2: float
    vertical_overlap_m: float | None
    overlap_m3: float | None
    vertical_gap_m: float | None
    below_required: bool | None  # None: không nhập yêu cầu, hoặc không đo được khoảng hở
    lonlat: tuple[float, float]
    notes: list[str]


class ClearanceReport(BaseModel):
    findings: list[ClearanceFinding]
    counts: dict[str, int]
    checked: dict[str, int]  # số đối tượng đã xét theo loại
    warnings: list[str]
    required_clearance: RequiredClearance | None
    disclaimer: str = DISCLAIMER
    saved: bool = False  # đã ghi lại để đưa vào báo cáo


class ClearanceRecord(BaseModel):
    """Lần kiểm giao cắt gần nhất của một bản cầu, kèm đầu vào để đọc lại được kết quả."""

    checked_by: str
    checked_at: datetime
    placed_sha256: str  # của bản cầu đã đặt lúc kiểm; đặt lại cầu thì kết quả cũ
    request: ClearanceRequest
    report: ClearanceReport


def parse_height(value: Any) -> float | None:
    """Thẻ OSM `height`: số mét, có thể kèm đơn vị `m`. Đơn vị khác thì trả None, không đoán."""
    if isinstance(value, bool) or value is None:
        return None
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*m?\s*", str(value))
    height = float(match[1]) if match else 0.0
    return height if height > 0 else None


def _name(properties: dict[str, Any], fallback: str) -> str:
    return str(properties.get("name") or properties.get("highway") or properties.get("building") or fallback)


def _feature_id(feature: dict[str, Any], kind: str, index: int) -> str:
    properties = feature.get("properties") or {}
    value = feature.get("id") or properties.get("osm_id") or properties.get("id") or properties.get("@id")
    return f"{kind}/{value if value is not None else index}"


def _polygons(geometry: Any) -> list[Polygon]:
    parts = getattr(geometry, "geoms", [geometry])
    return [p for p in parts if isinstance(p, Polygon) and p.area > 0]


def _lines(geometry: Any) -> list[LineString]:
    parts = getattr(geometry, "geoms", [geometry])
    return [p for p in parts if isinstance(p, LineString) and p.length > 0]


class _Ground:
    def __init__(self, site: SiteProvider | None, datum: str | None, flat: float | None):
        self.flat = flat
        info = site.dem_info() if site else None
        self.site = site if info and info.surface == "dtm" and datum and info.vertical_datum == datum else None
        self.reason = ""
        if flat is None and self.site is None:
            if info is None:
                self.reason = "Không có DEM và chưa nhập cao độ nền: chỉ kiểm được mặt bằng với hiện trạng."
            else:
                self.reason = (
                    f"Không dùng DEM ({info.surface}, mốc {info.vertical_datum}) vì không phải mặt đất cùng mốc cao độ "
                    f"với thiết kế ({datum or 'chưa khai'}): chỉ kiểm được mặt bằng với hiện trạng."
                )

    def at(self, lon: float, lat: float) -> float | None:
        if self.flat is not None:
            return self.flat
        return self.site.sample_dem(lon, lat) if self.site else None


def check_site(
    infra: InfraModel,
    request: ClearanceRequest,
    site: SiteProvider | None,
) -> ClearanceReport:
    """Kiểm mọi cầu trong `infra` (bản đã đặt). `BridgeBuildError` được để cho bên gọi xử lý."""
    crs = infra.project.crs
    # Cùng phép chuyển VN-2000 ↔ WGS84 với bộ dựng cầu; dùng phép khác thì nhà và cầu lệch nhau.
    forward, back = _transformer(crs, True), _transformer(crs, False)
    ground = _Ground(site if request.use_site else None, infra.project.vertical_datum, request.ground_m)
    warnings: list[str] = []
    findings: list[ClearanceFinding] = []
    checked = {"user": 0, "building": 0, "road": 0}
    needs_ground = False
    deadline = time.monotonic() + TIME_LIMIT

    layers = {"building": None, "road": None}
    if request.use_site:
        if site is None:
            warnings.append("Chưa cấu hình gói hiện trạng: chỉ kiểm vật cản do người dùng nhập.")
        else:
            layers = {"building": site.read_osm("buildings"), "road": site.read_osm("roads")}
            for kind, text in (("building", "nhà"), ("road", "đường")):
                if layers[kind] is None:
                    warnings.append(f"Gói hiện trạng {site.manifest.package_id} không có lớp {text}: chưa kiểm loại này.")

    for bridge in (s for s in infra.structures if isinstance(s, Bridge)):
        build = build_bridge(infra, bridge.id, ground=request.ground_m)
        warnings += [w for w in build.warnings if w not in warnings]
        east0, north0 = forward.transform(build.origin[0], build.origin[1])

        def to_local(geometry: Any, project: Callable = forward.transform, e: float = east0, n: float = north0) -> Any:
            def move(xs: Any, ys: Any) -> Any:
                x, y = project(xs, ys)
                return x - e, y - n

            return transform(move, geometry)

        parts = bridge_parts(build, bridge.id)
        boxes = {key: mesh.bounds for key, mesh in parts.items()}
        if site is not None and request.use_site:
            for lon, lat in _corners(boxes, back, east0, north0):
                if not site.manifest.contains(lon, lat):
                    warnings.append(
                        f"Cầu {bridge.id} nằm (một phần) ngoài vùng phủ của gói hiện trạng {site.manifest.package_id}."
                    )
                    break

        # Đường dài được cắt về vùng quanh cầu để cao độ nền lấy ngay dưới cầu.
        zone = unary_union([box(low[0], low[1], high[0], high[1]) for low, high in boxes.values()])

        candidates: list[tuple[Kind, str, Obstruction, list[str]]] = []
        for item in request.obstructions:
            polygon = to_local(Polygon(item.footprint))
            if not polygon.is_valid or polygon.area <= 0:
                raise ValueError(f"{item.id}: đa giác mặt bằng không hợp lệ")
            candidates.append(("user", item.id, Obstruction(item.id, polygon, item.z_min, item.z_max), []))
        for index, feature in enumerate(layers["building"] or ()):
            properties = feature.get("properties") or {}
            for polygon in _polygons(shape(feature["geometry"])):
                local = to_local(polygon)
                if not _near(local, boxes):
                    continue
                height, notes = parse_height(properties.get("height")), []
                base = ground.at(*polygon.representative_point().coords[0])
                if height is None:
                    notes.append("Nhà không có thẻ chiều cao (mét); số tầng không được quy đổi.")
                needs_ground |= base is None
                known = height is not None and base is not None
                name = _feature_id(feature, "building", index)
                local = local if local.is_valid else local.buffer(0)
                candidates += [
                    ("building", _name(properties, name),
                     Obstruction(name, piece, base if known else None, base + height if known else None), notes)
                    for piece in _polygons(local)
                ]
        for index, feature in enumerate(layers["road"] or ()):
            properties = feature.get("properties") or {}
            for line in _lines(shape(feature["geometry"])):
                probe = to_local(line).buffer(ROAD_PROBE, cap_style="flat")
                if not _near(probe, boxes):
                    continue
                name = _feature_id(feature, "road", index)
                for piece in _polygons(probe.intersection(zone)):
                    base = ground.at(*_lonlat(piece, back, east0, north0))
                    needs_ground |= base is None
                    candidates.append((
                        "road", _name(properties, name),
                        Obstruction(name, piece, base, None if base is None else base + _ROAD_DEPTH),
                        ["Đo tại tim đường OSM; chưa có bề rộng và cao độ mặt đường thật."],
                    ))

        for kind in checked:
            checked[kind] += len({c[2].id for c in candidates if c[0] == kind})
        for kind, label, obstruction, notes in candidates:
            for part_id, mesh in parts.items():
                if not _near(obstruction.footprint, {part_id: boxes[part_id]}):
                    continue
                found = check(part_id, mesh, obstruction, deadline)
                if found.plan_overlap_m2 == 0:
                    continue
                findings.append(_row(found, kind, label, notes, request.required_clearance,
                                     _lonlat(obstruction.footprint, back, east0, north0)))

    if checked["road"]:
        warnings.append(
            "Đường chỉ được đo tại tim đường OSM, chưa có bề rộng. Trụ hoặc mố nằm trong mặt đường nhưng lệch khỏi tim "
            "sẽ không hiện trong bảng; hãy vẽ mặt đường làm vật cản để kiểm."
        )
    if needs_ground and ground.reason:
        warnings.append(ground.reason)
    if request.ground_m is not None:
        warnings.append(f"Dùng cao độ nền phẳng giả định {request.ground_m:g} m do người dùng nhập, không phải số đo thực địa.")
    order = {"intersects": 0, "insufficient_data": 1, "no_intersection": 2}
    findings.sort(key=lambda f: (order[f.geometric_result], f.vertical_gap_m if f.vertical_gap_m is not None else math.inf, f.obstruction_id))
    return ClearanceReport(
        findings=findings,
        counts={key: sum(f.geometric_result == key for f in findings) for key in order},
        checked=checked,
        warnings=warnings,
        required_clearance=request.required_clearance,
    )


def _row(
    found: Finding, kind: Kind, label: str, notes: list[str], required: RequiredClearance | None, lonlat: tuple[float, float]
) -> ClearanceFinding:
    below, gap = None, found.vertical_gap_m
    if kind == "road" and gap:
        gap = round(gap + _ROAD_DEPTH, 6)  # đo từ mặt nền, không phải từ đỉnh lớp mỏng
    if required is not None and gap is not None:
        below = found.geometric_result == "intersects" or gap < required.value_m
    return ClearanceFinding(
        part_id=found.pair[0],
        obstruction_id=found.pair[1],
        kind=kind,
        label=label,
        geometric_result=found.geometric_result,
        plan_overlap_m2=found.plan_overlap_m2,
        vertical_overlap_m=found.vertical_overlap_m,
        overlap_m3=found.overlap_m3,
        vertical_gap_m=gap,
        below_required=below,
        lonlat=lonlat,
        notes=notes + found.notes,
    )


def _near(footprint: Any, boxes: dict[str, Any]) -> bool:
    x0, y0, x1, y1 = footprint.bounds
    return any(x0 <= high[0] and x1 >= low[0] and y0 <= high[1] and y1 >= low[1] for low, high in boxes.values())


def _lonlat(footprint: Polygon, back: Transformer, east: float, north: float) -> tuple[float, float]:
    point = footprint.representative_point()
    lon, lat = back.transform(point.x + east, point.y + north)
    return lon, lat


def _corners(boxes: dict[str, Any], back: Transformer, east: float, north: float) -> list[tuple[float, float]]:
    return [
        back.transform(x + east, y + north)
        for low, high in boxes.values()
        for x in (low[0], high[0])
        for y in (low[1], high[1])
    ]
