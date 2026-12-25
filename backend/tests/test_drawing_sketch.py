import io
import itertools
from math import cos, dist, pi, radians, sin

import ezdxf
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.checks import evaluate
from app.drawing.corridor import corridor_meshes
from app.drawing.geo import from_wgs84, to_wgs84
from app.drawing.geometry import point_at
from app.drawing.geometry.tangents import decompose, junction_errors
from app.drawing.optimize import propose_variants
from app.drawing.rules import load_rules, rules_path
from app.drawing.samples import build_model
from app.drawing.sketch import Sketch, build_sketch, plan_dxf
from app.infra.section import cross_section
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

POINTS = [[105.90, 20.60], [105.901, 20.601], [105.903, 20.60]]


@pytest.mark.parametrize("source", ["image", "map"])
def test_sketch(settings: Settings, db: Session, source: str) -> None:
    make_user(db, "sketcher", "contributor")
    with TestClient(create_app(settings)) as client:
        client.headers.update(login_headers(client, "sketcher"))
        base = "/drawing/projects"
        result = client.post(base, json=build_model().project.model_dump())
        path = base + "/" + result.json()["id"]
        body = {
            "source": source,
            "points": POINTS,
            "confirmed": True,
            "lanes": 2,
            "lane_width": 2.8,
            "z_start": 7,
            "z_end": 8,
        }
        for bad in (
            {"confirmed": False},
            {"points": POINTS[:1]},
            {"lanes": 0},
            {"points": POINTS[:1] * 2},
        ):
            assert client.post(path + "/sketch", json=body | bad).status_code == 422
        assert client.post(path + "/sketch", json=body).status_code == 200
        boundary = b'{"type":"Feature","properties":{"check_centerline":true},"geometry":{"type":"Polygon","coordinates":[[[105.89,20.59],[105.9015,20.59],[105.9015,20.61],[105.89,20.61],[105.89,20.59]]]}}'
        assert client.post(path + "/layers", files={"file": ("site.geojson", boundary)}).status_code == 200
        task = client.post(path + "/process")
        assert task.status_code == 200
        job = client.get("/jobs/" + str(task.json()["job_id"])).json()
        assert job["status"] == "succeeded"
        model = client.get(path + "/model").json()
        line = model["centerline"]["coordinates"]
        for p in POINTS:
            assert any(coord[:2] == pytest.approx(p, abs=1e-6) for coord in line)
        assert model["model"]["source"]["format"] == "sketch"
        assert client.get(path + "/corridor.glb").content.startswith(b"glTF")
        plan = client.get(path + "/plan.dxf")
        doc = ezdxf.read(io.StringIO(plan.content.decode()))
        assert len(doc.modelspace().query("LWPOLYLINE")) == 5
        findings = client.get(path + "/violations").json()
        assert any(v["measured"]["value"] == 2.8 and v["confidence"] == "needs_review" for v in findings)
        assert len(doc.modelspace().query("CIRCLE")) == len(findings)
        assert any("Tim tuyến ngoài" in v["explanation"] for v in findings)
        assert client.get(path + "/report.xlsx").content.startswith(b"PK")


def test_pdf_search(settings: Settings, db: Session) -> None:
    import json
    import tempfile
    from pathlib import Path

    make_user(db, "reader-drawing", "viewer")
    with tempfile.TemporaryDirectory() as root:
        settings.drawing_library_dir = Path(root)
        folder = Path(root) / "normalized/vanban-test"
        folder.mkdir(parents=True)
        source = "https://datafiles.chinhphu.vn/cpp/files/vbpq/sample.pdf"
        page = {"source": source, "page": 7, "text": "Mẫu thử nghiệm cầu\nvượt"}
        (folder / "book.jsonl").write_text(json.dumps(page))
        with TestClient(create_app(settings)) as client:
            assert client.get("/drawing/references?q=abc").status_code == 401
            client.headers.update(login_headers(client, "reader-drawing"))
            results = client.get("/drawing/references", params={"q": "CẦU VƯỢT"}).json()
            assert len(results) == 1 and results[0]["page"] == 7 and results[0]["source"] == source


_PROJECT = build_model().project


def _bend(turn_deg: float, side: float = 200.0) -> list[list[float]]:
    """Hai đoạn dài bằng nhau, đi về hướng Đông rồi rẽ trái `turn_deg` độ, tính trên lưới phẳng."""
    x, y = from_wgs84(_PROJECT.crs, (105.90, 20.60))
    t = radians(turn_deg)
    grid = [(x, y), (x + side, y), (x + side + side * cos(t), y + side * sin(t))]
    return [list(to_wgs84(_PROJECT.crs, p)) for p in grid]


def _road(points: list, curves: list[dict], **extra):
    return build_sketch(Sketch.model_validate({
        "source": "map", "points": points, "confirmed": True, "lanes": 1, "lane_width": 3.5,
        "z_start": 5, "z_end": 5, "curves": curves} | extra), _PROJECT)


def test_curve_replaces_the_corner() -> None:
    points = _bend(60)
    road = _road(points, [{"point": 1, "radius": 100}])
    first, arc, last = road.alignment.horizontal
    # Tính tay: T = R·tan(30°) = 57,735 m; cung = R·π/3 = 104,720 m.
    assert (arc.type, arc.dir, arc.radius) == ("arc", "left", 100)
    assert first.length == pytest.approx(200 - 57.735, abs=1e-2) == last.length
    assert arc.length == pytest.approx(104.720, abs=1e-2)
    total = last.sta_start + last.length
    assert road.alignment.vertical[-1].sta == road.typical_sections[0].sta_to == total
    assert point_at(road, total) == pytest.approx(from_wgs84(_PROJECT.crs, points[-1]), abs=1e-6)
    # Đỉnh cung cách giao điểm R·(1/cos 30° − 1) = 15,470 m.
    corner = from_wgs84(_PROJECT.crs, points[1])
    assert dist(point_at(road, arc.sta_start + arc.length / 2), corner) == pytest.approx(15.470, abs=1e-2)
    assert max(j.angle_error_rad for j in junction_errors(road)) < 1e-6
    assert not any("gãy góc" in w for w in road.source.warnings)
    assert decompose(road).curves[0].radius == 100  # tìm phương án đổi được bán kính


def test_spirals_on_both_sides_and_remaining_corners() -> None:
    points = _bend(-60)
    road = _road(points, [{"point": 1, "radius": 100, "spiral": 40}])
    kinds = [e.type for e in road.alignment.horizontal]
    assert kinds == ["line", "spiral", "arc", "spiral", "line"]
    arc = road.alignment.horizontal[2]
    assert arc.dir == "right" and arc.length == pytest.approx(100 * pi / 3 - 40, abs=1e-2)
    assert max(j.position_error_m for j in junction_errors(road)) < 1e-6
    corner = _road(points, [])
    assert [e.type for e in corner.alignment.horizontal] == ["line", "line"]
    assert any("gãy góc ở 1 đỉnh" in w for w in corner.source.warnings)


@pytest.mark.parametrize(("curves", "message"), [
    ([{"point": 1, "radius": 400}], "Đoạn từ điểm 1 đến điểm 2 dài 200.0 m nhưng đường cong cần 230.9 m"),
    ([{"point": 1, "radius": 100, "spiral": 110}], "phải ngắn hơn 104.7 m"),
    ([{"point": 2, "radius": 100}], "không khai ở điểm đầu và điểm cuối"),
    ([{"point": 1, "radius": 100}] * 2, "Mỗi đỉnh chỉ khai một"),
])
def test_impossible_curves_are_explained(curves: list[dict], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _road(_bend(60), curves)


def test_curves_that_overlap_or_do_nothing() -> None:
    x, y = from_wgs84(_PROJECT.crs, (105.90, 20.60))
    zigzag = [list(to_wgs84(_PROJECT.crs, p)) for p in [(x, y), (x + 200, y), (x + 200, y + 100), (x + 400, y + 100)]]
    # Mỗi cung 90° cần đúng R mét trên đoạn giữa dài 100 m.
    assert len(_road(zigzag, [{"point": i, "radius": 49} for i in (1, 2)]).alignment.horizontal) == 5
    with pytest.raises(ValueError, match="Đoạn từ điểm 2 đến điểm 3"):
        _road(zigzag, [{"point": i, "radius": 51} for i in (1, 2)])
    with pytest.raises(ValueError, match="đi thẳng"):
        _road(_bend(0), [{"point": 1, "radius": 100}])


def _table(road) -> list[tuple[float, float, float]]:
    return [(r.sta, r.left_pct, r.right_pct) for r in road.alignment.superelevation]


@pytest.mark.parametrize(("turn", "left"), [(60, -4), (-60, 4)])
def test_superelevation_leans_into_the_curve(turn: float, left: float) -> None:
    curve = {"point": 1, "radius": 100, "superelevation": 4}
    road = _road(_bend(turn), [curve | {"runoff": 30}])
    arc = road.alignment.horizontal[1]
    end = arc.sta_start + arc.length
    assert [r[0] for r in _table(road)] == pytest.approx([arc.sta_start - 15, arc.sta_start + 15, end - 15, end + 15])
    assert [r[1:] for r in _table(road)] == [(0, 0), (left, -left), (left, -left), (0, 0)]
    # Mép phía bụng thấp hơn tim 4 % của 3,5 m, mép phía lưng cao hơn chừng đó. Đường thẳng vẫn phẳng.
    middle = {s.side: s.end[1] - 5 for s in cross_section(road, arc.sta_start + arc.length / 2).surface}
    inner, outer = ("left", "right") if turn > 0 else ("right", "left")
    assert middle[inner] == pytest.approx(-0.14) and middle[outer] == pytest.approx(0.14)
    assert {s.slope_pct for s in cross_section(road, 10).surface} == {0}
    assert abs(cross_section(road, arc.sta_start).surface[0].slope_pct) == pytest.approx(2)

    with_spiral = _road(_bend(turn), [curve | {"spiral": 40}])
    first, arc, last = with_spiral.alignment.horizontal[1:4]
    assert [r[0] for r in _table(with_spiral)] == pytest.approx(
        [first.sta_start, arc.sta_start, last.sta_start, last.sta_start + 40])
    assert any("Siêu cao do người dùng nhập" in w for w in with_spiral.source.warnings)
    assert not any("Chưa xác định siêu cao" in w for w in with_spiral.source.warnings)


FULL = {"lanes": 2, "shoulder_width": 1.5, "median_width": 2, "crown_pct": 2}


def test_declared_section_is_crowned_from_the_centre() -> None:
    road = _road(_bend(0), [], **FULL)
    surface = cross_section(road, 100).surface
    edges = {side: min(s.end[1] for s in surface if s.side == side) - 5 for side in ("left", "right")}
    assert edges == {"left": pytest.approx(-0.19), "right": pytest.approx(-0.19)}  # 2 % của 1 + 7 + 1,5 m
    assert "dốc ngang 2 % ra hai mép" in road.source.warnings[0] and "phẳng" not in road.source.warnings[0]
    assert "Chưa xác định siêu cao hoặc kết cấu cầu" in road.source.warnings[1]
    assert "lề 1,5 m, dải phân cách 2 m" in road.source.warnings[2]
    lanes = ezdxf.read(io.StringIO(plan_dxf(road, []).decode())).modelspace().query('LWPOLYLINE[layer=="MEP_LAN"]')
    y = from_wgs84(_PROJECT.crs, (105.90, 20.60))[1]
    assert {round(e[0][1] - y, 2) for e in lanes} == {-8, -4.5, -1, 1, 4.5, 8}


def test_sketch_widens_at_the_declared_station() -> None:
    change = {"sta": 150, "lanes": 3, "lane_width": 3.5, "median_width": 2}
    road = _road(_bend(0), [], **FULL, section_changes=[change])

    def half(sta: float) -> float:
        return sum(s.end[0] - s.start[0] for s in cross_section(road, sta).surface if s.side == "right")

    assert (half(100), half(200)) == (pytest.approx(9.5), pytest.approx(11.5))
    assert "Chưa xác định siêu cao, lề hoặc kết cấu cầu" in road.source.warnings[1]
    lanes = ezdxf.read(io.StringIO(plan_dxf(road, []).decode())).modelspace().query('LWPOLYLINE[layer=="MEP_LAN"]')
    x, y = from_wgs84(_PROJECT.crs, (105.90, 20.60))
    reach: dict[float, list[float]] = {}
    for edge in lanes:  # một mép có thể bị cắt thành nhiều nét
        reach.setdefault(round(edge[0][1] - y, 2), []).extend(p[0] - x for p in edge)
    assert set(reach) == {s * d for s in (-1, 1) for d in (1, 4.5, 8, 11.5)}
    assert all((min(v), max(v)) == pytest.approx((150 if abs(d) == 11.5 else 0, 400), abs=0.05) for d, v in reach.items())


def test_lane_edges_follow_the_taper_in_the_plan() -> None:
    change = {"sta": 150, "taper": 40, "lanes": 3, "lane_width": 3.5, "median_width": 2}
    road = _road(_bend(0), [], **{**FULL, "shoulder_width": 0}, section_changes=[change])
    lanes = ezdxf.read(io.StringIO(plan_dxf(road, []).decode())).modelspace().query('LWPOLYLINE[layer=="MEP_LAN"]')
    x, y = from_wgs84(_PROJECT.crs, (105.90, 20.60))
    lines = [[(round(p[0] - x, 1), round(p[1] - y, 2)) for p in e] for e in lanes]
    opening = [e for e in lines if e[0] == (150, 8) and e[-1] == (190, 11.5)]
    assert len(opening) == 1 and (170, 9.75) in opening[0]
    assert sum(e[0][0] == 150 and e[-1][0] == 190 for e in lines) == 8


def test_plan_and_surface_keep_left_and_right_apart() -> None:
    road = _road(_bend(0), [], **{**FULL, "right": {"lanes": 1, "lane_width": 4}})
    surface = cross_section(road, 100).surface
    assert (min(s.end[0] for s in surface), max(s.end[0] for s in surface)) == (pytest.approx(-9.5), pytest.approx(5))
    lanes = ezdxf.read(io.StringIO(plan_dxf(road, []).decode())).modelspace().query('LWPOLYLINE[layer=="MEP_LAN"]')
    y = from_wgs84(_PROJECT.crs, (105.90, 20.60))[1]
    assert {round(e[0][1] - y, 2) for e in lanes} == {-5, -1, 1, 4.5, 8}  # tuyến đi về đông, bên phải là phía nam


@pytest.mark.parametrize(("turn", "outer"), [(60, "right"), (-60, "left")])
def test_crown_turns_into_superelevation_and_back(turn: float, outer: str) -> None:
    curve = {"point": 1, "radius": 100, "superelevation": 4, "runoff": 30}
    road = _road(_bend(turn), [curve], **FULL)
    lean = (-4, 4) if turn > 0 else (4, -4)
    assert [r[1:] for r in _table(road)] == [(-2, -2), lean, lean, (-2, -2)]
    start = road.alignment.horizontal[1].sta_start
    slopes = {s.side: s.slope_pct for s in cross_section(road, start).surface}
    assert slopes.pop(outer) == pytest.approx(1) and list(slopes.values()) == [pytest.approx(-3)]  # giữa đoạn nối
    # Có hay không có bảng siêu cao, đoạn thẳng vẫn cùng một mặt cắt.
    plain = _road(_bend(turn), [{"point": 1, "radius": 100}], **FULL)
    assert cross_section(road, 10).surface == cross_section(plain, 10).surface


def test_crowned_curve_does_not_pass_as_superelevated() -> None:
    project = _PROJECT.model_copy(update={"road_class": "do_thi", "design_speed_kmh": 40})
    x, y = from_wgs84(_PROJECT.crs, (105.90, 20.60))
    points = [list(to_wgs84(_PROJECT.crs, p)) for p in [(x, y), (x + 200, y), (x + 200, y + 200), (x + 400, y + 200)]]
    curves = [{"point": 1, "radius": 60, "spiral": 20, "superelevation": 4}, {"point": 2, "radius": 60}]
    road = _road(points, curves, **FULL).model_copy(update={"project": project})
    # Bảng siêu cao có thêm một mốc hai mái nằm giữa đường cong thứ hai.
    arc = [e for e in road.alignment.horizontal if e.type == "arc"][1]
    row = road.alignment.superelevation[-1].model_copy(update={"sta": arc.sta_start + arc.length / 2})
    road.alignment.superelevation.append(row)
    result = evaluate(road, load_rules(rules_path("do_thi"), allow_unverified=True))
    found = [v for v in result.violations if v.rule_id == "H-SE-DT"]
    assert [v.sta_from for v in found] == [pytest.approx(arc.sta_start)]


def test_superelevated_road_surface_in_3d() -> None:
    road = _road(_bend(60), [{"point": 1, "radius": 100, "spiral": 40, "superelevation": 6}])
    pavement = corridor_meshes(road).meshes["mat_duong"]
    assert pavement.bounds[:, 2] == pytest.approx([-0.21, 0.21])  # 6 % của 3,5 m, gốc ở cao độ tim 5 m


def test_adjoining_curves_share_one_flat_point() -> None:
    x, y = from_wgs84(_PROJECT.crs, (105.90, 20.60))
    def zigzag(gap: float) -> list:
        return [list(to_wgs84(_PROJECT.crs, p)) for p in [(x, y), (x + 200, y), (x + 200, y + gap), (x + 400, y + gap)]]

    curves = [{"point": i, "radius": 49, "superelevation": 5, "runoff": 20} for i in (1, 2)]
    # Đoạn thẳng giữa hai cung dài gap − 98 m, hai nửa đoạn nối cần 20 m.
    rows = _table(_road(zigzag(118.0001), curves))
    assert [r[2] for r in rows] == [0, 5, 5, 0, -5, -5, 0] or [r[2] for r in rows] == [0, 5, 5, 0, 0, -5, -5, 0]
    assert all(b[0] > a[0] for a, b in itertools.pairwise(rows))
    with pytest.raises(ValueError, match="trước đỉnh 2 dài 12.0 m nhưng các đoạn nối siêu cao cần 20 m"):
        _road(zigzag(110), curves)
    # Chỉ khai ở đỉnh 1: đoạn nối vẫn không được lấn vào đường cong thứ hai.
    with pytest.raises(ValueError, match="trước đỉnh 2 dài 7.0 m nhưng các đoạn nối siêu cao cần 10 m"):
        _road(zigzag(105), [curves[0], {"point": 2, "radius": 49}])
    # Chuyển tiếp của đường cong trước cũng chiếm chỗ: 118 − 49 − (49,34 + 9,99) = 9,7 m.
    with pytest.raises(ValueError, match="trước đỉnh 2 dài 9.7 m nhưng các đoạn nối siêu cao cần 10 m"):
        _road(zigzag(118), [{"point": 1, "radius": 49, "spiral": 20, "superelevation": 5}, curves[1]])
    one = _road(zigzag(118), [curves[0], {"point": 2, "radius": 49}])
    assert len(_table(one)) == 4 and any("Chưa khai siêu cao ở đỉnh 2" in w for w in one.source.warnings)


@pytest.mark.parametrize(("extra", "message"), [
    ({"superelevation": 4}, "hãy nhập chiều dài đoạn nối"),
    ({"runoff": 20}, "chưa có siêu cao"),
    ({"superelevation": 4, "spiral": 40, "runoff": 20}, "trùng với chuyển tiếp"),
    ({"superelevation": 4, "runoff": 120}, "dài hơn đường cong 104.7 m"),
])
def test_impossible_superelevation_is_explained(extra: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _road(_bend(60), [{"point": 1, "radius": 100} | extra])


def test_runoff_must_fit_at_both_ends() -> None:
    # Cung R 340 lấy 196,3 m trên mỗi cánh 200 m, còn 3,7 m cho nửa đoạn nối 10 m.
    with pytest.raises(ValueError, match="trước đỉnh 1 dài 3.7 m"):
        _road(_bend(60), [{"point": 1, "radius": 340, "superelevation": 4, "runoff": 20}])
    x, y = from_wgs84(_PROJECT.crs, (105.90, 20.60))
    points = [list(to_wgs84(_PROJECT.crs, p)) for p in [(x, y), (x + 200, y), (x + 200, y + 50)]]
    with pytest.raises(ValueError, match="cuối tuyến dài 5.0 m nhưng đoạn nối siêu cao cần 10 m"):
        _road(points, [{"point": 1, "radius": 45, "superelevation": 4, "runoff": 20}])


@pytest.mark.parametrize(("pct", "status"), [(5, "pass"), (7, "fail"), (None, "insufficient_data")])
def test_existing_rule_reads_the_declared_superelevation(pct: float | None, status: str) -> None:
    project = _PROJECT.model_copy(update={"road_class": "do_thi", "design_speed_kmh": 40})
    curve = {"point": 1, "radius": 100, "spiral": 40, "superelevation": pct}
    road = _road(_bend(60), [curve]).model_copy(update={"project": project})
    outcomes = {o.rule_id: o.status for o in evaluate(road, load_rules(rules_path("do_thi"), allow_unverified=True)).outcomes}
    assert outcomes["H-SE-DT"] == status


@pytest.mark.parametrize("extra", [{"spiral": 20}, {"runoff": 20}])
def test_variant_moves_superelevation_with_the_curve(extra: dict) -> None:
    project = _PROJECT.model_copy(update={"road_class": "do_thi", "design_speed_kmh": 40})
    road = _road(_bend(60), [{"point": 1, "radius": 55, "superelevation": 5} | extra])
    road = road.model_copy(update={"project": project})
    rules = load_rules(rules_path("do_thi"), allow_unverified=True)
    best = propose_variants(road, rules, budget=60)[0]
    curve = decompose(best.model).curves[0]
    assert curve.radius == 60  # tối thiểu của luật ở 40 km/h
    # Bảng của phương án trùng với bảng của tuyến vẽ thẳng bằng bán kính mới.
    drawn = _road(_bend(60), [{"point": 1, "radius": 60, "superelevation": 5} | extra | (
        {"spiral": curve.spiral_in} if "spiral" in extra else {})])
    assert [r[1:] for r in _table(best.model)] == [r[1:] for r in _table(drawn)]
    assert [r[0] for r in _table(best.model)] == pytest.approx([r[0] for r in _table(drawn)], abs=1e-3)


def test_variant_without_room_for_the_runoff_is_dropped() -> None:
    # Cánh dài 35,1 m: cung R 55 lấy 31,75 m, cung R 60 lấy 34,64 m nên không còn chỗ cho 2 m đoạn nối.
    project = _PROJECT.model_copy(update={"road_class": "do_thi", "design_speed_kmh": 40})
    rules = load_rules(rules_path("do_thi"), allow_unverified=True)
    points = _bend(60, 35.1)
    for extra, found in (({}, True), ({"superelevation": 5, "runoff": 4}, False)):
        road = _road(points, [{"point": 1, "radius": 55} | extra]).model_copy(update={"project": project})
        variants = propose_variants(road, rules, budget=60)
        assert any(decompose(v.model).curves[0].radius >= 60 for v in variants) is found
