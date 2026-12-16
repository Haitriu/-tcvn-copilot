from math import dist
from pathlib import Path

import numpy as np
import pytest
import rasterio
from app.drawing.geo import (
    DEM,
    alignment_geojson,
    check_in_vietnam,
    dem_height,
    from_wgs84,
    to_wgs84,
)
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.samples import DEFAULT_DIR
from pyproj import Geod


def test_vn2000_and_alignment() -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_mau.xml")
    crs = model.project.crs
    xy = (594138.857, 2278933.693)
    assert dist(xy, from_wgs84(crs, to_wgs84(crs, xy))) < 0.001
    line, posts = alignment_geojson(model, step=10)
    assert line.type == "LineString" and line.coordinates[0] == posts[0].coordinates
    assert Geod(ellps="WGS84").inv(*posts[0].coordinates, 105.905, 20.6)[2] < 1
    assert [p.station for p in posts] == list(range(0, 5001, 100))
    assert posts[1].label == "Km 0+100"
    assert not check_in_vietnam(line.coordinates)
    model.project.crs = "EPSG:32650"
    shifted, _ = alignment_geojson(model, step=100)
    assert "kiểm tra thô" in check_in_vietnam(shifted.coordinates)[0]


@pytest.mark.parametrize("xy", [(400000, 2500000), (500000, 2500000), (594138, 1000000)])
def test_round_trip_across_zone(xy: tuple[float, float]) -> None:
    assert dist(xy, from_wgs84(5897, to_wgs84(5897, xy))) < 0.001


def test_sample_dem() -> None:
    assert -10 < dem_height(105.905, 20.6) < 200
    assert dem_height(105.8, 20.6) is None


def test_bilinear_and_nodata(tmp_path: Path) -> None:
    path = tmp_path / "grid.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        crs="EPSG:4326",
        width=3,
        height=2,
        count=1,
        transform=rasterio.transform.from_origin(100, 20, 1, 1),
        dtype="int16",
        nodata=-999,
    ) as grid:
        grid.write(np.array([[1, 3, -999], [5, 7, 9]], dtype="int16"), 1)
    dem = DEM(path)
    assert dem(100.75, 19) == pytest.approx(3.5)
    assert dem(101.5, 19.5) == 3
    assert dem(102, 19) is None
