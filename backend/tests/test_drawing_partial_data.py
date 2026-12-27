"""Thiếu dữ liệu ở một phần tuyến: luật không được báo đạt, và mọi mô hình 3D vẫn phải khớp vị trí nhau."""

import io

import numpy as np
import pytest
import shapely
import trimesh
from app.drawing.checks import evaluate
from app.drawing.checks.geographic import GeoContext
from app.drawing.corridor import CutFill, build_corridor, corridor_origin
from app.drawing.geo import from_wgs84
from app.drawing.models import Project, RoadModel, VerticalPoint
from app.drawing.parsers.ifc import parse_ifc
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.rules import load_rules
from app.drawing.samples import build_model
from app.infra.declare import BridgeForm, declare
from app.infra.ifc import export_ifc
from app.infra.studio import studio_model

RULES = load_rules(allow_unverified=True)
VERTICAL = {"V-GMAX", "V-GLEN", "V-RCREST", "V-RSAG"}
SECTION = {"X-LANE", "X-COUNT", "X-SHOULDER", "X-MEDIAN"}
EAST, NORTH = 585_000, 2_324_000


def _run(model: RoadModel, ctx: GeoContext | None = None) -> dict[str, tuple[str, str]]:
    return {o.rule_id: (o.status, o.reason) for o in evaluate(model, RULES, geo_context=ctx).outcomes}


def _passed(model: RoadModel, names: set[str]) -> set[str]:
    return {k for k, (status, _) in _run(model).items() if status == "pass"} & names


def test_whole_route_covered_still_passes() -> None:
    assert _passed(build_model(clean=True), VERTICAL | SECTION) == VERTICAL | SECTION


@pytest.mark.parametrize(("first", "last", "hole"), [(0, 2600, "từ 2600 đến 5000 m"), (60, 5000, "từ 0 đến 60 m")])
def test_profile_of_part_of_the_route_is_not_a_pass(first: float, last: float, hole: str) -> None:
    model = build_model(clean=True)
    model.alignment.vertical = [VerticalPoint(sta=first, elev=5), VerticalPoint(sta=last, elev=5 + (last - first) / 100)]
    assert _passed(model, VERTICAL) == set()
    assert hole in _run(model)["V-GMAX"][1]
    assert _passed(model, SECTION) == SECTION
    # Chỗ có số liệu mà sai thì vẫn báo sai.
    model.alignment.vertical[1].elev = 5 + (last - first) / 10
    assert _run(model)["V-GMAX"][0] == "fail"


def test_sections_with_a_hole_are_not_a_pass() -> None:
    model = build_model(clean=True)
    whole = model.typical_sections[0]
    model.typical_sections = [
        whole.model_copy(update={"sta_from": 3000, "sta_to": 5000}), whole.model_copy(update={"sta_from": 0, "sta_to": 2000}),
    ]
    assert _passed(model, SECTION) == set()
    assert "từ 2000 đến 3000 m" in _run(model)["X-LANE"][1]
    model.typical_sections[1].sta_to = 2999.8  # lệch do làm tròn
    assert _passed(model, SECTION) == SECTION


def _rows(*deltas: float | None) -> list[CutFill]:
    toe = (105.9, 20.6)
    return [CutFill(sta=i * 100.0, elev=5, dem=None if d is None else 5 - d, delta=d, left_toe=toe, right_toe=toe)
            for i, d in enumerate(deltas)]  # fmt: skip


def test_ground_rules_need_ground_data() -> None:
    model = build_model(clean=True)

    def cut_fill(ctx: GeoContext) -> tuple[str, str]:
        return _run(model, ctx)["G-CUTFILL"]

    assert cut_fill(GeoContext(cut_fill=_rows(1, 1, 1)))[0] == "pass"
    assert cut_fill(GeoContext(cut_fill=_rows(None, None))) == ("insufficient_data", "Chưa có cao độ mặt đất ở khu vực này.")
    assert "1 trên 3 lý trình" in cut_fill(GeoContext(cut_fill=_rows(1, None, 1)))[1]
    assert cut_fill(GeoContext())[0] == "insufficient_data"
    assert cut_fill(GeoContext(cut_fill=_rows(None, 90)))[0] == "fail"

    zone = shapely.box(105, 20, 107, 22)
    rows = _rows(1, 1)
    assert _run(model, GeoContext(cut_fill=rows, row=zone))["G-ROW"][0] == "pass"
    rows[0]["left_toe"] = None
    assert _run(model, GeoContext(cut_fill=rows, row=zone))["G-ROW"][0] == "insufficient_data"


def test_crossings_need_both_map_layers_over_the_whole_route() -> None:
    far = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"waterway": "river", "highway": "primary"},
        "geometry": {"type": "LineString", "coordinates": [[100, 10], [100, 11]]},
    }]}  # fmt: skip
    model = build_model(clean=True)

    def crossing(**given: object) -> tuple[str, str]:
        return _run(model, GeoContext(**given))["G-CROSS"]

    assert crossing(waterways=far, roads=far)[0] == "pass"
    status, reason = crossing(waterways=far, roads=None)
    assert status == "insufficient_data" and "đường bộ" in reason and "sông" not in reason
    assert crossing(waterways=far, roads=far, site_covers=False) == ("insufficient_data", "Dữ liệu bản đồ chưa phủ hết tuyến.")


def _late(first: float) -> RoadModel:
    """Tuyến thẳng hướng Bắc 1000 m, trắc dọc bắt đầu từ `first`."""
    values = {"staFrom": 0, "staTo": 1000, "laneWidth": 3.5, "laneCount": 2, "laneSlope": -2, "shoulderWidth": 2.5,
              "medianWidth": 1, "cutSlope": "1:1", "fillSlope": "1:1.5"}  # fmt: skip
    section = "".join(f'<Property label="{k}" value="{v}"/>' for k, v in values.items())
    text = (
        '<LandXML xmlns="http://www.landxml.org/schema/LandXML-1.2"><Units><Metric linearUnit="meter"/></Units><Alignments>'
        f'<Alignment staStart="0"><CoordGeom><Line><Start>{NORTH} {EAST}</Start><End>{NORTH + 1000} {EAST}</End></Line></CoordGeom>'
        f'<Profile><ProfAlign name="d"><PVI>{first} 20</PVI><PVI>1000 20</PVI></ProfAlign></Profile>'
        f'<Feature code="TypicalSection">{section}</Feature></Alignment></Alignments></LandXML>'
    )
    project = Project(name="t", crs="EPSG:5897", design_speed_kmh=60, road_class="do_thi", terrain="dong_bang")
    return parse_landxml(text.encode(), project)


def _north(vertices: np.ndarray, origin: tuple[float, float, float]) -> tuple[float, float]:
    base = from_wgs84("EPSG:5897", origin[:2])[1] - NORTH
    return base + vertices[:, 1].min(), base + vertices[:, 1].max()


@pytest.mark.parametrize("first", [0, 100])
def test_bridge_stays_at_its_station_when_the_profile_starts_late(first: float) -> None:
    road = _late(first)
    form = BridgeForm(id="C", sta_from=500, spans=[{"length": 40, "girder_type": "d", "deck_depth": 1.5}], ground_m=5)
    infra, built = declare(road, form, note="n")
    glb, _ = build_corridor(road)

    def reach(data: bytes, origin: tuple[float, float, float]) -> tuple[float, float]:
        scene = trimesh.load_scene(io.BytesIO(data), file_type="glb")
        return _north(np.vstack([g.vertices for g in scene.geometry.values()]), origin)

    assert reach(built.glb, built.origin) == pytest.approx((500, 540), abs=0.02)
    assert reach(glb, corridor_origin(road)) == pytest.approx((first, 1000), abs=0.02)
    studio = studio_model(infra, "C", 5)
    assert np.array([j.at[1] for j in studio.joints]) + _north(np.zeros((1, 3)), studio.origin)[0] == pytest.approx([500, 540], abs=0.02)
    again = parse_ifc(export_ifc(infra), road.project)
    assert again.alignment.horizontal[0].start == pytest.approx((EAST, NORTH), abs=1e-3)
    assert again.alignment.vertical[0].sta == first
