"""Cảnh báo sơ bộ theo DEM, lớp OSM và ranh giới mặt bằng WGS84."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import groupby, pairwise
from typing import NamedTuple

import numpy as np
import shapely
from shapely.geometry import LineString, Point, shape

from app.drawing.corridor import DEM_WARNING, CutFill
from app.drawing.geo import XY, check_in_vietnam, in_vietnam, to_wgs84
from app.drawing.geo.provinces import ProvinceChecker, central_meridian
from app.drawing.geometry import point_at, sample_stations
from app.drawing.models import RoadModel
from app.drawing.report import format_station
from app.drawing.rules import Rule


class Finding(NamedTuple):
    start: float
    end: float
    value: float
    limit: float
    op: str = ">="
    detail: str = ""


@dataclass
class GeoContext:
    cut_fill: Sequence[CutFill] = ()
    waterways: dict | None = None
    roads: dict | None = None
    row: shapely.Geometry | None = None
    step: float = 5
    check_centerline: bool = False
    provinces: ProvinceChecker | None = None
    site_covers: bool = True  # gói hiện trạng phủ hết tuyến


def row_polygon(data: bytes) -> shapely.Geometry:
    """Chỉ nhận Polygon/MultiPolygon hoặc tập hợp các đa giác hợp lệ."""
    parts = shapely.get_parts(shapely.from_geojson(data))
    if not len(parts) or any(
        p.geom_type not in ("Polygon", "MultiPolygon") or p.is_empty or not p.is_valid for p in parts
    ):
        raise ValueError("Cần ranh giới đa giác hợp lệ.")
    area = shapely.union_all(parts)
    west, south, east, north = area.bounds
    if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
        raise ValueError("Ranh giới cần dùng WGS84.")
    return area


def geo_gap(model: RoadModel, rule: Rule, ctx: GeoContext) -> str | None:
    """Vì sao chưa thể nói "đạt" dù không thấy sai phạm: thiếu dữ liệu ở cả tuyến hoặc một phần tuyến."""
    if rule.id == "G-CUTFILL":
        limits = rule.thresholds.get(str(model.project.design_speed_kmh)) or {}
        if any(limits.get(key) is None for key in ("cut_max", "fill_max")):
            return "Thiếu ngưỡng đào hoặc đắp."
        if not ctx.cut_fill:
            return "Chưa có trắc dọc hoặc mặt cắt ngang để so với mặt đất."
        blank = sum(r["delta"] is None for r in ctx.cut_fill)
        if blank == len(ctx.cut_fill):
            return "Chưa có cao độ mặt đất ở khu vực này."
        return f"Chưa có cao độ mặt đất ở {blank} trên {len(ctx.cut_fill)} lý trình." if blank else None
    if rule.id == "G-ROW":
        if not ctx.cut_fill or any(r.get(k) is None for r in ctx.cut_fill for k in ("left_toe", "right_toe")):
            return "Chưa xác định được chân taluy trên cả tuyến, nên chưa biết nền đường có nằm trong ranh giới không."
        return None
    if rule.id == "G-CROSS":
        gone = [n for n, layer in (("sông, kênh", ctx.waterways), ("đường bộ", ctx.roads)) if not (layer or {}).get("features")]
        if gone:
            return f"Chưa có dữ liệu bản đồ về {' và '.join(gone)} ở khu vực này."
        return None if ctx.site_covers else "Dữ liệu bản đồ chưa phủ hết tuyến."
    return None


def _earthwork(rows: Sequence[CutFill], limits: dict) -> Iterator[Finding]:
    def exceeded(row: CutFill) -> str | None:
        delta = row["delta"]
        if delta is None:
            return None
        key = "fill_max" if delta > 0 else "cut_max"
        if limits.get(key) is not None and abs(delta) > limits[key]:
            return key
        return None

    # Gộp các mẫu liền nhau cùng loại, giữ chiều cao lớn nhất trên từng đoạn.
    for key, group in groupby(rows, exceeded):
        if key:
            span = list(group)
            value = max(abs(r["delta"]) for r in span)
            kind = "Đắp" if key == "fill_max" else "Đào"
            yield Finding(span[0]["sta"], span[-1]["sta"], value, limits[key], "<=", f"{kind}. {DEM_WARNING}")


_HIGHWAYS = {"tertiary", "secondary", "primary", "trunk", "motorway"}


def _crossings(
    stations: list[float], coords: list[XY], ctx: GeoContext, warnings: list[str]
) -> Iterator[Finding]:
    line = LineString(coords)
    # Khoảng cách dọc LineString dùng đơn vị độ. Nội suy riêng trên từng dây cung
    # để lấy lý trình mét, kể cả khi bước lấy mẫu thay đổi.
    distances = np.r_[0, np.cumsum(np.linalg.norm(np.diff(coords, axis=0), axis=1))]
    for key, layer in (("waterway", ctx.waterways), ("highway", ctx.roads)):
        label = "sông, kênh" if key == "waterway" else "đường bộ"
        if not layer or not layer.get("features"):
            warnings.append(f"G-CROSS thiếu lớp OSM {label}, bỏ qua lớp này.")
            continue
        for feature in layer["features"]:
            props = feature.get("properties") or {}
            kind = props.get(key)
            if not isinstance(kind, str):
                continue
            if key == "waterway":
                if kind not in ("river", "canal"):
                    continue
            elif kind.removesuffix("_link") not in _HIGHWAYS:
                continue
            geometry = feature.get("geometry")
            if not geometry or geometry.get("type") not in ("LineString", "MultiLineString"):
                warnings.append(f"G-CROSS bỏ qua đối tượng OSM {label} thiếu hình học đường.")
                continue
            obj = shape(geometry)
            if not obj.crosses(line):
                continue
            for hit in shapely.get_parts(line.intersection(obj)):
                if not isinstance(hit, Point):
                    continue
                sta = float(np.interp(line.project(hit), distances, stations))
                name = props.get("name") or {"canal": "kênh", "river": "sông"}.get(kind, f"đường {kind}")
                detail = f"{format_station(sta)} giao {name} (OSM). Cần xác minh công trình vượt."
                yield Finding(sta, sta, 1, 0, "=", detail)


def _central_meridian(
    stations: list[float], coords: list[XY], crs: str, checker: ProvinceChecker, warnings: list[str]
) -> Iterator[Finding]:
    if central_meridian(crs) is None:
        warnings.append("G-CRS không xác định được kinh tuyến trục của hệ tọa độ, bỏ qua so với bảng tỉnh.")
        return
    labelled = [(sta, checker.province_at(*xy), checker.mismatch(crs, *xy)) for sta, xy in zip(stations, coords)]
    outside = sum(province is None for _, province, _ in labelled)
    if outside:
        warnings.append(f"G-CRS có {outside} điểm lấy mẫu không thuộc tỉnh nào trong lớp ranh giới.")
    provinces = {p.name for _, p, _ in labelled if p is not None}
    if len(provinces) > 1:
        warnings.append("Tuyến đi qua nhiều tỉnh. Kinh tuyến trục khác nhau giữa các tỉnh không tự động là lỗi.")
    for found, group in groupby(labelled, lambda item: item[2]):
        if found is None:
            continue
        span = list(group)
        yield Finding(
            span[0][0],
            span[-1][0],
            found.actual_deg,
            found.expected_deg,
            "=",
            f"Kinh tuyến trục của hệ tọa độ là {found.actual_deg:g}° nhưng bảng QCVN 80:2024/BTNMT (Phụ lục B) "
            f"ghi {found.expected_deg:g}° cho {found.province}. Cảnh báo sơ bộ, cần xác nhận hệ tọa độ của hồ sơ.",
        )


def _boundary(ctx: GeoContext, warnings: list[str]) -> Iterator[Finding]:
    if ctx.row is None:
        warnings.append("G-ROW thiếu lớp ranh giới mặt bằng GeoJSON.")
        return
    if not ctx.cut_fill or any(r.get(k) is None for r in ctx.cut_fill for k in ("left_toe", "right_toe")):
        warnings.append("G-ROW bỏ qua chân taluy chưa xác định được từ DEM.")
    shapely.prepare(ctx.row)

    def outside(row: CutFill) -> bool:
        return any(
            xy is not None and not ctx.row.covers(Point(xy))
            for xy in (row.get("left_toe"), row.get("right_toe"))
        )

    for out, group in groupby(ctx.cut_fill, outside):
        if out:
            span = list(group)
            yield Finding(span[0]["sta"], span[-1]["sta"], len(span), 0, "=", "Chân taluy ngoài ranh giới.")


def geo_findings(model: RoadModel, rule: Rule, ctx: GeoContext) -> Iterator[Finding]:
    warnings = model.source.warnings
    if rule.id == "G-CUTFILL":
        limits = rule.thresholds.get(str(model.project.design_speed_kmh)) or {}
        if not ctx.cut_fill or any(r["delta"] is None for r in ctx.cut_fill):
            warnings.append("G-CUTFILL bỏ qua lý trình thiếu DEM hoặc cao độ thiết kế.")
        if any(limits.get(key) is None for key in ("cut_max", "fill_max")):
            warnings.append("G-CUTFILL bỏ qua phép so sánh thiếu ngưỡng đào hoặc đắp.")
        yield from _earthwork(ctx.cut_fill, limits)
    elif rule.id == "G-ROW":
        yield from _boundary(ctx, warnings)
        if ctx.check_centerline and ctx.row is not None:
            stations = sample_stations(model, ctx.step)
            coords = [to_wgs84(model.project.crs, point_at(model, s)) for s in stations]
            # Kiểm tra cả các khoảng giữa cọc khi vùng vẽ lõm hoặc có lỗ.
            spans = []
            for i, (a, b) in enumerate(pairwise(coords)):
                segment = LineString([a, b])
                if segment.length == 0 or ctx.row.covers(segment):
                    continue
                for part in shapely.get_parts(segment.difference(ctx.row)):
                    if part.length == 0:
                        continue

                    def station(p: tuple[float, float], line: LineString = segment, index: int = i) -> float:
                        fraction = line.project(Point(p), normalized=True)
                        return stations[index] + fraction * (stations[index + 1] - stations[index])

                    start, end = station(part.coords[0]), station(part.coords[-1])
                    if spans and abs(spans[-1][1] - start) < 1e-6:
                        spans[-1] = (spans[-1][0], end)
                    else:
                        spans.append((start, end))
            for start, end in spans:
                yield Finding(
                    start,
                    end,
                    end - start,
                    0,
                    "=",
                    f"Tim tuyến ngoài vùng người dùng khoanh khoảng {end - start:.1f} m.",
                )
    elif rule.id in ("G-CRS", "G-CROSS"):
        stations = sample_stations(model, ctx.step)
        coords = [to_wgs84(model.project.crs, point_at(model, s)) for s in stations]
        if rule.id == "G-CROSS":
            yield from _crossings(stations, coords, ctx, warnings)
            return
        if ctx.provinces is None:
            warnings.append("G-CRS chưa có ranh giới tỉnh, chỉ kiểm tra thô theo khung bao Việt Nam.")
        else:
            yield from _central_meridian(stations, coords, model.project.crs, ctx.provinces, warnings)
        issues = check_in_vietnam(coords)
        warnings.extend(issues)
        if issues:
            for out, group in groupby(zip(stations, coords), lambda pair: not in_vietnam(*pair[1])):
                if out:
                    span = list(group)
                    yield Finding(span[0][0], span[-1][0], len(span), 0, "=", issues[0])
