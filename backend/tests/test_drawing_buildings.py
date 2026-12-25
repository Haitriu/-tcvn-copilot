"""Đếm nhà nằm trong hoặc sát mặt đường."""

from math import cos, radians, sin
from random import Random

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing import optimize
from app.drawing.buildings import (
    REACH_M,
    Building,
    KnownBuildings,
    house_counter,
    pavement_m2,
    route_buildings,
    search_area,
    search_line,
    search_reach,
)
from app.drawing.geo import from_wgs84, to_wgs84
from app.drawing.geometry import point_at, tangent_at
from app.drawing.models import Line, RoadModel, SectionElement, TypicalSection
from app.drawing.optimize import HOUSES_NOTE, Bounds, search
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.rules import load_rules
from app.drawing.samples import DEFAULT_DIR
from fastapi.testclient import TestClient
from shapely.geometry import LineString as Path
from shapely.geometry import Polygon
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user


def _section(start: float, end: float, *elements: SectionElement) -> TypicalSection:
    return TypicalSection(sta_from=start, sta_to=end, elements=list(elements), cut_slope="1:1", fill_slope="1:1.5")


def _straight() -> RoadModel:
    """Tuyến 200 m về hướng Bắc. Trái 1 + 7 = 8 m, phải 1 + 7 + 3 = 11 m; mái đất không tính vào mặt đường."""
    model = parse_landxml(DEFAULT_DIR / "tuyen_sach.xml")
    x, y = point_at(model, 0)
    model.alignment.horizontal = [Line(type="line", sta_start=0, length=200, start=(x, y), bearing_deg=0)]
    model.typical_sections = [_section(
        0, 200,
        SectionElement(name="dai_phan_cach", side="center", width=2),
        SectionElement(name="lan_xe", side="both", count=2, width=3.5),
        SectionElement(name="lan_dung_khan_cap", side="right", width=3),
    )]
    return model


def _house(model: RoadModel, key: str, east: float, north: float, size: float = 4) -> Building:
    """Nhà vuông, góc tây nam cách điểm đầu tuyến (east, north) mét."""
    x, y = point_at(model, 0)
    corners = ((0, 0), (size, 0), (size, size), (0, size), (0, 0))
    return Building(id=key, ring=[to_wgs84(model.project.crs, (x + east + a, y + north + b)) for a, b in corners])


def test_counts_by_the_real_width_of_each_side() -> None:
    model = _straight()
    found = route_buildings(model, [
        _house(model, "phai-cham", 10.5, 50),
        _house(model, "phai-sat", 11.5, 80),
        _house(model, "trai-cham", -11.5, 100),  # mép phải nhà ở -7,5 m, trong 8 m
        _house(model, "trai-sat", -12.5, 120),  # mép phải nhà ở -8,5 m, ngoài mặt đường 0,5 m
        _house(model, "xa", 11 + REACH_M + 1, 60),
        _house(model, "truoc-tuyen", 0, -20),
        _house(model, "giua", -2, 150),
    ])
    assert [h.id for h in found.touched] == ["phai-cham", "trai-cham", "giua"]
    assert {h.id: h.distance_m for h in found.near} == {"phai-sat": 0.5, "trai-sat": 0.5}
    assert [h.station for h in found.touched] == pytest.approx([50, 100, 150], abs=4.1)
    assert all(h.distance_m == 0 for h in found.touched) and found.width_missing_m == 0


def test_pavement_area_follows_the_sections() -> None:
    model = _straight()
    assert pavement_m2(model) == 200 * (8 + 11)
    first = model.typical_sections[0]
    narrow = _section(120, 200, SectionElement(name="lan_xe", side="both", count=1, width=3.5))
    model.typical_sections = [first.model_copy(update={"sta_to": 120}), narrow]
    assert pavement_m2(model) == 120 * 19 + 80 * 7
    model.typical_sections = [first.model_copy(update={"sta_to": 120})]
    assert pavement_m2(model) is None


def test_stretch_without_section_only_checks_the_centreline() -> None:
    model = _straight()
    model.typical_sections[0].sta_to = 97
    beside, across = _house(model, "canh", 5, 150), _house(model, "tren-tim", -2, 150)
    found = route_buildings(model, [beside, across])
    assert [h.id for h in found.touched] == ["tren-tim"] and [h.id for h in found.near] == ["canh"]
    assert found.width_missing_m == 103


def test_sharp_corner_leaves_no_gap_outside() -> None:
    model = _straight()
    x, y = point_at(model, 0)
    model.alignment.horizontal = [
        Line(type="line", sta_start=0, length=100, start=(x, y), bearing_deg=0),
        Line(type="line", sta_start=100, length=100, start=(x, y + 100), bearing_deg=60),
    ]
    # Phía ngoài góc rẽ phải là bên trái; điểm cách đỉnh 5 m nằm trong bề rộng 8 m của cả hai cánh.
    found = route_buildings(model, [_house(model, "goc", -4.5, 102.5, 1)])
    assert [h.id for h in found.touched] == ["goc"]


def test_follows_curves_and_reports_the_station() -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_mau.xml")
    x0, y0 = point_at(model, 0)
    for sta in (850, 1200, 4000):
        x, y = point_at(model, sta)
        found = route_buildings(model, [_house(model, "nha", x - x0 - 0.5, y - y0 - 0.5, 1)])
        assert [h.id for h in found.touched] == ["nha"]
        assert found.touched[0].station == pytest.approx(sta, abs=1)


def test_broken_outlines_do_not_stop_the_count() -> None:
    model = _straight()
    bow = _house(model, "no", -2, 40)
    bow.ring = [bow.ring[0], bow.ring[2], bow.ring[1], bow.ring[3]]
    flat = Building(id="dep", ring=[bow.ring[0]] * 3)
    assert [h.id for h in route_buildings(model, [bow, flat]).touched] == ["no"]
    assert route_buildings(model, []).touched == []


@pytest.mark.parametrize("name", ["tuyen_mau.xml", "tuyen_sach.xml"])
def test_search_area_covers_everything_that_is_counted(name: str) -> None:
    model = parse_landxml(DEFAULT_DIR / name)
    line = search_line(model)
    assert len(line.coordinates) < 80
    area = Path([from_wgs84(model.project.crs, p) for p in line.coordinates]).buffer(search_reach([model]))
    x0, y0 = point_at(model, 0)
    houses = []
    for i, sta in enumerate(range(20, 4980, 31)):
        (x, y), bearing = point_at(model, sta), radians(tangent_at(model, sta))
        aside = (i % 9 - 4) * 7
        houses.append(_house(model, str(i), x - x0 + aside * cos(bearing), y - y0 - aside * sin(bearing), 1))
    found = route_buildings(model, houses)
    counted = {h.id for h in found.touched + found.near}
    assert 40 < len(counted) < len(houses)
    for house in houses:
        if house.id in counted:
            assert area.intersects(Polygon([from_wgs84(model.project.crs, p) for p in house.ring]))
    assert search_reach([_straight()]) == pytest.approx(11 + REACH_M + 2)


RULES = load_rules(allow_unverified=True)


def _known(model: RoadModel, houses: list[Building], reach: float = 260) -> KnownBuildings:
    return KnownBuildings(reach_m=reach, buildings=houses)


def test_violations_rank_before_houses_and_both_choices_are_shown() -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_mau.xml")
    bounds = Bounds(ip_shift_max_m=150)
    plain = search(model, RULES, budget=800, bounds=bounds)
    x0, y0 = point_at(model, 0)
    # Dãy nhà nằm đúng trên phương án ít vi phạm nhất. Nhích khỏi đó thì phát sinh vi phạm mới.
    houses = []
    for sta in range(500, 760, 20):
        x, y = point_at(plain.variants[0].model, sta)
        houses.append(_house(model, str(sta), x - x0, y - y0, 1))
    found = search(model, RULES, budget=800, bounds=bounds, houses=house_counter(model, _known(model, houses)))
    assert [(v.fail_count_after, v.houses_after) for v in found.variants[:2]] == [(3, 13), (6, 1)]
    for v in found.variants:
        assert v.houses_after == len(route_buildings(v.model, houses).touched)
        assert v.houses_before == len(route_buildings(model, houses).touched)
    assert HOUSES_NOTE in found.notes and "Số nhà trên bản đồ chạm mặt đường: 1 → 13" in found.variants[0].explanation
    assert plain.variants[0].houses_after is None


def test_search_touches_fewer_houses_when_violations_are_equal(monkeypatch: pytest.MonkeyPatch) -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_mau.xml")
    pick, (x0, y0) = Random(1), point_at(model, 0)
    houses = []
    for i in range(300):
        x, y = point_at(model, pick.uniform(0, 5000))
        east, north = x - x0 + pick.uniform(-200, 200), y - y0 + pick.uniform(-200, 200)
        houses.append(_house(model, str(i), east, north, 8))
    bounds, count = Bounds(ip_shift_max_m=150), house_counter(model, _known(model, houses))
    plain = search(model, RULES, budget=800, bounds=bounds).variants[0]
    best = search(model, RULES, budget=800, bounds=bounds, houses=count).variants[0]
    assert best.fail_count_after == plain.fail_count_after and best.houses_after < count(plain.model)
    monkeypatch.setattr(optimize, "_SHIFT_NUDGE_M", ())
    assert best.houses_after < search(model, RULES, budget=800, bounds=bounds, houses=count).variants[0].houses_after


def test_search_moves_a_clean_route_away_from_a_house() -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_sach.xml")
    bounds = Bounds(ip_shift_max_m=60)
    assert search(model, RULES, budget=300, bounds=bounds).variants == []
    arc = next(e for e in model.alignment.horizontal if e.type == "arc")
    (x0, y0), (x, y) = point_at(model, 0), point_at(model, arc.sta_start + arc.length / 2)
    known = _known(model, [_house(model, "nha", x - x0, y - y0, 2)])
    found = search(model, RULES, budget=300, bounds=bounds, houses=house_counter(model, known))
    assert found.fail_count == 0 and found.variants[0].fail_count_after == 0
    assert (found.variants[0].houses_before, found.variants[0].houses_after) == (1, 0)


def test_unknown_ground_is_never_counted_as_empty() -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_mau.xml")
    count = house_counter(model, _known(model, [], reach=40))
    assert count(model) == 0
    moved = search(model, RULES, budget=300, bounds=Bounds(ip_shift_max_m=300)).variants[0].model
    far = moved.model_copy(deep=True)
    for e in far.alignment.horizontal:
        if e.type == "line":
            e.start = (e.start[0] + 100, e.start[1] + 100)
    assert count(far) is None
    found = search(model, RULES, budget=300, bounds=Bounds(ip_shift_max_m=300), houses=count)
    assert all(count(v.model) == 0 for v in found.variants)
    with pytest.raises(ValueError, match="không phủ hết"):
        search(model, RULES, budget=300, houses=house_counter(model, _known(model, [], reach=1)))


def test_area_covers_the_allowed_shift() -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_mau.xml")
    area = search_area(model, 150)
    count = house_counter(model, _known(model, [], reach=area.reach_m))
    for v in search(model, RULES, budget=800, bounds=Bounds(ip_shift_max_m=150)).variants:
        assert count(v.model) == 0


def test_api_counts_current_and_variants_without_writing(db: Session, settings: Settings) -> None:
    make_user(db, "nguoi-dung", "contributor")
    with TestClient(create_app(settings)) as client:
        headers = login_headers(client, "nguoi-dung")
        root = "/drawing/projects"
        project = parse_landxml(DEFAULT_DIR / "tuyen_mau.xml").project.model_dump()
        key = client.post(root, headers=headers, json=project).json()["id"]
        url = f"{root}/{key}/variants"
        data = (DEFAULT_DIR / "tuyen_mau.xml").read_bytes()
        client.post(f"{root}/{key}/files", headers=headers, files={"file": ("tuyen_mau.xml", data)})
        shifted = client.post(url, headers=headers, json={"budget": 400, "bounds": {"ip_shift_max_m": 150}}).json()
        assert len(shifted["search_lines"]) == len(shifted["variants"]) + 1 and shifted["search_reach_m"] > REACH_M
        model = parse_landxml(DEFAULT_DIR / "tuyen_mau.xml")
        assert shifted["surface_m2"] == pavement_m2(model) and len(shifted["variant_surfaces"]) == len(shifted["variants"])
        assert all(shifted["variant_surfaces"])
        moved = RoadModel.model_validate(shifted["variants"][0]["model"])
        houses = []
        for name, road in (("cu", model), ("moi", moved)):
            (x, y), (x0, y0) = point_at(road, 700), point_at(model, 0)
            houses.append(_house(model, name, x - x0, y - y0, 1).model_dump())
        body = {"revision": shifted["revision"], "variants": [shifted["variants"][0]["model"]], "buildings": houses}
        folder = settings.data_dir / "drawing" / key
        before = sorted(p.relative_to(folder) for p in folder.rglob("*"))
        reply = client.post(url + "/buildings", headers=headers, json=body)
        assert reply.status_code == 200, reply.text
        assert [h["id"] for h in reply.json()["current"]["touched"]] == ["cu"]
        assert [h["id"] for h in reply.json()["variants"][0]["touched"]] == ["moi"]
        assert "thiếu nhiều nhà" in reply.json()["note"]
        assert sorted(p.relative_to(folder) for p in folder.rglob("*")) == before
        assert client.post(url + "/buildings", headers=headers, json={**body, "revision": "0"}).status_code == 409
        assert client.post(url + "/buildings", headers=headers, json={**body, "buildings": [{"id": "a", "ring": []}]}).status_code == 422
        area = client.get(url + "/area", headers=headers, params={"shift": 150}).json()
        assert area["reach_m"] == pytest.approx(shifted["search_reach_m"] + 200)
        assert area["line"] == shifted["search_lines"][0]
        assert client.get(url + "/area", headers=headers, params={"shift": 501}).status_code == 422
        wish = {"budget": 400, "bounds": {"ip_shift_max_m": 150}, "houses": {"reach_m": area["reach_m"], "buildings": houses}}
        found = client.post(url, headers=headers, json=wish).json()
        assert found["variants"][0]["houses_before"] == 1
        applied = client.post(url + "/apply", headers=headers, json={"revision": found["revision"], "rank": 1, "request": wish})
        assert applied.status_code == 201, applied.text
        assert client.post(url, headers=headers, json={**wish, "houses": {"reach_m": 1, "buildings": []}}).status_code == 422
        assert client.post(url + "/buildings", json=body).status_code == 401
