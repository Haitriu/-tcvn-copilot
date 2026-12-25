import re
from collections.abc import Iterator

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.buildings import pavement_m2
from app.drawing.checks import evaluate
from app.drawing.corridor import corridor_meshes
from app.drawing.earthwork import _half_width
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.rules import load_rules, rules_path
from app.drawing.samples import DEFAULT_DIR, build_model
from app.drawing.supplement import Supplement, apply_supplement, missing_parts
from fastapi.testclient import TestClient
from shapely.geometry import Polygon
from shapely.ops import unary_union
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

_FULL = (DEFAULT_DIR / "tuyen_sach.xml").read_text(encoding="utf-8")
_NO_SECTION = re.sub(r'<Feature code="TypicalSection">.*?</Feature>', "", _FULL, flags=re.DOTALL)
_BARE = re.sub(r"<Profile.*?</Profile>", "", _NO_SECTION, flags=re.DOTALL)
SECTION = {"lanes": 2, "lane_width": 3.5, "shoulder_width": 2.5, "median_width": 1, "crown_pct": 2}
PROFILE = {"z_start": 5, "z_end": 7, "points": [{"sta": 2500, "elev": 20, "curve_length": 300}]}


def _bare(sta: float = 0):
    """Tuyến thẳng 1.000 m không mặt cắt, không trắc dọc, lý trình đầu tùy chọn."""
    data = f"""<LandXML xmlns="http://www.landxml.org/schema/LandXML-1.2"><Units><Metric linearUnit="meter"/></Units>
    <Alignments><Alignment staStart="{sta}"><CoordGeom><Line><Start>2300000 500000</Start><End>2301000 500000</End></Line>
    </CoordGeom></Alignment></Alignments></LandXML>"""
    return parse_landxml(data.encode(), build_model(True).project)


def test_fills_only_what_is_missing_from_the_start_station() -> None:
    road = _bare(400)
    assert missing_parts(road) == ["section", "profile"]
    points = [{"sta": 500, "elev": 12, "curve_length": 100}]
    filled = apply_supplement(
        road, Supplement(section=SECTION, profile={"z_start": 5, "z_end": 7, "points": points})
    )
    assert missing_parts(filled) == [] and missing_parts(road) == ["section", "profile"]
    assert [(p.sta, p.elev, p.curve_length) for p in filled.alignment.vertical] == [(400, 5, None), (900, 12, 100), (1400, 7, None)]
    (section,) = filled.typical_sections
    assert (section.sta_from, section.sta_to) == (400, 1400)
    assert [(e.name, e.side, e.count, e.width, e.slope_pct) for e in section.elements] == [
        ("lan_xe", "both", 2, 3.5, -2),
        ("lan_dung_khan_cap", "both", None, 2.5, -2),
        ("dai_phan_cach", "center", None, 1, -2),
    ]
    text = " ".join(filled.source.warnings)
    assert "Thiếu mặt cắt" not in text and "Thiếu dữ liệu trắc dọc" not in text
    assert "người dùng khai" in text and "3,5 m" in text and "1:1,5" in text


def test_partial_supplement_keeps_the_other_warning() -> None:
    filled = apply_supplement(_bare(), Supplement(section=SECTION))
    assert missing_parts(filled) == ["profile"]
    assert any("Thiếu dữ liệu trắc dọc" in w for w in filled.source.warnings)


def test_plan_only_warning_goes_away_only_when_everything_is_declared() -> None:
    road = _bare()
    road.source.warnings.append("DXF chỉ có bình đồ: chưa kiểm trắc dọc và mặt cắt")

    def warned(**given: dict) -> bool:
        return any("chỉ có bình đồ" in w for w in apply_supplement(road, Supplement(**given)).source.warnings)

    assert warned(section=SECTION) and warned(profile={"z_start": 1, "z_end": 2})
    assert not warned(section=SECTION, profile={"z_start": 1, "z_end": 2})


def test_crown_falls_to_both_edges_in_the_surface() -> None:
    given = Supplement(section={"lanes": 1, "lane_width": 4, "crown_pct": 2.5}, profile={"z_start": 10, "z_end": 10})
    mesh = corridor_meshes(apply_supplement(_bare(), given), None).meshes["mat_duong"]
    x, z = mesh.vertices[:, 0], mesh.vertices[:, 2]
    assert z[abs(x) < 1e-6] == pytest.approx(0)
    assert z[x > 3.9] == pytest.approx(-0.1) and z[x < -3.9] == pytest.approx(-0.1)


def test_existing_numbers_in_the_drawing_are_never_replaced() -> None:
    full = parse_landxml(_FULL.encode())
    with pytest.raises(ValueError, match="đã có mặt cắt ngang"):
        apply_supplement(full, Supplement(section=SECTION))
    with pytest.raises(ValueError, match="đã có trắc dọc"):
        apply_supplement(parse_landxml(_NO_SECTION.encode()), Supplement(section=SECTION, profile=PROFILE))
    with pytest.raises(ValueError, match="Cần khai"):
        Supplement()


def test_superelevation_table_wins_over_declared_crown() -> None:
    curve = """</CoordGeom><Superelevation><BeginRunoffSta>800</BeginRunoffSta><FullSuperSta>1020</FullSuperSta>
    <FullSuperelev>5</FullSuperelev><RunoffSta>1420</RunoffSta><StartofRunoutSta>1640</StartofRunoutSta></Superelevation>"""
    road = parse_landxml(_NO_SECTION.replace("</CoordGeom>", curve, 1).encode())
    assert road.alignment.superelevation
    filled = apply_supplement(road, Supplement(section=SECTION))
    assert filled.alignment.superelevation == road.alignment.superelevation
    assert any("bảng siêu cao" in w and "không được dùng" in w for w in filled.source.warnings)


CHANGES = [
    {"sta": 300, "lanes": 3, "lane_width": 3.5, "shoulder_width": 2.5, "median_width": 1},
    {"sta": 700.5, "lanes": 2, "lane_width": 3.75, "median_width": 1},
]


def test_section_changes_cover_the_route_without_gaps() -> None:
    filled = apply_supplement(_bare(400), Supplement(section=SECTION, section_changes=CHANGES))
    parts = filled.typical_sections
    assert [(s.sta_from, s.sta_to) for s in parts] == [(400, 700), (700, 1100.5), (1100.5, 1400)]
    assert [[(e.name, e.count, e.width) for e in s.elements if e.side == "both"] for s in parts] == [
        [("lan_xe", 2, 3.5), ("lan_dung_khan_cap", None, 2.5)],
        [("lan_xe", 3, 3.5), ("lan_dung_khan_cap", None, 2.5)],
        [("lan_xe", 2, 3.75)],
    ]
    assert all(e.slope_pct == -2 for s in parts for e in s.elements)  # dốc ngang chung cả tuyến
    note = next(w for w in filled.source.warnings if "người dùng khai" in w)
    assert "từ 300 m mỗi chiều 3 làn" in note and "từ 700,5 m" in note and note.count("đổi ngay") == 2


@pytest.mark.parametrize(
    ("stations", "message"),
    [((1000,), "Chỗ đổi mặt cắt 1 ở 1000 m nằm ngoài tuyến dài 1000 m"), ((300, 300.5), "Chỗ đổi mặt cắt 2 .* ít nhất 1 m"),
     ((500, 200), "Chỗ đổi mặt cắt 2")],
)
def test_misplaced_section_changes_are_explained(stations: tuple, message: str) -> None:
    changes = [{**CHANGES[0], "sta": s} for s in stations]
    with pytest.raises(ValueError, match=message):
        apply_supplement(_bare(), Supplement(section=SECTION, section_changes=changes))


RIGHT = {"lanes": 3, "lane_width": 3.25, "shoulder_width": 2}


def test_two_sides_can_differ_and_blend_back() -> None:
    change = {"sta": 300, "taper": 50, "lanes": 2, "lane_width": 3.5, "shoulder_width": 2.5, "median_width": 1}
    road = apply_supplement(_bare(), Supplement(section={**SECTION, "right": RIGHT}, section_changes=[change]))
    first, taper, last = road.typical_sections
    assert [(e.name, e.side, e.count, e.width) for e in first.elements] == [
        ("lan_xe", "left", 2, 3.5), ("lan_dung_khan_cap", "left", None, 2.5),
        ("lan_xe", "right", 3, 3.25), ("lan_dung_khan_cap", "right", None, 2), ("dai_phan_cach", "center", None, 1),
    ]
    assert {e.side for e in last.elements} == {"both", "center"}
    widths = [[_half_width(s.at(sta), side) for side in ("left", "right")] for s, sta in ((first, 0), (taper, 325), (last, 400))]
    assert widths == [[10, 12.25], [10, pytest.approx(11.125)], [10, 10]]
    note = " ".join(road.source.warnings)
    assert "bên trái 2 làn rộng 3,5 m, lề 2,5 m, bên phải 3 làn rộng 3,25 m, lề 2 m" in note


def test_each_side_is_checked_on_its_own() -> None:
    rules = [r for r in load_rules(rules_path("cao_toc"), allow_unverified=True) if r.id in ("X-SHOULDER", "X-LANE")]

    def outcomes(right: dict) -> dict:
        given = Supplement(section={**SECTION, "lane_width": 4, "shoulder_width": 9, "right": right})
        return {o.rule_id: o for o in evaluate(apply_supplement(_bare(), given), rules).outcomes}

    good = {"lanes": 2, "lane_width": 4, "shoulder_width": 9}
    assert {o.status for o in outcomes(good).values()} == {"pass"}
    bare = outcomes({**good, "shoulder_width": 0})["X-SHOULDER"]
    assert bare.status == "insufficient_data" and "chưa khai lề hoặc làn dừng khẩn cấp ở bên phải" in bare.reason
    assert outcomes({**good, "lane_width": 2})["X-LANE"].status == "fail"


def test_taper_widens_evenly_between_two_sections() -> None:
    change = {"sta": 300, "taper": 50, "lanes": 3, "lane_width": 3.75, "shoulder_width": 0, "median_width": 2}
    road = apply_supplement(_bare(400), Supplement(section=SECTION, section_changes=[change]))
    before, taper, after = road.typical_sections
    assert [(s.sta_from, s.sta_to) for s in road.typical_sections] == [(400, 700), (700, 750), (750, 1400)]
    assert [(e.name, e.count, e.width, e.width_end) for e in taper.elements] == [
        ("lan_xe", 2, 3.5, 3.75), ("vuot_noi_lan", 1, 0, 3.75), ("vuot_noi_le", None, 2.5, 0), ("dai_phan_cach", None, 1, 2),
    ]
    assert not before.tapered() and not after.tapered() and "vuốt nối dài 50 m" in " ".join(road.source.warnings)
    half = lambda sta: _half_width(next(s for s in road.typical_sections if s.sta_from <= sta < s.sta_to).at(sta), "left")
    assert [half(s) for s in (699, 700, 725, 749.999, 750)] == pytest.approx([10, 10, 11.125, 12.25, 12.25], abs=1e-3)
    # Diện tích là hình thang ở đoạn vuốt nối.
    assert pavement_m2(road) == pytest.approx(2 * (300 * 10 + 50 * 11.125 + 650 * 12.25), abs=0.1)
    rules = [r for r in load_rules(rules_path("cao_toc"), allow_unverified=True) if r.id == "X-SHOULDER"]
    (outcome,) = evaluate(road, rules).outcomes
    assert outcome.status != "pass"


@pytest.mark.parametrize("change", [
    {"lanes": 3, "lane_width": 3.5, "shoulder_width": 2.5, "median_width": 1},
    {"lanes": 1, "lane_width": 3.5},
    {"lanes": 2, "lane_width": 3.25, "shoulder_width": 1, "median_width": 3},
    {"lanes": 1, "lane_width": 3.5, "right": {"lanes": 3, "lane_width": 3, "shoulder_width": 1}},
])
@pytest.mark.parametrize("taper", [0, 37])
@pytest.mark.parametrize("first", [SECTION, {"lanes": 2, "lane_width": 3.5}])
def test_surface_has_no_hole_or_overlap_where_the_section_changes(first: dict, change: dict, taper: float) -> None:
    given = Supplement(section=first, section_changes=[{**change, "sta": 503, "taper": taper}], profile={"z_start": 5, "z_end": 5})
    road = apply_supplement(_bare(), given)
    meshes = [m for name, m in corridor_meshes(road, None).meshes.items() if name != "taluy"]
    parts = [Polygon(t[:, :2]) for m in meshes for t in m.triangles]
    assert all(p.area > 1e-6 for p in parts)
    whole = unary_union(parts)
    assert whole.geom_type == "Polygon" and not whole.interiors
    assert sum(p.area for p in parts) == pytest.approx(whole.area, rel=1e-6)
    if taper:
        assert whole.area == pytest.approx(pavement_m2(road), rel=1e-4)


@pytest.mark.parametrize(("changes", "message"), [
    ([{**CHANGES[0], "taper": 100}, {**CHANGES[0], "sta": 380}], "Chỗ đổi mặt cắt 2 ở 380 m phải sau chỗ trước \\(400 m\\)"),
    ([{**CHANGES[0], "taper": 700}], "Đoạn vuốt nối cuối tới 1000 m"),
])
def test_taper_must_fit(changes: list, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        apply_supplement(_bare(), Supplement(section=SECTION, section_changes=changes))


def test_section_changes_need_the_first_section() -> None:
    with pytest.raises(ValueError, match="mặt cắt đầu tuyến"):
        Supplement(profile=PROFILE, section_changes=CHANGES)


def test_rule_does_not_pass_when_one_stretch_is_undeclared() -> None:
    rules = [r for r in load_rules(rules_path("cao_toc"), allow_unverified=True) if r.id == "X-SHOULDER"]
    wide = {**CHANGES[0], "shoulder_width": 9}

    def outcome(first: float, second: dict):
        given = Supplement(section={**SECTION, "shoulder_width": first}, section_changes=[second])
        return evaluate(apply_supplement(_bare(), given), rules)

    assert outcome(9, wide).outcomes[0].status == "pass"
    (partial,) = outcome(9, {**wide, "shoulder_width": 0}).outcomes
    assert partial.status == "insufficient_data" and "từ 300 đến 1000 m chưa khai lề" in partial.reason
    # Đoạn đã khai mà hẹp thì vẫn là vi phạm, chỉ trong đoạn đó.
    found = outcome(0.1, {**wide, "shoulder_width": 0})
    assert found.outcomes[0].status == "fail"
    assert [(v.sta_from, v.sta_to) for v in found.violations] == [(0, 300)]


def test_undeclared_shoulder_and_median_are_unknown_not_passed() -> None:
    rules = [r for r in load_rules(rules_path("cao_toc"), allow_unverified=True) if r.id.startswith("X-")]
    given = {"lanes": 2, "lane_width": 3.75}

    def status(section: dict) -> dict[str, str]:
        road = apply_supplement(_bare(), Supplement(section=section))
        return {o.rule_id: o.status for o in evaluate(road, rules).outcomes}

    assert status(given) == {
        "X-LANE": "pass", "X-COUNT": "pass", "X-SHOULDER": "insufficient_data", "X-MEDIAN": "insufficient_data",
    }
    assert status({**given, "shoulder_width": 0.1, "median_width": 0.1})["X-SHOULDER"] == "fail"


def test_one_way_road_is_declared_and_median_rule_says_why() -> None:
    rules = [r for r in load_rules(rules_path("cao_toc"), allow_unverified=True) if r.id.startswith("X-")]
    road = apply_supplement(_bare(), Supplement(section={"lanes": 2, "lane_width": 3.75, "shoulder_width": 3, "one_way": True}))
    assert road.typical_sections[0].one_way() and "đường một chiều 2 làn" in " ".join(road.source.warnings)
    found = {o.rule_id: o for o in evaluate(road, rules).outcomes}
    assert found["X-LANE"].status == found["X-COUNT"].status == "pass"
    assert found["X-MEDIAN"].status == "insufficient_data" and "Đường một chiều" in found["X-MEDIAN"].reason
    with pytest.raises(ValueError, match="một chiều chưa dùng được"):
        apply_supplement(_bare(), Supplement(section={**SECTION, "one_way": True}))


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "designer", "contributor")
    make_user(db, "viewer", "viewer")
    with TestClient(create_app(settings)) as client:
        client.headers.update(login_headers(client, "designer"))
        yield client


def test_declare_through_api_builds_the_surface(client: TestClient) -> None:
    url = "/drawing/projects/" + client.post("/drawing/projects", json=build_model(True).project.model_dump()).json()["id"]
    assert client.get(url + "/supplement").status_code == 409
    assert client.post(url + "/files", files={"file": ("a.xml", _BARE.encode())}).status_code == 200
    assert client.post(url + "/process").status_code == 200
    assert client.get(url + "/corridor.glb").status_code == 409
    state = client.get(url + "/supplement").json()
    assert (state["missing"], state["length_m"], state["current"]) == (["section", "profile"], 5000, None)

    body = {"revision": state["revision"], "confirmed": True, "section": SECTION, "profile": PROFILE}
    assert client.post(url + "/supplement", json={**body, "confirmed": False}).status_code == 422
    bad = client.post(url + "/supplement", json={**body, "profile": {**PROFILE, "points": [{"sta": 6000, "elev": 1}]}})
    assert bad.status_code == 422 and "nằm ngoài tuyến" in bad.json()["detail"]
    saved = client.post(url + "/supplement", json=body)
    assert saved.status_code == 201, saved.text
    assert client.post(url + "/supplement", json=body).status_code == 409  # phiên bản đã đổi
    assert client.post(url + "/process").status_code == 200
    assert client.get(url + "/corridor.glb").status_code == 200
    model = client.get(url + "/model").json()["model"]
    assert model["source"]["file"] == "a.xml" and model["alignment"]["vertical"][1]["elev"] == 20

    # Khai lại: phần thiếu vẫn tính theo bản vẽ gốc, lần khai mới thay lần cũ.
    again = client.get(url + "/supplement").json()
    assert again["missing"] == ["section", "profile"] and again["current"]["section"]["lanes"] == 2
    change = {**body, "revision": again["revision"], "section": {**SECTION, "lanes": 3}, "profile": None}
    assert client.post(url + "/supplement", json=change).status_code == 201
    client.post(url + "/process")
    model = client.get(url + "/model").json()["model"]
    assert model["typical_sections"][0]["elements"][0]["count"] == 3 and not model["alignment"]["vertical"]

    first = state["revision"]
    assert client.post(f"{url}/revisions/{first}/restore").status_code == 204
    assert client.get(url + "/supplement").json()["current"] is None


def test_viewer_cannot_declare(client: TestClient) -> None:
    client.headers.update(login_headers(client, "viewer"))
    assert client.post("/drawing/projects/" + "0" * 32 + "/supplement", json={}).status_code == 403


def test_drawn_section_is_offered_only_while_the_section_is_missing(client: TestClient) -> None:
    drawn = """<CrossSects><CrossSect sta="500"><DesignCrossSectSurf name="Mặt đường" side="right">
    <CrossSectPnt dataFormat="Slope Distance">-2 7.5</CrossSectPnt></DesignCrossSectSurf></CrossSect></CrossSects></Alignment>"""

    def state(text: str) -> dict:
        project = client.post("/drawing/projects", json=build_model(True).project.model_dump()).json()["id"]
        upload = client.post(f"/drawing/projects/{project}/files", files={"file": ("a.xml", text.encode())})
        assert upload.status_code == 200, upload.text
        return client.get(f"/drawing/projects/{project}/supplement").json()

    shown = state(_BARE.replace("</Alignment>", drawn))["drawn"]
    assert shown["sta"] == 500 and shown["surfaces"] == [
        {"name": "Mặt đường", "left": [], "right": [{"start": 0, "end": 7.5, "slope_pct": -2}]}
    ]
    assert state(_BARE)["drawn"] is None
    assert state(_FULL.replace("</Alignment>", drawn))["drawn"] is None
