"""Kiểm cầu đã đặt với hiện trạng: không bịa cao độ, đúng hệ trục, đúng nhãn."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.geo import to_wgs84
from app.infra.models import InfraModel
from app.infra.site_check import ClearanceRequest, check_site, parse_height
from app.site import FakeSiteProvider, SiteManifest
from app.site.package import DemInfo
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

FIXTURE = Path(__file__).resolve().parents[2] / "samples/drawing/s2-05-ngatu-so"
CASES = json.loads((FIXTURE / "cases.json").read_text(encoding="utf-8"))
EXPECTED = json.loads((FIXTURE / "expected.json").read_text(encoding="utf-8"))["expected_by_case"]
EAST, NORTH = CASES["frame"]["origin_east_north_m"]
DATUM = "moc-tong-hop"


def _model(datum: str | None = None) -> InfraModel:
    data = json.loads((FIXTURE / "bridge.infra.json").read_text(encoding="utf-8"))
    data["project"]["vertical_datum"] = datum
    return InfraModel.model_validate(data)


def _lonlat(x: float, y: float) -> list[float]:
    return list(to_wgs84("EPSG:5897", (EAST + x, NORTH + y)))


def _ring(x0: float, y0: float, x1: float, y1: float) -> list[list[float]]:
    return [_lonlat(x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]


def _asset(name: str) -> dict:
    return {"path": name, "sha256": "0" * 64, "source": "giả", "license": "giả", "received_at": "2026-12-22T00:00:00Z"}


def _site(*, buildings: list | None = None, roads: list | None = None, dem: tuple[str, str] | None = None,
          bbox: tuple = (105.81, 20.99, 105.83, 21.01), height: float = 1.0) -> FakeSiteProvider:
    osm = {k: tuple(v) for k, v in (("buildings", buildings), ("roads", roads)) if v is not None}
    manifest = SiteManifest(schema_version=1, package_id="gia", bbox=bbox,
                            osm={k: _asset(k + ".geojson") for k in osm} or {"rail": _asset("r.geojson")})
    info = DemInfo("EPSG:4326", (1, 1), None, dem[1], "m", dem[0]) if dem else None
    return FakeSiteProvider(manifest, osm, (lambda *_: height) if dem else None, info)


def _building(ring: list, **tags: object) -> dict:
    return {"type": "Feature", "id": "way/1", "properties": tags,
            "geometry": {"type": "Polygon", "coordinates": [[*ring, ring[0]]]}}


def _road(*points: list[float], **tags: object) -> dict:
    return {"type": "Feature", "properties": {"osm_id": 9, "highway": "primary", **tags},
            "geometry": {"type": "LineString", "coordinates": [list(p) for p in points]}}


@pytest.mark.parametrize("case", CASES["cases"], ids=lambda c: c["id"])
def test_user_obstructions_reproduce_the_independent_answer_key_through_wgs84(case: dict) -> None:
    low, high = case["obstruction"]["min"], case["obstruction"]["max"]
    request = ClearanceRequest(use_site=False, obstructions=[{
        "id": case["obstruction"]["id"], "footprint": _ring(low[0], low[1], high[0], high[1]),
        "z_min": low[2], "z_max": high[2]}])
    report = check_site(_model(), request, None)
    expected = EXPECTED[case["id"]]
    if expected["plan_overlap_m2"] == 0:
        assert report.findings == []  # tách mặt bằng: không có gì để báo
        return
    (found,) = report.findings
    assert [found.part_id, found.obstruction_id] == expected["pair"]
    assert found.geometric_result == expected["geometric_result"]
    for key in ("plan_overlap_m2", "vertical_overlap_m", "overlap_m3", "vertical_gap_m"):
        want = expected[key]
        assert getattr(found, key) == (None if want is None else pytest.approx(want, abs=1e-3))


def test_road_under_the_deck_measures_the_gap_only_with_a_ground_level() -> None:
    site = _site(roads=[_road(_lonlat(10, -400), _lonlat(10, 400), name="Đường thử")])
    unknown = check_site(_model(), ClearanceRequest(), site)
    assert [f.geometric_result for f in unknown.findings] == ["insufficient_data"]
    assert unknown.findings[0].vertical_gap_m is None
    assert any("chỉ kiểm được mặt bằng" in w for w in unknown.warnings)

    known = check_site(_model(), ClearanceRequest(ground_m=1.0), site)
    (found,) = known.findings
    assert found.kind == "road" and found.label == "Đường thử" and found.obstruction_id == "road/9"
    assert found.vertical_gap_m == pytest.approx(4.0, abs=1e-6)  # đáy bản 5 m trừ nền 1 m
    assert any("giả định 1 m" in w for w in known.warnings)
    lon, lat = _lonlat(10, 0)
    assert found.lonlat == (pytest.approx(lon, abs=1e-5), pytest.approx(lat, abs=3e-5))


def test_ground_under_a_long_road_is_sampled_at_the_bridge_not_at_the_road_middle() -> None:
    site = _site(roads=[_road(_lonlat(10, -5), _lonlat(10, 600))], dem=("dtm", DATUM))
    near = _lonlat(10, 0)[1]
    site = FakeSiteProvider(site.manifest, site.osm, lambda _lon, lat: 1.0 if abs(lat - near) < 1e-4 else 100.0, site.info)
    (found,) = check_site(_model(DATUM), ClearanceRequest(), site).findings
    assert found.vertical_gap_m == pytest.approx(4.0, abs=1e-6)


@pytest.mark.parametrize(
    ("dem", "datum", "used"),
    [(("dtm", DATUM), DATUM, True), (("dtm", "khac"), DATUM, False), (("dsm", DATUM), DATUM, False), (("dtm", DATUM), None, False)],
)
def test_dem_is_used_only_for_bare_ground_in_the_same_datum(dem: tuple, datum: str | None, used: bool) -> None:
    site = _site(roads=[_road(_lonlat(10, -50), _lonlat(10, 50))], dem=dem)
    report = check_site(_model(datum), ClearanceRequest(), site)
    assert (report.findings[0].geometric_result == "no_intersection") is used
    assert any("Không dùng DEM" in w for w in report.warnings) is not used


@pytest.mark.parametrize(
    ("tags", "result", "gap"),
    [
        ({"height": "10"}, "intersects", 0.0),
        ({"height": "3 m"}, "no_intersection", 1.0),
        ({"building:levels": "9"}, "insufficient_data", None),  # số tầng không đổi thành mét
        ({"height": "30 ft"}, "insufficient_data", None),
    ],
)
def test_building_height_comes_only_from_a_metric_height_tag(tags: dict, result: str, gap: float | None) -> None:
    site = _site(buildings=[_building(_ring(8, -1, 10, 1), **tags)])
    (found,) = check_site(_model(), ClearanceRequest(ground_m=1.0), site).findings
    assert (found.kind, found.geometric_result, found.vertical_gap_m) == ("building", result, gap and pytest.approx(gap, abs=1e-6) if gap else gap)


def test_required_clearance_is_only_what_the_user_typed() -> None:
    site = _site(roads=[_road(_lonlat(10, -50), _lonlat(10, 50))])
    plain = check_site(_model(), ClearanceRequest(ground_m=1.0), site)
    assert plain.findings[0].below_required is None and plain.required_clearance is None
    for value, below in ((3.9, False), (4.1, True)):
        request = ClearanceRequest(ground_m=1.0, required_clearance={"value_m": value, "source": "Nhiệm vụ thiết kế (giả)"})
        assert check_site(_model(), request, site).findings[0].below_required is below
    unknown = ClearanceRequest(required_clearance={"value_m": 4.1, "source": "Nhiệm vụ thiết kế (giả)"})
    assert check_site(_model(), unknown, site).findings[0].below_required is None  # thiếu cao độ thì không kết luận
    with pytest.raises(ValueError):
        ClearanceRequest(required_clearance={"value_m": 4.1, "source": ""})


def test_missing_layers_and_coverage_are_reported_not_treated_as_clean() -> None:
    outside = check_site(_model(), ClearanceRequest(), _site(buildings=[], bbox=(105.0, 20.0, 105.1, 20.1)))
    assert any("ngoài vùng phủ" in w for w in outside.warnings) and any("không có lớp đường" in w for w in outside.warnings)
    assert any("Chưa cấu hình gói" in w for w in check_site(_model(), ClearanceRequest(), None).warnings)
    assert "chưa phải kết luận" in outside.disclaimer


@pytest.mark.parametrize(("value", "metres"), [("12.5", 12.5), (7, 7.0), ("7 m", 7.0), ("7'", None), ("abc", None), (None, None), ("0", None), (True, None)])
def test_parse_height(value: object, metres: float | None) -> None:
    assert parse_height(value) == metres


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "clr", "contributor")
    with TestClient(create_app(settings)) as c:
        yield c


def test_api_needs_login_a_bridge_and_a_placement(client: TestClient) -> None:
    headers = login_headers(client, "clr")
    project = {"name": "Cầu thử", "crs": "EPSG:5897", "design_speed_kmh": 40, "terrain": "dong_bang"}
    key = client.post("/drawing/projects", headers=headers, json=project).json()["id"]
    url = f"/drawing/projects/{key}/clearance"
    assert client.post(url, json={}).status_code == 401
    assert client.post(url, headers=headers, json={}).status_code == 409  # chưa có mô hình
    client.put(f"/drawing/projects/{key}/infra", headers=headers, json=_model().model_dump(mode="json"))
    assert "đặt cầu" in client.post(url, headers=headers, json={}).json()["detail"]
    # Dời cầu 100 m về đông: vật cản ở chỗ mới mới giao.
    placed = client.post(f"/drawing/projects/{key}/infra/placement", headers=headers, json={
        "kind": "two_anchors", "crs": "EPSG:5897", "local": [[EAST, NORTH], [EAST + 20, NORTH]],
        "world": [_lonlat(100, 0), _lonlat(120, 0)]})
    assert placed.status_code == 200, placed.text
    body = {"obstructions": [
        {"id": "cu", "footprint": _ring(8, -1, 10, 1), "z_min": 4, "z_max": 5.5},
        {"id": "moi", "footprint": _ring(108, -1, 110, 1), "z_min": 4, "z_max": 5.5}]}
    response = client.post(url, headers=headers, json=body)
    assert response.status_code == 200, response.text
    data = response.json()
    assert [(f["obstruction_id"], f["geometric_result"]) for f in data["findings"]] == [("moi", "intersects")]
    assert data["findings"][0]["overlap_m3"] == pytest.approx(2.0, abs=1e-3)
    assert data["checked"]["user"] == 2 and data["counts"]["intersects"] == 1
    crossed = {"obstructions": [{"id": "x", "footprint": [_lonlat(0, 0), _lonlat(1, 1), _lonlat(1, 0), _lonlat(0, 1)]}]}
    assert client.post(url, headers=headers, json=crossed).status_code == 422
