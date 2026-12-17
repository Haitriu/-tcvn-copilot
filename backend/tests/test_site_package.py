import hashlib
import json

import numpy as np
import pytest
import rasterio
from app.site import FakeSiteProvider, LocalSiteProvider, SiteManifest
from pyproj import Transformer
from rasterio.transform import from_origin


def _asset(path):
    return {
        "path": path.name,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "source": "Dữ liệu giả",
        "license": "CC0-1.0",
        "received_at": "2026-12-17T00:00:00Z",
    }


@pytest.fixture
def package(tmp_path):
    roads = tmp_path / "roads.geojson"
    roads.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "id": "way/1",
                        "properties": {"highway": "primary"},
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[105.82, 21.0], [105.821, 21.001]],
                        },
                    }
                ],
            }
        )
    )
    dem = tmp_path / "elevation.tif"
    x, y = Transformer.from_crs(4326, 3857, always_xy=True).transform(105.82, 21.0)
    with rasterio.open(
        dem,
        "w",
        driver="GTiff",
        width=2,
        height=2,
        count=1,
        dtype="float32",
        crs="EPSG:3857",
        transform=from_origin(x - 5, y + 5, 10, 10),
        nodata=-9999,
    ) as dataset:
        dataset.write(np.array([[12.5, -9999], [15, 16]], dtype="float32"), 1)
    data = {
        "schema_version": 1,
        "package_id": "fake-hn",
        "bbox": [105.8, 20.98, 105.85, 21.02],
        "osm": {"roads": _asset(roads)},
        "dem": {**_asset(dem), "vertical_datum": "Mốc giả", "unit": "m", "surface": "dtm"},
    }
    manifest = tmp_path / "site.json"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    return manifest, data


def test_reads_local_roads_and_projected_dem(package):
    path, _ = package
    site = LocalSiteProvider(path)
    assert site.manifest.package_id == "fake-hn"
    assert site.read_osm("roads")[0]["id"] == "way/1"
    assert site.read_osm("rail") is None
    assert site.dem_info().crs == "EPSG:3857"
    assert site.dem_info().resolution == (10, 10)
    assert site.dem_info().vertical_datum == "Mốc giả"
    assert site.sample_dem(105.82, 21.0) == 12.5
    assert site.sample_dem(105.82009, 21.0) is None  # NoData
    assert site.sample_dem(105.83, 21.0) is None  # ngoài raster, trong bbox
    assert site.sample_dem(106, 21.0) is None  # ngoài bbox


def test_checksum_mismatch_rejected(package):
    path, _ = package
    (path.parent / "roads.geojson").write_text("{}")
    with pytest.raises(ValueError, match="SHA-256"):
        LocalSiteProvider(path)


@pytest.mark.parametrize(
    "value", ["../roads.geojson", "/tmp/roads.geojson", "https://example.invalid/a.geojson"]
)
def test_paths_remain_local(package, value):
    _, data = package
    data["osm"]["roads"]["path"] = value
    with pytest.raises(ValueError):
        SiteManifest.model_validate(data)


def test_requires_timezone_and_explicit_provenance(package):
    _, data = package
    data["osm"]["roads"]["received_at"] = "2026-12-17T00:00:00"
    with pytest.raises(ValueError):
        SiteManifest.model_validate(data)


def test_empty_coverage_is_not_unknown(package):
    _, data = package
    data.pop("dem")
    fake = FakeSiteProvider(SiteManifest.model_validate(data), {"roads": ()})
    assert fake.read_osm("roads") == ()
    assert fake.read_osm("buildings") is None
    assert fake.sample_dem(105.82, 21) is None
