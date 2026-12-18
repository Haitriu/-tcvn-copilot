"""Kiểm kinh tuyến trục của hệ tọa độ so với tỉnh nơi tuyến đi qua (S1-08).

Chỉ là cảnh báo sơ bộ. Bảng kinh tuyến trục và ranh giới tỉnh là dữ liệu tham chiếu của S1-06, chưa được
người phụ trách duyệt phạm vi (#18), nên mặc định không bật. Bảng chỉ áp dụng cho bản đồ hành chính cấp
tỉnh, không tự suy ra hệ tọa độ của một hồ sơ thiết kế, và tuyến đi qua nhiều tỉnh không tự động là lỗi.
"""

import csv
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import shapely
from pyproj import CRS
from pyproj.exceptions import CRSError
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

_PCODE_KEYS = ("adm1_pcode", "ADM1_PCODE", "pcode", "PCODE")
TOLERANCE_DEG = 1e-6


class ProvinceDataError(ValueError):
    """Bảng hoặc ranh giới không đọc được hoặc không khớp nhau."""


def _normalize(pcode: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", unicodedata.normalize("NFC", pcode)).upper()


def central_meridian(crs: str | int) -> float | None:
    """Kinh tuyến gốc (độ) của hệ chiếu Transverse Mercator. None nếu không phải hoặc không đọc được."""
    try:
        operation = CRS.from_user_input(crs).coordinate_operation
    except CRSError:
        return None
    if operation is None or "transverse mercator" not in operation.method_name.lower():
        return None
    for param in operation.params:
        if param.name.lower() == "longitude of natural origin" and param.unit_name == "degree":
            return float(param.value)
    return None


@dataclass(frozen=True)
class Province:
    name: str
    pcode: str
    central_meridian_deg: float
    geometry: shapely.Geometry


@dataclass(frozen=True)
class Mismatch:
    province: str
    expected_deg: float
    actual_deg: float


class ProvinceChecker:
    def __init__(self, provinces: list[Province]) -> None:
        if not provinces:
            raise ProvinceDataError("Không có tỉnh nào để kiểm tra.")
        self.provinces = provinces
        self._tree = STRtree([p.geometry for p in provinces])

    @classmethod
    def load(cls, boundaries: Path, table: Path, pcode_property: str | None = None) -> "ProvinceChecker":
        try:
            with table.open(encoding="utf-8", newline="") as stream:
                rows = {
                    _normalize(r["boundary_hdx_pcode"]): r for r in csv.DictReader(stream) if r.get("boundary_hdx_pcode")
                }
            collection = json.loads(boundaries.read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError) as exc:
            raise ProvinceDataError(f"Không đọc được bảng hoặc ranh giới tỉnh: {exc}") from exc
        if not isinstance(collection, dict) or collection.get("type") != "FeatureCollection" or "crs" in collection:
            raise ProvinceDataError("Ranh giới tỉnh cần là GeoJSON FeatureCollection WGS84.")
        keys = (pcode_property,) if pcode_property else _PCODE_KEYS
        provinces: list[Province] = []
        for feature in collection.get("features", []):
            props = feature.get("properties") or {}
            raw = next((props[k] for k in keys if isinstance(props.get(k), str)), None)
            row = rows.get(_normalize(raw)) if raw else None
            if row is None:
                raise ProvinceDataError(f"Ranh giới có tỉnh không khớp bảng kinh tuyến trục: {raw!r}.")
            try:
                geometry = shape(feature["geometry"])
                degrees = float(row["central_meridian_deg"]) + float(row["central_meridian_min"]) / 60
            except (KeyError, ValueError, TypeError, AttributeError) as exc:
                raise ProvinceDataError(f"Dữ liệu tỉnh {raw!r} không hợp lệ.") from exc
            if geometry.is_empty or not geometry.is_valid:
                raise ProvinceDataError(f"Hình học tỉnh {raw!r} rỗng hoặc không hợp lệ.")
            provinces.append(Province(row["province"], raw, degrees, geometry))
        return cls(provinces)

    def province_at(self, lon: float, lat: float) -> Province | None:
        point = Point(lon, lat)
        for index in self._tree.query(point, predicate="intersects"):
            return self.provinces[int(index)]
        return None

    def mismatch(self, crs: str | int, lon: float, lat: float) -> Mismatch | None:
        """Khác kinh tuyến trục của bảng tại điểm này. None nếu khớp, ngoài mọi tỉnh hoặc CRS không xác định."""
        actual = central_meridian(crs)
        province = self.province_at(lon, lat)
        if actual is None or province is None:
            return None
        if abs(actual - province.central_meridian_deg) <= TOLERANCE_DEG:
            return None
        return Mismatch(province.name, province.central_meridian_deg, actual)
