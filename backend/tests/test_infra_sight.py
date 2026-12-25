"""Tầm nhìn dừng xe. Đáp án tính tay hoặc tính bằng cách khác với mã đang kiểm."""

import json
from hashlib import sha256
from math import cos, radians, sin, sqrt

import pytest
from app.drawing.geo import to_wgs84
from app.drawing.geometry import point_at, tangent_at
from app.drawing.models import RoadModel
from app.drawing.rules import SightLimit, load_sight
from app.infra.models import Bridge
from app.infra.sight import SightRequest, check_sight
from shapely.geometry import LineString, Point

from tests.test_infra_declare import _FORM, _SKETCH, _project, client, login_headers  # noqa: F401 — fixture dùng chung
from tests.test_infra_site_check import _asset, _building, _site

# Cao độ mắt, cao độ vật và tầm nhìn trong các ca dưới là số thử, không phải trị số tiêu chuẩn.
GIVEN = SightRequest(eye_m=1.0, object_m=0.1, source="số thử")


def _limit(stopping: float, obstacle: float | None = 0.5, road_class: str = "do_thi") -> list[SightLimit]:
    return [SightLimit(id="T", road_class=road_class, label="thử", stopping_m={"60": stopping}, obstacle_max_m=obstacle, source="thử",
                       verified_by=None)]


def _road(horizontal: list[dict], vertical: list[dict], length: float, lanes: int = 1, median: float = 0) -> RoadModel:
    elements = [{"name": "lan_xe", "side": "both", "count": lanes, "width": 3.5, "slope_pct": -2}]
    if median:
        elements.append({"name": "dai_phan_cach", "side": "center", "width": median})
    return RoadModel.model_validate({
        "project": {"name": "t", "crs": "EPSG:5897", "design_speed_kmh": 60, "road_class": "do_thi", "terrain": "dong_bang"},
        "alignment": {"start_station": 0, "horizontal": horizontal, "vertical": vertical, "superelevation": []},
        "typical_sections": [{"sta_from": 0, "sta_to": length, "elements": elements, "cut_slope": "1:1", "fill_slope": "1:1.5"}],
        "source": {"file": "t", "format": "continuous", "warnings": []},
    })


def _straight(vertical: list[dict], length: float = 600) -> RoadModel:
    return _road([{"type": "line", "sta_start": 0, "length": length, "start": [0, 0], "bearing_deg": 30}], vertical, length)


def _bend(radius: float, turn: str = "right", lanes: int = 1, median: float = 0) -> RoadModel:
    return _road([
        {"type": "line", "sta_start": 0, "length": 200, "start": [0, 0], "bearing_deg": 30},
        {"type": "arc", "sta_start": 200, "length": 300, "radius": radius, "dir": turn},
        {"type": "line", "sta_start": 500, "length": 200, "start": [0, 0], "bearing_deg": 0},
    ], [{"sta": 0, "elev": 5}, {"sta": 700, "elev": 5}], 700, lanes, median)


FLAT = [{"sta": 0, "elev": 5}, {"sta": 600, "elev": 5}]


def _crest(radius: float) -> list[dict]:
    """Đỉnh dốc 4 % lên, 4 % xuống tại 300 m."""
    return [{"sta": 0, "elev": 0}, {"sta": 300, "elev": 12, "curve_length": radius * 0.08}, {"sta": 600, "elev": 0}]


def test_official_values_are_copied_and_unverified() -> None:
    limits = {x.road_class: x for x in load_sight()}
    assert limits["do_thi"].stopping_m == {"100": 150, "80": 100, "60": 75, "50": 55, "40": 40, "30": 30, "20": 20}
    assert limits["cao_toc"].stopping_m == {"120": 210, "100": 160, "80": 110, "60": 75}
    assert limits["do_thi"].obstacle_max_m == 0.5 and limits["cao_toc"].obstacle_max_m is None
    assert all(x.verified_by is None for x in limits.values())


def test_crest_sight_matches_the_closed_formula() -> None:
    # Trên đường cong lồi parabol: S = sqrt(2R)·(sqrt(h1) + sqrt(h2)).
    radius = 2000
    expected = sqrt(2 * radius) * (1 + sqrt(0.1))
    assert expected == pytest.approx(83.2, abs=0.1)
    short = check_sight(_straight(_crest(radius)), _limit(100), GIVEN).profile
    assert short.status == "short" and short.available_min_m == pytest.approx(expected, abs=0.3)
    assert [s.direction for s in short.stretches] == ["forward", "backward"]
    ahead, back = short.stretches
    # Đỉnh đối xứng nên hai chiều là ảnh gương qua lý trình 300.
    assert ahead.sta_from + back.sta_to == pytest.approx(600) and ahead.sta_to + back.sta_from == pytest.approx(600)
    assert ahead.sta_from < 220 and ahead.sta_to < 320  # khuất từ trước khi vào đường cong đứng 220 đến 380
    met = check_sight(_straight(_crest(radius)), _limit(83), GIVEN).profile
    assert met.status == "met" and met.available_min_m == 83 and not met.stretches


def test_sharp_crest_without_curve_and_sag() -> None:
    sharp = check_sight(_straight([{"sta": 0, "elev": 0}, {"sta": 300, "elev": 12}, {"sta": 600, "elev": 0}]), _limit(75), GIVEN).profile
    # Mắt cách đỉnh d: tia sát đỉnh dốc 4 % - 1/d, vật xuống dốc 4 %. Khuất khi d + 0,1/(0,08 - 1/d); nhỏ nhất tại nghiệm dưới đây.
    expected = min(d + 0.1 / (0.08 - 1 / d) for d in [12.6 + k * 0.01 for k in range(5000)])
    assert sharp.status == "short" and sharp.available_min_m == pytest.approx(expected, abs=0.3)
    sag = check_sight(_straight([{"sta": 0, "elev": 12}, {"sta": 300, "elev": 0}, {"sta": 600, "elev": 12}]), _limit(75), GIVEN).profile
    assert sag.status == "met"


def test_heights_are_never_assumed() -> None:
    report = check_sight(_straight(FLAT), _limit(75), SightRequest())
    assert report.profile.status == "insufficient_data" and "Quy chuẩn không ghi" in report.profile.reason
    for bad in ({"eye_m": 1}, {"object_m": 0.1, "source": "abc"}, {"eye_m": 1, "object_m": 0.1}, {"eye_m": 0, "object_m": 0, "source": "abc"},
                {"eye_m": float("nan"), "object_m": 0.1, "source": "abc"}):
        with pytest.raises(ValueError):
            SightRequest(**bad)
    assert check_sight(_straight(FLAT), _limit(75), SightRequest(eye_m=1, object_m=0, source="mặt đường")).profile.status == "met"


@pytest.mark.parametrize("turn,inside", [("right", "right"), ("left", "left")])
def test_clear_zone_on_a_curve_matches_the_chord(turn: str, inside: str) -> None:
    radius, required = 200, 75
    plan = check_sight(_bend(radius, turn), _limit(required), GIVEN).plan
    # Làn phía trong cong: bán kính tim làn R - 1,75; dây cung thấp hơn cung một đoạn r(1 - cos(S/2r)).
    lane = radius - 1.75
    expected = lane * (1 - cos(required / (2 * lane))) - 1.75
    assert plan.status == "insufficient_data" and not plan.stretches  # nhà, cây chưa biết nên không kết luận
    assert [z.side for z in plan.clear_zones] == [inside]
    zone = plan.clear_zones[0]
    assert zone.beyond_edge_m == pytest.approx(expected, abs=0.01)
    assert 200 - required < zone.sta_from < 200 and 500 < zone.sta_to < 500 + required


def _bridge(height: float, rail: float | None = None) -> Bridge:
    barrier = {"height": height, "width": 0.4}
    if rail:
        barrier["rail"] = {"height": rail, "diameter": 0.1, "post_spacing": 2}
    return Bridge(id="C", alignment_id="A1", sta_from=250, sta_to=450, spans=[{"length": 200, "girder_type": "t"}], barrier=barrier)


def test_barrier_inside_the_zone() -> None:
    road = _bend(200)
    zone = check_sight(road, _limit(75), GIVEN).plan.clear_zones[0].beyond_edge_m
    high = check_sight(road, _limit(75), GIVEN, _bridge(0.8)).plan
    assert high.status == "short" and [(s.side, s.sta_from, s.sta_to) for s in high.stretches] == [("right", 250, 450)]
    assert high.stretches[0].intrusion_m == pytest.approx(zone + 0.4)
    low = check_sight(road, _limit(75), GIVEN, _bridge(0.5)).plan
    assert low.status == "insufficient_data" and not low.stretches
    assert check_sight(road, _limit(75), GIVEN, _bridge(0.5, rail=0.3)).plan.status == "short"
    # Cong thoải: dây cung chưa ra tới mép đường nhưng đã chạm mặt trong gờ lan can rộng 0,4 m.
    gentle = check_sight(_bend(453), _limit(75), GIVEN, _bridge(0.8)).plan
    assert not gentle.clear_zones and 0.1 < gentle.stretches[0].intrusion_m < 0.3
    silent = check_sight(road, _limit(75, obstacle=None), GIVEN, _bridge(0.8)).plan
    assert silent.status == "insufficient_data" and silent.stretches and "không ghi chiều cao" in silent.reason
    straight = check_sight(_straight(FLAT), _limit(75), GIVEN, _bridge(0.8)).plan
    assert straight.status == "insufficient_data" and not straight.stretches and not straight.clear_zones


def test_outer_lane_governs_the_inside_edge() -> None:
    # Hai làn mỗi chiều và dải giữa 2 m: mép 8 m, làn sát mép trong đường cong có tim cách trục 6,25 m.
    plan = check_sight(_bend(200, lanes=2, median=2), _limit(75), GIVEN).plan
    lane = 200 - 6.25
    assert plan.clear_zones[0].beyond_edge_m == pytest.approx(lane * (1 - cos(75 / (2 * lane))) - 1.75, abs=0.01)


def test_plan_reach_against_brute_force_on_spirals() -> None:
    """Đường cong chuyển tiếp: so với khoảng cách từ dây cung tới mép đường tính bằng shapely."""
    road = _road([
        {"type": "line", "sta_start": 0, "length": 150, "start": [0, 0], "bearing_deg": 80},
        {"type": "spiral", "sta_start": 150, "length": 50, "A": sqrt(50 * 150)},
        {"type": "arc", "sta_start": 200, "length": 60, "radius": 150, "dir": "left"},
        {"type": "spiral", "sta_start": 260, "length": 50, "A": sqrt(50 * 150)},
        {"type": "line", "sta_start": 310, "length": 150, "start": [0, 0], "bearing_deg": 0},
    ], [{"sta": 0, "elev": 5}, {"sta": 460, "elev": 5}], 460)

    def at(sta: float, offset: float) -> tuple[float, float]:
        (x, y), b = point_at(road, sta), radians(tangent_at(road, sta))
        return x + offset * cos(b), y - offset * sin(b)

    path = LineString([at(s, -1.75) for s in range(461)])
    edge = LineString([at(s, -3.5) for s in range(461)])
    inner = LineString([at(s, -30) for s in range(461)])
    worst = 0.0
    for start in range(0, int(path.length) - 75, 2):
        chord = LineString([path.interpolate(start), path.interpolate(start + 75)])
        for t in range(76):
            p = Point(chord.interpolate(t))
            if p.distance(inner) < 26.5:
                worst = max(worst, p.distance(edge))
    zone = check_sight(road, _limit(75), GIVEN).plan.clear_zones
    assert [z.side for z in zone] == ["left"] and zone[0].beyond_edge_m == pytest.approx(worst, abs=0.03) and worst > 1


def test_missing_data_is_reported() -> None:
    road = _straight(FLAT)
    assert "loại đường" in check_sight(road, _limit(75, road_class="cao_toc"), GIVEN).plan.reason
    road.project.design_speed_kmh = 70
    assert "70 km/h" in check_sight(road, _limit(75), GIVEN).profile.reason
    road.project.design_speed_kmh = 60
    assert "ngắn hơn" in check_sight(road, _limit(700), GIVEN).profile.reason
    road.typical_sections[0].sta_to = 300
    assert "Thiếu mặt cắt" in check_sight(road, _limit(75), GIVEN).plan.reason
    road.alignment.vertical = []
    assert check_sight(road, _limit(75), GIVEN).profile.reason == "Thiếu trắc dọc."
    kinked = _road([{"type": "line", "sta_start": 0, "length": 300, "start": [0, 0], "bearing_deg": 30},
                    {"type": "line", "sta_start": 300, "length": 300, "start": [150, 260], "bearing_deg": 50}], FLAT, 600)
    assert "gãy góc" in check_sight(kinked, _limit(75), GIVEN).plan.reason



def test_each_curve_is_listed_once() -> None:
    """Hai đường cong ngược chiều gần nhau: mỗi bên một dòng, không lặp."""
    road = _road([
        {"type": "line", "sta_start": 0, "length": 200, "start": [0, 0], "bearing_deg": 30},
        {"type": "arc", "sta_start": 200, "length": 100, "radius": 150, "dir": "right"},
        {"type": "line", "sta_start": 300, "length": 20, "start": [0, 0], "bearing_deg": 0},
        {"type": "arc", "sta_start": 320, "length": 100, "radius": 150, "dir": "left"},
        {"type": "line", "sta_start": 420, "length": 180, "start": [0, 0], "bearing_deg": 0},
    ], FLAT, 600)
    assert [z.side for z in check_sight(road, _limit(75), GIVEN).plan.clear_zones] == ["right", "left"]


def _here(road: RoadModel) -> RoadModel:
    """Đưa tuyến về Hà Nội để đổi được sang kinh, vĩ độ."""
    first = road.alignment.horizontal[0]
    first.start = (585000.0, 2322000.0)
    return road


def _ring(road: RoadModel, sta: tuple[float, float], offset: tuple[float, float]) -> list[tuple[float, float]]:
    """Ô chữ nhật theo lý trình và khoảng cách sang phải tim tuyến, ghi bằng kinh, vĩ độ."""
    corners = []
    for s, o in ((sta[0], offset[0]), (sta[1], offset[0]), (sta[1], offset[1]), (sta[0], offset[1])):
        (x, y), b = point_at(road, s), radians(tangent_at(road, s))
        corners.append(to_wgs84(road.project.crs, (x + o * cos(b), y - o * sin(b))))
    return corners


def _given(ring: list, z_min: float | None = None, z_max: float | None = None) -> SightRequest:
    return SightRequest(eye_m=1.0, object_m=0.1, source="số thử",
                        obstructions=[{"id": "V1", "footprint": ring, "z_min": z_min, "z_max": z_max}])


def test_drawn_obstruction_needs_heights_to_be_certain() -> None:
    # Đường thẳng, mặt đường cao 5 m: đường nhìn chạy giữa làn, cách tim 1,75 m mỗi phía.
    road = _here(_straight(FLAT))
    ring = _ring(road, (290, 310), (1.0, 3.0))

    def plan(*z: float, at: list | None = None):
        return check_sight(road, _limit(75), _given(at or ring, *z)).plan

    unknown = plan()
    assert unknown.status == "may_be_short" and not unknown.hiding[0].certain
    (found,) = unknown.hiding
    assert (found.kind, found.label, found.side) == ("user", "V1", "right")
    assert found.intrusion_m == pytest.approx(0.75, abs=0.01)
    assert found.sta_from == pytest.approx(290, abs=1.01) and found.sta_to == pytest.approx(310, abs=1.01)
    known = plan(5, 8)
    assert known.status == "short" and known.hiding[0].certain and "cao quá 0.5 m" in known.reason
    assert plan(5, 5.4).status == "insufficient_data" and not plan(5, 5.4).hiding  # thấp hơn mức cho phép
    assert not plan(6.1, 9).hiding and plan(5.9, 9).status == "may_be_short"  # nằm trên đường nhìn; vướng một phần
    assert not plan(at=_ring(road, (290, 310), (1.8, 3.0))).hiding
    # Chưa nhập cao độ mắt thì chưa biết đường nhìn cao bao nhiêu, nên vật ở 7 m vẫn phải báo.
    blind = _given(ring, 7, 9).model_copy(update={"eye_m": None, "object_m": None})
    assert check_sight(road, _limit(75), blind).plan.hiding and not plan(7, 9).hiding
    # Tấm mỏng nằm lọt giữa hai mặt cắt cách nhau 1 m.
    assert plan(at=_ring(road, (300.3, 300.5), (1.0, 3.0))).hiding
    # Quy chuẩn không ghi chiều cao cho phép thì không khẳng định.
    silent = check_sight(road, _limit(75, obstacle=None), _given(ring, 5, 8)).plan
    assert silent.status == "may_be_short"


def test_obstruction_inside_a_curve_follows_the_clear_zone() -> None:
    road = _here(_bend(200))
    beyond = check_sight(road, _limit(75), GIVEN).plan.clear_zones[0].beyond_edge_m
    edge = 3.5 + beyond

    def hiding(low: float, high: float) -> list:
        return check_sight(road, _limit(75), _given(_ring(road, (349, 351), (low, high)))).plan.hiding

    assert hiding(edge - 0.3, edge + 5)[0].intrusion_m == pytest.approx(0.3, abs=0.02)
    assert not hiding(edge + 0.05, edge + 5) and not hiding(-edge - 5, -edge)  # ngoài phạm vi; phía ngoài đường cong


def test_low_obstruction_beside_a_crest_is_kept() -> None:
    # Đỉnh 12 m tại 300 m: vật ở đó cao 11,9 m vẫn có thể che, vì mắt và vật đứng ở chỗ thấp hơn.
    road = _here(_straight([{"sta": 0, "elev": 0}, {"sta": 300, "elev": 12}, {"sta": 600, "elev": 0}]))
    ring = _ring(road, (299, 301), (1.0, 3.0))
    assert check_sight(road, _limit(75), _given(ring, 0, 11.9)).plan.hiding
    assert not check_sight(road, _limit(75), _given(ring, 0, 9)).plan.hiding  # 75 m trước đỉnh mặt đường cao 9 m


def test_map_buildings_never_prove_anything() -> None:
    road = _here(_straight(FLAT))
    wide = (105.7, 20.9, 105.95, 21.1)
    ring = [list(p) for p in _ring(road, (290, 310), (1.0, 9.0))]

    def report(**tags: object):
        return check_sight(road, _limit(75), GIVEN, None, _site(buildings=[_building(ring, building="yes", **tags)], bbox=wide), "moc")

    plain = report()
    assert plain.plan.status == "may_be_short" and not plain.plan.hiding[0].certain
    assert plain.plan.hiding[0].lonlat and any("OpenStreetMap" in n for n in plain.notes)
    assert report(name="Nhà A").plan.hiding[0].label == "Nhà A"
    site = _site(buildings=[_building(ring, height="9")], dem=("dtm", "moc"), height=5.0, bbox=wide)
    assert check_sight(road, _limit(75), GIVEN, None, site, "moc").plan.status == "may_be_short"
    # Nhà cao 3 m, nền ở -20 m: chắc chắn thấp hơn mặt đường. Khác mốc cao độ thì không được loại.
    site = _site(buildings=[_building(ring, height="3")], dem=("dtm", "moc"), height=-20.0, bbox=wide)
    below = check_sight(road, _limit(75), GIVEN, None, site, "moc").plan
    assert below.status == "insufficient_data" and not below.hiding and "Không thấy nhà nào" in below.reason
    assert check_sight(road, _limit(75), GIVEN, None, site, "moc-khac").plan.hiding


def test_missing_buildings_are_said_out_loud() -> None:
    road = _here(_straight(FLAT))
    assert "chưa xét nhà" in check_sight(road, _limit(75), GIVEN).plan.reason
    no_layer = _site(roads=[], bbox=(105.7, 20.9, 105.95, 21.1))
    assert "chưa xét nhà" in check_sight(road, _limit(75), GIVEN, None, no_layer).plan.reason
    elsewhere = _site(buildings=[], bbox=(105.0, 20.0, 105.1, 20.1))
    assert "ngoài vùng phủ" in check_sight(road, _limit(75), GIVEN, None, elsewhere).plan.reason


def test_api_measures(client) -> None:  # noqa: F811
    points = _SKETCH["points"]
    path = _project(client, _SKETCH | {"points": [points[0], points[-1]]})
    body = client.post(path + "/sight", json={}).json()
    assert body["required_m"] == 110 and not body["verified"] and body["profile"]["status"] == "insufficient_data"
    given = {"eye_m": 1.0, "object_m": 0.1, "source": "số thử"}
    body = client.post(path + "/sight", json=given).json()
    # Đỉnh cầu: dốc 7,5/180 mỗi bên, đường cong 100 m, nên R = 1200 m.
    assert body["profile"]["status"] == "short"
    assert body["profile"]["available_min_m"] == pytest.approx(sqrt(2400) * (1 + sqrt(0.1)), abs=0.3)
    lon, lat = body["profile"]["stretches"][0]["lonlat"]
    assert 105 < lon < 106 and 20 < lat < 22
    assert "Lan can" not in body["plan"]["reason"]
    form = _FORM | {"barrier": {"height": 0.8, "width": 0.4}}
    assert client.post(path + "/infra/bridge", json=form).status_code == 200
    body = client.post(path + "/sight", json=given).json()
    assert body["plan"]["reason"].startswith("Lan can cầu nằm ngoài") and body["plan"]["status"] == "insufficient_data"
    # Vật cản vẽ trên bản đồ, ngay trên tim tuyến.
    (x0, y0), (x1, y1) = points[0], points[-1]
    x, y = (x0 + x1) / 2, (y0 + y1) / 2
    ring = [[x - 2e-5, y - 2e-5], [x + 2e-5, y - 2e-5], [x + 2e-5, y + 2e-5], [x - 2e-5, y + 2e-5]]
    drawn = given | {"obstructions": [{"id": "Vật cản 1", "footprint": ring}]}
    plan = client.post(path + "/sight", json=drawn).json()["plan"]
    assert plan["status"] == "may_be_short" and {h["label"] for h in plan["hiding"]} == {"Vật cản 1"}
    crossed = given | {"obstructions": [{"id": "x", "footprint": [ring[0], ring[2], ring[1], ring[3]]}]}
    assert client.post(path + "/sight", json=crossed).status_code == 422
    assert client.post(path + "/sight", json={"eye_m": 1.0}).status_code == 422
    assert client.post(path + "/sight", json=given | {"la": 1}).status_code == 422
    assert client.post(path + "/sight", json=given).json()["saved"]
    client.headers.update(login_headers(client, "nguoi-xem"))
    sent = client.post(path + "/sight", json=given)
    assert sent.status_code == 200 and not sent.json()["saved"]  # người xem đo được nhưng không ghi gì
    assert client.post("/drawing/projects/khong-co/sight", json=given).status_code == 404


def test_api_reads_buildings_from_the_site_package(client, settings, tmp_path) -> None:  # noqa: F811
    points = _SKETCH["points"]
    path = _project(client, _SKETCH | {"points": [points[0], points[-1]]})
    (x0, y0), (x1, y1) = points[0], points[-1]
    x, y = (x0 + x1) / 2, (y0 + y1) / 2
    ring = [[x - 2e-5, y - 2e-5], [x + 2e-5, y - 2e-5], [x + 2e-5, y + 2e-5], [x - 2e-5, y + 2e-5]]
    raw = json.dumps({"type": "FeatureCollection", "features": [_building(ring, name="Nhà thử")]}).encode()
    (tmp_path / "nha.geojson").write_bytes(raw)
    asset = _asset("nha.geojson") | {"sha256": sha256(raw).hexdigest()}
    (tmp_path / "site.json").write_text(json.dumps({
        "schema_version": 1, "package_id": "thu", "bbox": [105.7, 20.9, 105.95, 21.1], "osm": {"buildings": asset}}))
    settings.drawing_site_manifest = tmp_path / "site.json"
    plan = client.post(path + "/sight", json={}).json()["plan"]
    assert plan["status"] == "may_be_short" and {h["label"] for h in plan["hiding"]} == {"Nhà thử"}
