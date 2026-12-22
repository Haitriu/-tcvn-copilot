import json

import pytest
import shapely
from app.drawing.checks import GeoContext, evaluate, run_checks
from app.drawing.corridor import build_corridor
from app.drawing.geo import DEM, FakeDEM
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.rules import load_rules
from app.drawing.samples import DEFAULT_DIR

RULES = load_rules(allow_unverified=True)
GEO = [r for r in RULES if r.id.startswith("G-")]


@pytest.mark.parametrize("name", ["tuyen_sach.xml", "tuyen_mau.xml"])
def test_geo_samples(name: str) -> None:
    model = parse_landxml(DEFAULT_DIR / name)
    _, rows = build_corridor(model, DEM())
    ctx = GeoContext(
        cut_fill=rows,
        waterways=json.loads((DEFAULT_DIR / "osm_waterways.geojson").read_bytes()),
        roads=json.loads((DEFAULT_DIR / "osm_roads.geojson").read_bytes()),
    )
    findings = run_checks(model, RULES, allow_unverified=True, geo_context=ctx)
    # Cả hai bình đồ đều cắt Sông Nhuệ (OSM 483720017), kể cả tuyến sạch về H/V/X.
    if name == "tuyen_sach.xml":
        assert all(v.rule_id.startswith("G-") for v in findings)
    geo = [v for v in findings if v.rule_id.startswith("G-")]
    assert {v.rule_id for v in geo} == {"G-CUTFILL", "G-CROSS"}
    assert all(v.confidence == "needs_review" and v.severity == "info" for v in geo)
    cross = next(v for v in geo if "Sông Nhuệ" in v.explanation)
    assert cross.sta_from == cross.sta_to
    assert any("Cầu Giẽ" in v.explanation for v in geo)
    if name == "tuyen_mau.xml":
        assert cross.sta_from == pytest.approx(1788.43, abs=0.1)
        assert cross.geometry.coordinates[1][:2] == pytest.approx((105.92133916, 20.6035239), abs=1e-7)
    assert any("DEM" in v.explanation and v.measured.value > v.required.value for v in geo)


def test_missing_layers_and_wrong_zone() -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_sach.xml")
    result = evaluate(model, GEO, geo_context=GeoContext())
    assert not result.violations
    assert all(any(r.id in w for w in model.source.warnings) for r in GEO if r.id != "G-ROW")
    # Không có ranh giới thì chưa kiểm được, không được ghi là không thấy vi phạm.
    assert {o.rule_id: o.status for o in result.outcomes}["G-ROW"] == "insufficient_data"
    model.project.crs = "EPSG:32650"
    (issue,) = run_checks(model, GEO, allow_unverified=True, geo_context=GeoContext())
    assert issue.rule_id == "G-CRS"
    assert "khung bao" in issue.explanation and "tỉnh" not in issue.title


def test_limits_and_toes() -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_sach.xml")
    _, rows = build_corridor(model, FakeDEM(15), step=100)
    rule = next(r for r in GEO if r.id == "G-CUTFILL").model_copy(deep=True)
    rule.verified_by = "QA"
    rule.thresholds["100"] = {"cut_max": 1, "fill_max": 2}
    ctx = GeoContext(cut_fill=rows, row=shapely.box(105, 20, 106, 21))
    issues = run_checks(model, [rule], geo_context=ctx)
    assert {v.required.value for v in issues} == {1, 2}
    assert all(v.confidence == "needs_review" for v in issues)
    row_rule = next(r for r in GEO if r.id == "G-ROW")
    assert not run_checks(model, [row_rule], geo_context=ctx, allow_unverified=True)
    ctx.row = shapely.box(105, 20, 106, 20.60001)
    assert run_checks(model, [row_rule], geo_context=ctx, allow_unverified=True)[0].sta_from == 0


def test_cross_ignores_minor_features() -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_sach.xml")
    feature = {
        "type": "Feature",
        "properties": {"waterway": "stream", "highway": "residential"},
        "geometry": {"type": "LineString", "coordinates": [[105.906, 20.59], [105.906, 20.61]]},
    }
    layer = {"type": "FeatureCollection", "features": [feature]}
    ctx = GeoContext(waterways=layer, roads=layer)
    assert not run_checks(model, GEO, geo_context=ctx, allow_unverified=True)
    feature["properties"]["highway"] = "tertiary"
    (v,) = run_checks(model, GEO, geo_context=ctx, allow_unverified=True)
    assert v.rule_id == "G-CROSS" and 100 < v.sta_from < 110
