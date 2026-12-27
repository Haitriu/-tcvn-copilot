"""Chỗ mặt cắt ngang thay đổi: mặt đường, cầu, trụ, mố và khối lượng phải cùng theo một mặt cắt."""

import numpy as np
import pytest
from app.drawing.buildings import pavement_m2
from app.drawing.corridor import corridor_meshes, edges_at, section_steps
from app.drawing.earthwork import earthwork
from app.drawing.models import Project, RoadModel, section_warnings
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.supplement import Supplement, apply_supplement
from app.infra.bridge import bridge_meshes
from app.infra.declare import BridgeForm, declare
from app.infra.long_section import long_section
from app.infra.section import cross_section

NORTH = 2_324_000


def _file(length: float, features: str = "") -> RoadModel:
    text = (
        '<LandXML xmlns="http://www.landxml.org/schema/LandXML-1.2"><Units><Metric linearUnit="meter"/></Units><Alignments>'
        f'<Alignment staStart="0"><CoordGeom><Line><Start>{NORTH} 585000</Start><End>{NORTH + length} 585000</End></Line></CoordGeom>'
        f"{features}</Alignment></Alignments></LandXML>"
    )
    project = Project(name="t", crs="EPSG:5897", design_speed_kmh=60, road_class="do_thi", terrain="dong_bang")
    return parse_landxml(text.encode(), project)


def _feature(start: float, end: float, slope: float = -2) -> str:
    values = {"staFrom": start, "staTo": end, "laneWidth": 3.5, "laneCount": 2, "laneSlope": slope, "shoulderWidth": 2.5,
              "medianWidth": 1, "cutSlope": "1:1", "fillSlope": "1:1.5"}  # fmt: skip
    return '<Feature code="TypicalSection">' + "".join(f'<Property label="{k}" value="{v}"/>' for k, v in values.items()) + "</Feature>"


def _road(length: float, section: dict, changes: list[dict] = [], z: float = 12) -> RoadModel:  # noqa: B006
    given = Supplement(section=section, section_changes=changes, profile={"z_start": z, "z_end": z})
    return apply_supplement(_file(length), given)


def _lanes(count: int, **more: object) -> dict:
    return {"lanes": count, "lane_width": 3.5, **more}


def _fill(parts: list[tuple[float, float, float, float]]) -> float:
    """Tính tay: đắp cao 2 m trên đất phẳng, mái 1:1,5; bề rộng đổi đều trong mỗi đoạn."""
    return sum((b - a) * (2 * (w0 + w1) / 2 + 1.5 * 4) for a, b, w0, w1 in parts)


@pytest.mark.parametrize(("changes", "parts"), [
    ([], [(0, 200, 7, 7)]),
    # Vịnh dừng xe 18 m nằm lọt giữa hai mốc 20 m.
    ([{"sta": 101, "right": _lanes(4)}, {"sta": 119}], [(0, 101, 7, 7), (101, 119, 17.5, 17.5), (119, 200, 7, 7)]),
    ([{"sta": 101, "lanes": 4}], [(0, 101, 7, 7), (101, 200, 28, 28)]),
    ([{"sta": 101, "lanes": 4, "taper": 9}], [(0, 101, 7, 7), (101, 110, 7, 28), (110, 200, 28, 28)]),
])  # fmt: skip
def test_earthwork_follows_every_section_change(changes: list[dict], parts: list[tuple]) -> None:
    road = _road(200, _lanes(1), [{**_lanes(1), **c} for c in changes])
    result = earthwork(road, lambda lon, lat: 10.0)
    assert result.fill_m3 == pytest.approx(_fill(parts), rel=1e-4)
    assert (result.cut_m3, result.covered_m) == (0, 200)
    assert pavement_m2(road) == pytest.approx(sum((b - a) * (w0 + w1) / 2 for a, b, w0, w1 in parts), rel=1e-3)


def _reach(mesh, north: float) -> tuple[float, float]:
    cut = mesh.section(plane_origin=[0, north, 0], plane_normal=[0, 1, 0]).vertices[:, 0]
    return float(cut.min()), float(cut.max())


def _bridge(road: RoadModel, **more: object):
    form = BridgeForm(id="C", sta_from=100, spans=[{"length": 40, "girder_type": "d", "deck_depth": 1.5}] * 2, ground_m=5,
                      abutment={"type": "U", "length": 3}, pier={"type": "p", "along": 1.5, "across": 3}, **more)  # fmt: skip
    infra, _ = declare(road, form, note="n")
    return infra, bridge_meshes(infra, "C", ground=5)


def test_abrupt_change_is_a_step_and_road_and_deck_agree() -> None:
    # Cầu từ 100 đến 180: mở rộng đúng đầu cầu, thu hẹp giữa nhịp hai, mở rộng lại đúng cuối cầu.
    road = _road(400, _lanes(1), [{"sta": 100, **_lanes(2)}, {"sta": 152, **_lanes(1)}, {"sta": 180, **_lanes(2)}], z=20)
    assert section_steps(road) == [100, 152, 180]
    infra, built = _bridge(road)
    surface = corridor_meshes(road).meshes["mat_duong"]
    decks = [p.mesh for p in built.pieces if p.kind == "deck"]
    for north in (100.01, 101, 104, 120, 139.9, 140.1, 151.9, 152.01, 153, 156, 179.9):
        half = 7 if north < 152 else 3.5
        deck = decks[north > 140]
        assert _reach(surface, north) == pytest.approx((-half, half), abs=1e-3), north
        assert _reach(deck, north) == pytest.approx((-half, half), abs=1e-3), north
    assert _reach(surface, 99.9) == pytest.approx((-3.5, 3.5), abs=1e-3)
    assert _reach(surface, 180.1) == pytest.approx((-7, 7), abs=1e-3)
    # Mố theo bề rộng phía cầu ở cả hai đầu.
    assert [round(float(np.ptp(p.mesh.vertices[:, 0])), 3) for p in built.pieces if p.kind == "abutment"] == [14, 7]
    assert edges_at(road, 100)[0][0] == edges_at(road, 100.01)[0][0] == 7
    drawn = cross_section(infra.road_view("A1"), 100).surface
    assert max(s.end[0] for s in drawn) == 7


def test_same_section_declared_twice_is_not_a_step() -> None:
    assert section_steps(_road(400, _lanes(1), [{"sta": 100, **_lanes(1)}])) == []
    assert section_steps(_road(400, _lanes(1), [{"sta": 100, "taper": 20, **_lanes(2)}])) == []


def test_pier_stands_under_the_girder_when_the_sides_differ() -> None:
    # Trái 3,5 m, phải 16 m: giữa mặt cầu lệch phải 6,25 m.
    road = _road(400, _lanes(1, right=_lanes(4, shoulder_width=2)), z=20)
    infra, built = _bridge(road)
    pier = next(p.mesh for p in built.pieces if p.kind == "pier")
    assert (pier.bounds[0][0], pier.bounds[1][0]) == pytest.approx((4.75, 7.75), abs=1e-3)
    view, bridge = infra.road_view("A1"), infra.structures[0]
    body = next(b for b in cross_section(view, 140, bridge, 5).bodies if b.kind == "pier")
    assert sorted({round(x, 3) for x, _ in body.outline}) == [4.75, 7.75]
    assert not next(b for b in long_section(view, bridge, 5).bodies if b.kind == "pier").cut  # tim tuyến không đi qua trụ
    assert next(b for b in long_section(view, bridge, 5, 6.25).bodies if b.kind == "pier").cut
    _, even = _bridge(_road(400, _lanes(2), z=20))
    pier = next(p.mesh for p in even.pieces if p.kind == "pier")
    assert (pier.bounds[0][0], pier.bounds[1][0]) == pytest.approx((-1.5, 1.5), abs=1e-3)


def test_overlapping_sections_are_reported() -> None:
    model = _file(1000, _feature(0, 600) + _feature(400, 1000))
    assert any("từ 400 đến 600 m" in w for w in model.source.warnings)
    assert section_warnings(_file(1000, _feature(0, 600) + _feature(600, 1000)).typical_sections) == []


def test_lanes_rising_to_both_edges_are_reported() -> None:
    assert not any("dấu" in w for w in _file(1000, _feature(0, 1000)).source.warnings)
    model = _file(1000, _feature(0, 500) + _feature(500, 1000, 2))
    assert any("từ 500 đến 1000 m" in w and "kiểm tra dấu" in w for w in model.source.warnings)
    lanes = [e for e in model.typical_sections[1].elements if e.name == "lan_xe"]
    lanes[0].side = "right"  # nghiêng một phía là chuyện thường
    assert section_warnings(model.typical_sections) == []
