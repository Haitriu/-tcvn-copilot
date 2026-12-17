"""S1-07: G-CROSS dùng gói hiện trạng thay cho khung Hà Nam ghi cứng."""

import hashlib
import json
from pathlib import Path

from app.core.config import Settings
from app.drawing import pipeline
from app.drawing.samples import build_model
from app.drawing.sketch import Sketch
from app.site import FakeSiteProvider, LocalSiteProvider
from app.site.package import SiteManifest
from sqlalchemy.orm import Session

# Tuyến thẳng hướng Đông gần Ngã Tư Sở, dài khoảng 600 m, cắt hai đối tượng OSM dựng sẵn.
HANOI = [[105.8200, 21.0050], [105.8255, 21.0050]]
BBOX_HANOI = [105.815, 21.000, 105.835, 21.010]
BBOX_HA_NAM = [105.86, 20.55, 105.99, 20.66]


def _feature(coords: list[list[float]], **props: str) -> dict:
    return {"type": "Feature", "properties": props, "geometry": {"type": "LineString", "coordinates": coords}}


def _write(path: Path, features: list[dict]) -> dict:
    data = json.dumps({"type": "FeatureCollection", "features": features}).encode()
    path.write_bytes(data)
    return {
        "path": path.name,
        "sha256": hashlib.sha256(data).hexdigest(),
        "source": "Dữ liệu dựng cho test",
        "license": "Test",
        "received_at": "2026-12-17T00:00:00Z",
    }


def _package(
    directory: Path, bbox: list[float], *, waterways: bool = True, lat: tuple[float, float] = (21.000, 21.010)
) -> Path:
    """Đối tượng OSM nằm trong `lat`. Gói nhất quán thì `bbox` phải chứa chúng."""
    osm = {
        "roads": _write(
            directory / "roads.geojson",
            [_feature([[105.8225, lat[0]], [105.8225, lat[1]]], highway="primary", name="Đường thử")],
        )
    }
    if waterways:
        osm["waterways"] = _write(
            directory / "waterways.geojson",
            [_feature([[105.8245, lat[0]], [105.8245, lat[1]]], waterway="canal", name="Kênh thử")],
        )
    manifest = directory / "site.json"
    manifest.write_text(
        json.dumps({"schema_version": 1, "package_id": "thu-ha-noi", "bbox": bbox, "osm": osm}), encoding="utf-8"
    )
    return manifest


def _project(store: pipeline.LocalStorage, points: list[list[float]]) -> tuple[str, str]:
    key = pipeline.create(store, build_model().project)
    sketch = Sketch(source="map", points=points, confirmed=True, lanes=2, lane_width=3.75, z_start=7, z_end=8)
    revision = pipeline.upload(store, key, "s.json", sketch.model_dump_json().encode(), sketch=True)
    return key, revision


def _cross(result: pipeline.Result) -> list[str]:
    return [v.explanation for v in result.violations if v.rule_id == "G-CROSS"]


def test_route_inside_the_package_crosses_its_own_road_and_canal(tmp_path: Path) -> None:
    store = pipeline.LocalStorage(tmp_path / "store")
    key, revision = _project(store, HANOI)
    site = LocalSiteProvider(_package(tmp_path, BBOX_HANOI))
    result = pipeline.process_project(store, key, revision, site=site)
    found = _cross(result)
    assert any("Đường thử" in text for text in found) and any("Kênh thử" in text for text in found)
    assert not any("vùng phủ" in w for w in result.model.source.warnings)


def test_route_outside_the_package_is_reported_as_uncovered_with_the_package_name(tmp_path: Path) -> None:
    store = pipeline.LocalStorage(tmp_path / "store")
    key, revision = _project(store, HANOI)
    # Gói nhất quán về vùng Hà Nam: đối tượng và bbox cùng ở đó, tuyến ở Hà Nội thì không có dữ liệu.
    site = LocalSiteProvider(_package(tmp_path, BBOX_HA_NAM, lat=(20.58, 20.62)))
    result = pipeline.process_project(store, key, revision, site=site)
    assert _cross(result) == []
    assert any("ngoài vùng phủ" in w and "thu-ha-noi" in w for w in result.model.source.warnings)


def test_missing_layer_is_reported_not_treated_as_empty(tmp_path: Path) -> None:
    store = pipeline.LocalStorage(tmp_path / "store")
    key, revision = _project(store, HANOI)
    site = LocalSiteProvider(_package(tmp_path, BBOX_HANOI, waterways=False))
    result = pipeline.process_project(store, key, revision, site=site)
    assert any("Đường thử" in text for text in _cross(result))
    assert not any("Kênh thử" in text for text in _cross(result))
    assert any("thiếu lớp OSM sông" in w.lower() or "thiếu lớp OSM sông, kênh" in w for w in result.model.source.warnings)


def test_fake_provider_works_without_files(tmp_path: Path) -> None:
    manifest = SiteManifest.model_validate(
        {
            "schema_version": 1,
            "package_id": "gia",
            "bbox": BBOX_HANOI,
            "osm": {"roads": {
                "path": "r.geojson", "sha256": "0" * 64, "source": "x", "license": "x",
                "received_at": "2026-12-17T00:00:00Z",
            }},
        }
    )
    road = _feature([[105.8225, 21.000], [105.8225, 21.010]], highway="primary", name="Đường giả")
    site = FakeSiteProvider(manifest=manifest, osm={"roads": (road,)})
    store = pipeline.LocalStorage(tmp_path / "store")
    key, revision = _project(store, HANOI)
    assert any("Đường giả" in t for t in _cross(pipeline.process_project(store, key, revision, site=site)))


def test_default_site_is_the_ha_nam_sample_declared_as_data() -> None:
    site = LocalSiteProvider(pipeline.DEFAULT_SITE)
    assert site.manifest.package_id == "mau-ha-nam"
    assert tuple(site.manifest.bbox) == tuple(BBOX_HA_NAM)
    assert site.read_osm("roads") and site.read_osm("waterways")
    # Khung Hà Nam không còn nằm trong mã của pipeline.
    assert "105.86" not in Path(pipeline.__file__).read_text(encoding="utf-8")


def test_job_payload_can_point_at_another_package(tmp_path: Path, db: Session, settings: Settings) -> None:
    store = pipeline.LocalStorage(tmp_path / "store")
    key, revision = _project(store, HANOI)
    payload = {
        "root": str(store.root),
        "project_id": key,
        "revision": revision,
        "site_manifest": str(_package(tmp_path, BBOX_HANOI)),
    }
    assert pipeline.check_job(db, payload)["mode"] == "demo"
    assert any("Đường thử" in t for t in _cross(pipeline.result_for(store, key)))
    assert settings.drawing_site_manifest is None
