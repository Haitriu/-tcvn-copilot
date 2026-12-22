"""Tọa độ dự án (Đông, Bắc) và WGS84 (kinh độ, vĩ độ)."""

from collections.abc import Iterable
from functools import lru_cache
from math import atan2, ceil, cos, degrees, floor, isfinite, radians
from pathlib import Path
from typing import Protocol

import rasterio
from pydantic import BaseModel
from pyproj import Transformer
from pyproj.exceptions import CRSError

from app.drawing.geometry import point_at, sample_stations
from app.drawing.models import LineString, RoadModel
from app.drawing.report import format_station

SAMPLE_DIR = Path(__file__).resolve().parents[4] / "samples/drawing"
DEFAULT_DEM = SAMPLE_DIR / "dem_demo.tif"
type XY = tuple[float, float]


@lru_cache(maxsize=64)
def _transformer(crs: str | int, reverse: bool) -> Transformer:
    code = str(crs).strip().upper().removeprefix("EPSG:")
    if not code.isdecimal():
        raise CRSError("Cần mã EPSG của dự án.")
    source, target = (4326, int(code)) if reverse else (int(code), 4326)
    return Transformer.from_crs(source, target, always_xy=True)


def to_wgs84(crs: str | int, xy: XY) -> XY:
    return _transformer(crs, False).transform(*xy, errcheck=True)


def from_wgs84(crs: str | int, lonlat: XY) -> XY:
    inverse = _transformer(crs, True)
    xy = inverse.transform(*lonlat, errcheck=True)
    # Phép đổi datum 2D bỏ thành phần độ cao. Bù một lần phần dư kinh, vĩ độ
    # của phép đổi thuận để hai chiều nhất quán ở mức dưới milimét.
    lon, lat = lonlat
    back_lon, back_lat = to_wgs84(crs, xy)
    return inverse.transform(lon + (lon - back_lon), lat + (lat - back_lat), errcheck=True)


def grid_convergence(crs: str | int, lonlat: XY) -> float:
    """Phương vị thật (độ, theo chiều kim đồng hồ) của trục Bắc lưới chiếu tại một điểm.

    GLB dùng trục Đông, Bắc của lưới chiếu, còn bản đồ dùng Bắc thật. Hà Nội lệch khoảng 0,3°, tức khoảng
    0,5 m trên mỗi 100 m, nên trình xem phải xoay mô hình theo góc này.
    """
    x, y = from_wgs84(crs, lonlat)
    lon, lat = to_wgs84(crs, (x, y + 100))
    return degrees(atan2((lon - lonlat[0]) * cos(radians(lonlat[1])), lat - lonlat[1]))


class KmPost(BaseModel):
    station: float
    label: str
    coordinates: XY


def alignment_geojson(model: RoadModel, step: float = 5) -> tuple[LineString, list[KmPost]]:
    stations = sample_stations(model, step)

    def position(s: float) -> XY:
        return to_wgs84(model.project.crs, point_at(model, s))

    start, end = stations[0], stations[-1]
    # Tránh cấp phát không giới hạn nếu tệp có chiều dài bất thường.
    interval = 100 * max(1, ceil((end - start) / 10_000_000))
    if interval > 100:
        model.source.warnings.append(f"Tuyến quá dài, chỉ hiển thị cọc cách nhau {interval} m.")
    posts = sorted({start, end, *range(ceil(start / interval) * interval, floor(end) + 1, interval)})
    return (
        LineString(type="LineString", coordinates=[position(s) for s in stations]),
        [KmPost(station=s, label=format_station(s), coordinates=position(s)) for s in posts],
    )


def in_vietnam(lon: float, lat: float) -> bool:
    """Chỉ kiểm tra thô theo khung bao, không xác định địa giới hành chính."""
    return 102.1 <= lon <= 109.5 and 8.4 <= lat <= 23.4


def check_in_vietnam(coords: Iterable[XY]) -> list[str]:
    if any(not in_vietnam(lon, lat) for lon, lat in coords):
        return ["Tuyến nằm ngoài khung bao Việt Nam (kiểm tra thô), hãy kiểm tra lại mã EPSG."]
    return []


class HeightSource(Protocol):
    def __call__(self, lon: float, lat: float) -> float | None: ...


class FakeDEM:
    def __init__(self, height: float | None) -> None:
        self.height = height

    def __call__(self, lon: float, lat: float) -> float | None:
        return self.height


class DEM:
    """Đọc một ô GeoTIFF cục bộ, nội suy theo tâm pixel, giữ nguyên giá trị ở mép."""

    def __init__(self, path: str | Path = DEFAULT_DEM) -> None:
        with rasterio.open(Path(path), driver="GTiff") as src:
            if src.crs != rasterio.crs.CRS.from_epsg(4326):
                raise ValueError("DEM cần dùng EPSG:4326.")
            self._inverse = ~src.transform
            self._data = src.read(1, masked=True, out_dtype="float64").filled(float("nan"))

    def dem_height(self, lon: float, lat: float) -> float | None:
        x, y = self._inverse @ (lon, lat)
        rows, cols = self._data.shape
        if not (0 <= x < cols and 0 <= y < rows):
            return None
        x = min(max(x - 0.5, 0), cols - 1)
        y = min(max(y - 0.5, 0), rows - 1)
        i, j = floor(x), floor(y)
        dx, dy = x - i, y - j
        z = 0.0
        for col, wx in ((i, 1 - dx), (i + 1, dx)):
            for row, wy in ((j, 1 - dy), (j + 1, dy)):
                if wx and wy:
                    z += float(self._data[row, col]) * wx * wy
        return z if isfinite(z) else None

    __call__ = dem_height


@lru_cache(maxsize=1)
def _sample_dem() -> DEM:
    return DEM()


def dem_height(lon: float, lat: float) -> float | None:
    return _sample_dem()(lon, lat)
