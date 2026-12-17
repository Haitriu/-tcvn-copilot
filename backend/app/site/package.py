"""Hợp đồng gói hiện trạng v1.

Mỗi gói có manifest JSON, lớp OSM GeoJSON WGS84 đã chuẩn hóa và GeoTIFF cục bộ.
Nguồn thô được lưu riêng; cung cấp đường dẫn tương đối tới các tệp bất biến.
"""

import hashlib
import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal, Protocol, Self

import rasterio
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from pyproj import Transformer
from rasterio.windows import Window
from shapely.geometry import shape

type OsmLayer = Literal["roads", "buildings", "rail", "waterways"]
type OsmFeatures = tuple[dict[str, Any], ...]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class SiteAsset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source: Text
    license: Text
    received_at: AwareDatetime
    data_at: AwareDatetime | None = None

    @field_validator("path")
    @classmethod
    def local_relative_path(cls, value: str) -> str:
        path = PurePosixPath(value)
        if (
            not path.parts
            or path.is_absolute()
            or set(path.parts) & {".."}
            or any(c in value for c in "\\:\0")
        ):
            raise ValueError("Đường dẫn tệp trong gói phải tương đối và cục bộ")
        return value


class DemAsset(SiteAsset):
    vertical_datum: Text
    unit: Literal["m"]
    surface: Literal["dtm", "dsm", "unknown"]


class SiteManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    package_id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    bbox: tuple[float, float, float, float]  # west, south, east, north · WGS84 lon/lat
    osm: dict[OsmLayer, SiteAsset] = Field(default_factory=dict)
    dem: DemAsset | None = None

    @model_validator(mode="after")
    def valid_package(self) -> Self:
        west, south, east, north = self.bbox
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("BBox WGS84 phải theo thứ tự tây, nam, đông, bắc")
        if not self.osm and self.dem is None:
            raise ValueError("Gói phải khai báo ít nhất một lớp dữ liệu")
        return self

    def contains(self, lon: float, lat: float) -> bool:
        west, south, east, north = self.bbox
        return west <= lon <= east and south <= lat <= north


@dataclass(frozen=True)
class DemInfo:
    crs: str
    resolution: tuple[float, float]  # đơn vị của CRS ngang, không phải đơn vị độ cao
    nodata: float | None
    vertical_datum: str
    unit: Literal["m"]
    surface: Literal["dtm", "dsm", "unknown"]


class SiteProvider(Protocol):
    @property
    def manifest(self) -> SiteManifest: ...

    def read_osm(self, layer: OsmLayer) -> OsmFeatures | None:
        """None: không có lớp. Tuple rỗng: lớp đã cung cấp, không có đối tượng."""
        ...

    def dem_info(self) -> DemInfo | None: ...

    def sample_dem(self, lon: float, lat: float) -> float | None:
        """Ô chứa điểm WGS84, không nội suy; None nếu thiếu DEM, ngoài phủ hoặc NoData."""
        ...


def _checked_path(root: Path, asset: SiteAsset, suffixes: set[str]) -> Path:
    path = (root / asset.path).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() not in suffixes or not path.is_file():
        raise ValueError(f"Tệp không hợp lệ trong gói: {asset.path}")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != asset.sha256:
            raise ValueError(f"SHA-256 không khớp: {asset.path}")
    return path


def _read_geojson(path: Path) -> OsmFeatures:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection" or "crs" in data:
        raise ValueError(f"Cần GeoJSON FeatureCollection WGS84: {path.name}")
    features = data.get("features")
    if not isinstance(features, list):
        raise TypeError(f"Thiếu mảng features: {path.name}")
    for feature in features:
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise ValueError(f"Feature GeoJSON không hợp lệ: {path.name}")
        geom = feature.get("geometry")
        if not isinstance(geom, dict):
            raise TypeError(f"Thiếu hình học OSM: {path.name}")
        west, south, east, north = shape(geom).bounds
        if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
            raise ValueError(f"Hình học rỗng hoặc ngoài WGS84: {path.name}")
    return tuple(features)


def _open_dem(path: Path):
    return rasterio.open(path, driver="GTiff")


class LocalSiteProvider:
    """Kiểm SHA-256 khi mở; không sửa tệp của lô trong khi nhà cung cấp còn dùng."""

    def __init__(self, manifest_path: Path):
        self.manifest = SiteManifest.model_validate_json(manifest_path.read_bytes())
        root = manifest_path.resolve().parent
        self._osm = {
            layer: _read_geojson(_checked_path(root, asset, {".geojson", ".json"}))
            for layer, asset in self.manifest.osm.items()
        }
        self._dem = None
        self._info = None
        self._transformer = None
        if asset := self.manifest.dem:
            self._dem = _checked_path(root, asset, {".tif", ".tiff"})
            with (
                rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_PAM_ENABLED="NO"),
                _open_dem(self._dem) as raster,
            ):
                if raster.crs is None or raster.count != 1:
                    raise ValueError("DEM cần có CRS ngang và đúng một dải")
                self._info = DemInfo(
                    raster.crs.to_string(),
                    raster.res,
                    raster.nodata,
                    asset.vertical_datum,
                    asset.unit,
                    asset.surface,
                )
                self._transformer = Transformer.from_crs("EPSG:4326", raster.crs, always_xy=True)

    def read_osm(self, layer: OsmLayer) -> OsmFeatures | None:
        return self._osm.get(layer)

    def dem_info(self) -> DemInfo | None:
        return self._info

    def sample_dem(self, lon: float, lat: float) -> float | None:
        if self._dem is None or self._transformer is None or not self.manifest.contains(lon, lat):
            return None
        x, y = self._transformer.transform(lon, lat)
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        with (
            rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_PAM_ENABLED="NO"),
            _open_dem(self._dem) as raster,
        ):
            row, col = raster.index(x, y)
            if not (0 <= row < raster.height and 0 <= col < raster.width):
                return None
            value = raster.read(1, window=Window(col, row, 1, 1), masked=True)[0, 0]
            if getattr(value, "mask", False):
                return None
            elevation = float(value) * raster.scales[0] + raster.offsets[0]
            return elevation if math.isfinite(elevation) else None


@dataclass(frozen=True)
class FakeSiteProvider:
    manifest: SiteManifest
    osm: Mapping[OsmLayer, OsmFeatures]
    elevation: Callable[[float, float], float | None] | None = None
    info: DemInfo | None = None

    def read_osm(self, layer: OsmLayer) -> OsmFeatures | None:
        return self.osm.get(layer)

    def dem_info(self) -> DemInfo | None:
        return self.info

    def sample_dem(self, lon: float, lat: float) -> float | None:
        if self.elevation is None or not self.manifest.contains(lon, lat):
            return None
        return self.elevation(lon, lat)
