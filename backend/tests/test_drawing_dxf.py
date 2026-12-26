from io import BytesIO, StringIO
from math import cos, dist, pi, radians, sin, tan
from time import perf_counter

import ezdxf
import numpy as np
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.checks import evaluate
from app.drawing.geo import from_wgs84
from app.drawing.geometry import point_at
from app.drawing.models import Arc, Line, Spiral
from app.drawing.parsers.dxf import DxfPlacement, _groups, _Segment, parse_dxf, read_dxf_plan
from app.drawing.rules import load_rules
from app.drawing.samples import DEFAULT_DIR, build_model
from ezdxf.math import Vec2
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

_SAMPLE = DEFAULT_DIR / "tuyen_mau.dxf"
_WARNING = "DXF chỉ có bình đồ: chưa kiểm trắc dọc và mặt cắt"


def test_sample_alignment() -> None:
    original = build_model()
    model = parse_dxf(_SAMPLE, original.project)
    assert model.source.format == "dxf" and model.source.file == _SAMPLE.name
    assert _WARNING in model.source.warnings
    assert any("dây cung" in w for w in model.source.warnings)
    assert not model.alignment.vertical and not model.typical_sections
    sta = 0.0
    for part, expected in zip(model.alignment.horizontal, original.alignment.horizontal, strict=True):
        assert type(part) is type(expected)
        assert part.sta_start == pytest.approx(sta, abs=0.01)
        assert part.sta_start == pytest.approx(expected.sta_start, abs=1)
        assert part.length == pytest.approx(expected.length, abs=1)
        if isinstance(part, Arc):
            assert part.dir == expected.dir
            assert part.radius == pytest.approx(expected.radius, abs=0.5)
        if isinstance(part, Spiral):
            assert part.A == pytest.approx(expected.A, abs=0.01)
        sta += part.length
    end = sum(e.length for e in original.alignment.horizontal)
    assert sta == pytest.approx(end, abs=1)
    assert point_at(model, sta) == pytest.approx(point_at(original, end), abs=0.01)


@pytest.mark.parametrize("legacy", [True, False])
def test_polyline_and_reversed_line(legacy: bool) -> None:
    doc = ezdxf.new()
    space = doc.modelspace()
    attrs = {"layer": "TIM"}
    space.add_line((0, 0), (5, 0), dxfattribs=attrs)
    points = [(10, 0, -1), (10, -10, 0)]
    if legacy:
        space.add_polyline2d(points, format="xyb", dxfattribs=attrs)
    else:
        space.add_lwpolyline(points, format="xyb", dxfattribs=attrs)
    space.add_line((10, 0), (5.005, 0), dxfattribs=attrs)
    stream = StringIO()
    doc.write(stream)
    stream.seek(0)
    model = parse_dxf(stream, layer="tim", crs="EPSG:5897", design_speed_kmh=80)
    assert model.project.design_speed_kmh == 80 and model.project.crs == "EPSG:5897"
    line, arc = model.alignment.horizontal
    assert isinstance(line, Line) and line.length == pytest.approx(10, abs=0.01)
    assert isinstance(arc, Arc) and arc.dir == "right"
    assert arc.radius == pytest.approx(5)
    assert arc.length == pytest.approx(5 * pi)


@pytest.mark.parametrize("data", [b"", b"not a drawing"])
def test_invalid_dxf(data: bytes) -> None:
    with pytest.raises(ValueError, match="DXF"):
        parse_dxf(data)


def test_missing_layer() -> None:
    with pytest.raises(ValueError, match="THIEU"):
        parse_dxf(BytesIO(_SAMPLE.read_bytes()), layer="THIEU")


def test_dxf_api(settings: Settings, db: Session) -> None:
    make_user(db, "designer", "contributor")
    root = "/drawing/projects"
    with TestClient(create_app(settings)) as client:
        client.headers.update(login_headers(client, "designer"))
        project = build_model().project
        created = client.post(root, json=project.model_dump())
        assert created.status_code == 201
        url = f"{root}/{created.json()['id']}"
        upload = client.post(url + "/files", files={"file": ("tuyen.DXF", _SAMPLE.read_bytes())})
        assert upload.status_code == 200
        assert upload.json()["format"] == "dxf"
        assert _WARNING in upload.json()["warnings"]
        assert client.post(url + "/files", files={"file": ("bad.dxf", b"?")}).status_code == 422
        job = client.post(url + "/process")
        assert job.status_code == 200
        assert client.get(f"/jobs/{job.json()['job_id']}").json()["status"] == "succeeded"
        items = client.get(url + "/violations").json()
        assert any(v["rule_id"] == "H-RMIN" and v["measured"]["value"] == pytest.approx(180) for v in items)
        assert any(v["rule_id"] == "H-TANGENT" for v in items)
        assert not any(v["rule_id"].startswith(("V-", "X-", "G-CUTFILL")) for v in items)
        result = client.get(url + "/model").json()
        assert result["centerline"]["type"] == "LineString"
        assert result["centerline"]["coordinates"][0] == result["km_posts"][0]["coordinates"]
        assert len(result["km_posts"]) > 1
        warnings = result["model"]["source"]["warnings"]
        assert _WARNING in warnings
        assert any("thân đường" in w for w in warnings)
        assert any("G-CUTFILL" in w for w in warnings)
        assert client.get(url + "/corridor.glb").status_code == 409


def test_broken_heading_and_disconnected_chain() -> None:
    doc = ezdxf.new()
    space = doc.modelspace()
    attrs = {"layer": "TIM_TUYEN"}
    space.add_lwpolyline([(0, 0), (10, 0), (10, 10)], dxfattribs=attrs)
    stream = StringIO()
    doc.write(stream)
    model = parse_dxf(stream.getvalue().encode())
    assert point_at(model, 20) == pytest.approx((10, 10))
    space.add_line((10, 10.02), (10, 20), dxfattribs=attrs)
    stream = StringIO()
    doc.write(stream)
    with pytest.raises(ValueError, match="liên tục"):
        parse_dxf(stream.getvalue().encode())


_STRANGE = DEFAULT_DIR / "binh_do_lop_la.dxf"


def _dxf(build) -> bytes:
    doc = ezdxf.new()
    build(doc.modelspace())
    stream = StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


def test_candidates_on_unknown_layers() -> None:
    project = build_model().project
    plan = read_dxf_plan(_STRANGE.read_bytes(), project)
    assert not plan.default_layer
    found = [(c.layer, c.part, c.line is not None) for c in plan.candidates]
    # Khung khép kín không phải ứng viên; nét ở gốc (0, 0) vẫn liệt kê nhưng báo lệch hệ tọa độ.
    assert found == [("C-ROAD-CNTR", 1, True), ("RANH_GPMB", 1, True), ("RANH_GPMB", 2, True), ("GHI_CHU", 1, False)]
    same = parse_dxf(_SAMPLE.read_bytes(), project)
    chosen = parse_dxf(_STRANGE.read_bytes(), project, layer="C-ROAD-CNTR", part=1)
    assert chosen.alignment == same.alignment
    assert any("người dùng chọn" in w for w in chosen.source.warnings)
    assert read_dxf_plan(_SAMPLE.read_bytes(), project).default_layer
    second = parse_dxf(_STRANGE.read_bytes(), project, layer="RANH_GPMB", part=2)
    assert sum(e.length for e in second.alignment.horizontal) == pytest.approx(700)
    with pytest.raises(ValueError, match="không có nét số 3"):
        parse_dxf(_STRANGE.read_bytes(), project, layer="RANH_GPMB", part=3)


def test_preview_follows_arc_and_branch_is_not_a_candidate() -> None:
    project = build_model().project
    x, y = from_wgs84(project.crs, (105.9, 20.6))

    def build(msp) -> None:
        # Cung 90 độ bán kính 100 rẽ trái, nối sau đoạn thẳng 50 m.
        msp.add_line((x - 50, y), (x, y), dxfattribs={"layer": "A"})
        msp.add_arc((x, y + 100), 100, 270, 360, dxfattribs={"layer": "A"})
        for end in ((x + 900, y), (x, y + 900), (x - 900, y)):
            msp.add_line((x, y), end, dxfattribs={"layer": "NHANH"})

    plan = read_dxf_plan(_dxf(build), project)
    assert [c.layer for c in plan.candidates] == ["A"]
    points = [from_wgs84(project.crs, p) for p in plan.candidates[0].line]
    if dist(points[0], (x - 50, y)) > 1:
        points.reverse()
    assert dist(points[0], (x - 50, y)) < 0.01 and dist(points[-1], (x + 100, y + 100)) < 0.01
    assert len(points) > 10
    assert all(dist(p, (x, y + 100)) == pytest.approx(100, abs=0.01) for p in points[1:])


def test_declared_millimetres_are_reported() -> None:
    project = build_model().project
    doc = ezdxf.readfile(_SAMPLE)
    doc.units = 4
    stream = StringIO()
    doc.write(stream)
    data = stream.getvalue().encode()
    assert any("milimét" in w for w in parse_dxf(data, project).source.warnings)
    warnings = read_dxf_plan(data, project).warnings
    assert any("milimét" in w for w in warnings)


def test_choose_layer_through_api(settings: Settings, db: Session) -> None:
    make_user(db, "designer", "contributor")
    with TestClient(create_app(settings)) as client:
        client.headers.update(login_headers(client, "designer"))
        created = client.post("/drawing/projects", json=build_model().project.model_dump())
        url = f"/drawing/projects/{created.json()['id']}"
        file = {"file": ("binh-do.dxf", _STRANGE.read_bytes())}
        assert client.post(url + "/files", files=file).status_code == 422
        plan = client.post(url + "/dxf-plan", files=file)
        assert plan.status_code == 200
        best = plan.json()["candidates"][0]
        chosen = client.post(url + "/files", params={"layer": best["layer"], "part": best["part"]}, files=file)
        assert chosen.status_code == 200, chosen.text
        job = client.post(url + "/process")
        assert client.get(f"/jobs/{job.json()['job_id']}").json()["status"] == "succeeded"
        assert any(v["rule_id"] == "H-RMIN" for v in client.get(url + "/violations").json())
        assert any("C-ROAD-CNTR" in w for w in client.get(url + "/model").json()["model"]["source"]["warnings"])
        assert client.post(url + "/dxf-plan", files={"file": ("a.xml", b"<a/>")}).status_code == 422
        assert client.post(url + "/dxf-plan", files={"file": ("a.dxf", b"?")}).status_code == 422


_ORIGIN = (587000.0, 2322000.0)


def _kinked(skew: float, turn: int = 1, scale: float = 1, swap: bool = False) -> tuple[bytes, list]:
    """Thẳng 100 m, cung R=200 góc 45°, thẳng 80 m; đoạn đầu lệch `skew` độ so với tiếp tuyến của cung."""
    a, s = radians(45), radians(skew)
    x, y = _ORIGIN
    end = (x + 200 * sin(a), y + turn * 200 * (1 - cos(a)))
    points = [
        (x - 100 * cos(s), y - 100 * sin(s), 0),
        (x, y, turn * tan(a / 4)),
        (*end, 0),
        (end[0] + 80 * cos(a), end[1] + turn * 80 * sin(a), 0),
    ]
    drawn = [(100 + r * 200 * a, (x + 200 * sin(r * a), y + turn * 200 * (1 - cos(r * a)))) for r in (0, 0.5, 1)]
    points = [(v * scale, u * scale, -b) if swap else (u * scale, v * scale, b) for u, v, b in points]
    return _dxf(lambda m: m.add_lwpolyline(points, format="xyb", dxfattribs={"layer": "TIM_TUYEN"})), drawn


@pytest.mark.parametrize("turn", [1, -1])
@pytest.mark.parametrize("skew", [0, 0.02, 1, 5, 20, -20])
def test_arc_not_tangent_to_line_stays_on_drawing(skew: float, turn: int) -> None:
    data, drawn = _kinked(skew, turn)
    model = parse_dxf(data, build_model().project)
    for sta, point in drawn:
        for at in (sta - 1e-6, sta, sta + 1e-6):
            assert dist(point_at(model, at), point) < 0.01
    kinks = [w for w in model.source.warnings if "gãy góc" in w]
    if abs(skew) < 0.1:
        assert not kinks
    else:
        assert len(kinks) == 1 and f"{abs(skew):.2f}° tại lý trình 100.00 m" in kinks[0]
    # Tuyến tiếp tuyến không được thêm yếu tố nào.
    assert len(model.alignment.horizontal) == (3 if skew == 0 else 4)


def test_second_arc_with_kink_stays_on_drawing() -> None:
    data = _dxf(
        lambda m: m.add_lwpolyline(
            [(0, 0, 1), (100, 0, 0.5), (200, 0, 0), (300, 50, 0)], format="xyb", dxfattribs={"layer": "TIM_TUYEN"}
        )
    )
    model = parse_dxf(data)
    for part, end in zip([p for p in model.alignment.horizontal if p.length], [(100, 0), (200, 0), (300, 50)]):
        assert point_at(model, part.sta_start + part.length - 1e-6) == pytest.approx(end, abs=0.01)
    assert any("2 điểm gãy góc" in w for w in model.source.warnings)


def test_short_tangent_between_kinked_arcs_is_still_a_finding() -> None:
    vertices = [(0, 0, 0), (100, 0, 0.2), (200, 0, 0), (230, 0, 0.2), (330, 0, 0), (400, 0, 0)]
    model = parse_dxf(
        _dxf(lambda m: m.add_lwpolyline(vertices, format="xyb", dxfattribs={"layer": "TIM_TUYEN"}))
    )
    assert any(isinstance(e, Line) and not e.length for e in model.alignment.horizontal)
    rules = [r for r in load_rules(allow_unverified=True) if r.id == "H-TANGENT"]
    found = evaluate(model, rules).violations
    # Chỉ đoạn thẳng 30 m thật, không báo đoạn 0 m đặt lại hướng.
    assert [(v.sta_from, v.sta_to) for v in found] == [pytest.approx((202.65, 232.65), abs=0.01)]


@pytest.mark.parametrize("with_arc", [True, False])
def test_short_chords_that_are_not_a_spiral_stay_on_drawing(with_arc: bool) -> None:
    # Dây cung 2 m đổi hướng đều 0,04 rad: là cung tròn chia nhỏ, không phải đường cong chuyển tiếp.
    points, angle = [(0.0, 0.0), (100.0, 0.0)], 0.0
    for _ in range(20):
        angle += 0.04
        points.append((points[-1][0] + 2 * cos(angle), points[-1][1] + 2 * sin(angle)))
    end = (points[-1][0] + 50 * cos(angle), points[-1][1] + 50 * sin(angle))
    vertices = [(*p, 0) for p in points] + [(*end, 0)]
    if with_arc:
        vertices[-2] = (*points[-1], 0.2)
    model = parse_dxf(
        _dxf(lambda m: m.add_lwpolyline(vertices, format="xyb", dxfattribs={"layer": "TIM_TUYEN"}))
    )
    for n in range(20):
        assert dist(point_at(model, 100 + 2 * n), points[n + 1]) < 0.05
    last = model.alignment.horizontal[-1]
    assert dist(point_at(model, last.sta_start + last.length), end) < 0.05
    assert any("giữ nguyên 20 dây cung" in w for w in model.source.warnings)


def test_coordinates_outside_project_zone_are_reported() -> None:
    project = build_model().project

    def found(**kind) -> list[str]:
        data, _ = _kinked(0, **kind)
        parsed = [w for w in parse_dxf(data, project).source.warnings if "vùng hợp lý" in w]
        plan = [w for w in read_dxf_plan(data, project).warnings if "đặt lên bản đồ" in w]
        assert len(plan) == len(parsed) and all(project.crs in w for w in plan)
        return parsed

    assert found() == []
    (warning,) = found(scale=0.001)
    assert "kiểm tra đơn vị" in warning and project.crs in warning


@pytest.mark.parametrize("kind", ["dup", "cloud", "layers"])
def test_dense_drawing_is_read_in_linear_time(kind: str) -> None:
    project = build_model().project
    x, y = _ORIGIN

    def build(msp) -> None:
        for i in range(6000):
            a = (x + i % 80 * 1e-4, y + i // 80 * 1e-4) if kind == "cloud" else (x, y + i * (kind == "layers"))
            msp.add_line(a, (x + 5, y + i), dxfattribs={"layer": f"L{i}" if kind == "layers" else "A"})

    data = _dxf(build)
    start = perf_counter()
    plan = read_dxf_plan(data, project)
    assert perf_counter() - start < 5
    assert len(plan.candidates) == (20 if kind == "layers" else 0)


def test_points_join_across_grid_cells_within_tolerance() -> None:
    # Khe hở 9 mm nối, 11 mm không nối, ở mọi vị trí so với ô lưới.
    for shift in range(12):
        for gap, count in ((0.009, 1), (0.011, 2)):
            groups = _groups(
                [
                    _Segment(Vec2(-5, 0), Vec2(shift / 1000, 0), 5),
                    _Segment(Vec2(shift / 1000 + gap * 0.6, gap * 0.8), Vec2(9, 0), 9),
                ]
            )
            assert len(groups) == count


def _in_units(units: int, scale: float, name: str = "TIM_TUYEN") -> bytes:
    """Tuyến thẳng, cong, thẳng vẽ theo đơn vị `scale`, kèm khung bản vẽ ở gốc và khai báo đơn vị `units`."""
    data, _ = _kinked(0, scale=scale)
    doc = ezdxf.read(StringIO(data.decode()))
    doc.units = units
    for entity in doc.modelspace():
        entity.dxf.layer = name
    doc.modelspace().add_line((0, 0), (420, 0), dxfattribs={"layer": "KHUNG"})
    stream = StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


@pytest.mark.parametrize(("units", "scale", "name"), [
    (4, 1000, "milimét"), (0, 1000, "milimét"), (6, 1000, "milimét"), (5, 100, "xentimét"), (2, 1 / 0.3048, "foot"),
])  # fmt: skip
def test_units_are_converted_when_only_then_the_line_is_in_the_project_zone(units: int, scale: float, name: str) -> None:
    project = build_model().project
    data, expected = _in_units(units, scale), parse_dxf(_in_units(6, 1), project)
    model = parse_dxf(data, project)
    assert [e.length for e in model.alignment.horizontal] == pytest.approx(
        [e.length for e in expected.alignment.horizontal], abs=1e-5
    )
    assert model.alignment.horizontal[0].start == pytest.approx(expected.alignment.horizontal[0].start, abs=1e-5)
    (arc,) = (e for e in model.alignment.horizontal if isinstance(e, Arc))
    assert (arc.radius, arc.dir) == (pytest.approx(200), "left")
    plan = read_dxf_plan(data, project)
    best = next(c for c in plan.candidates if c.layer == "TIM_TUYEN")
    assert best.length_m == pytest.approx(100 + 50 * pi + 80, abs=1e-4) and best.line
    for warnings in (plan.warnings, model.source.warnings):
        assert any(f"Bản vẽ dùng {name}: đã đổi tọa độ sang mét" in w for w in warnings)
        assert not any("đọc tọa độ như mét" in w or "vùng hợp lý" in w for w in warnings)


def test_metre_drawing_that_declares_millimetres_is_not_shrunk() -> None:
    project = build_model().project
    model = parse_dxf(_in_units(4, 1), project)
    assert sum(e.length for e in model.alignment.horizontal) == pytest.approx(100 + 50 * pi + 80, abs=1e-4)
    assert any("giữ nguyên là mét" in w for w in model.source.warnings)


def test_local_coordinates_or_missing_zone_are_not_converted() -> None:
    project = build_model().project
    local = _dxf(lambda m: m.add_line((0, 0), (5000, 0), dxfattribs={"layer": "TIM_TUYEN"}))
    assert parse_dxf(local, project).alignment.horizontal[0].length == 5000
    assert parse_dxf(_in_units(4, 1000)).alignment.horizontal[0].length == pytest.approx(100_000)


def test_long_stray_line_does_not_hide_the_units() -> None:
    def draw(m) -> None:
        m.add_line((0, 0), (1e9, 0), dxfattribs={"layer": "TIM"})
        m.add_line((587e6, 2322e6), (587.3e6, 2322e6), dxfattribs={"layer": "TIM"})

    project = build_model().project
    chosen = next(c for c in read_dxf_plan(_dxf(draw), project).candidates if c.line)
    model = parse_dxf(_dxf(draw), project, layer=chosen.layer, part=chosen.part)
    assert chosen.length_m == model.alignment.horizontal[0].length == pytest.approx(300)


def test_millimetre_drawing_through_api(settings: Settings, db: Session) -> None:
    make_user(db, "designer", "contributor")
    with TestClient(create_app(settings)) as client:
        client.headers.update(login_headers(client, "designer"))
        created = client.post("/drawing/projects", json=build_model().project.model_dump())
        url = f"/drawing/projects/{created.json()['id']}"
        upload = client.post(url + "/files", files={"file": ("mm.dxf", _in_units(4, 1000))})
        assert upload.status_code == 200, upload.text
        job = client.post(url + "/process")
        assert client.get(f"/jobs/{job.json()['job_id']}").json()["status"] == "succeeded"
        found = [v for v in client.get(url + "/violations").json() if v["rule_id"] == "H-RMIN"]
        assert found and found[0]["measured"]["value"] == pytest.approx(200)


@pytest.mark.parametrize("turn", [1, -1])
@pytest.mark.parametrize("scale", [1, 1000])
def test_north_first_drawing_is_read_in_its_true_place_and_turn(turn: int, scale: float) -> None:
    project = build_model().project
    data, drawn = _kinked(0, turn, scale=scale, swap=True)
    model = parse_dxf(data, project)
    for sta, point in drawn:
        assert dist(point_at(model, sta), point) < 0.01
    (arc,) = (e for e in model.alignment.horizontal if isinstance(e, Arc))
    assert (arc.dir, arc.radius) == ("left" if turn > 0 else "right", pytest.approx(200))
    plan = read_dxf_plan(data, project)
    straight = read_dxf_plan(_kinked(0, turn)[0], project)
    assert plan.candidates[0].line == [pytest.approx(p, abs=1e-8) for p in straight.candidates[0].line]
    for warnings in (plan.warnings, model.source.warnings):
        assert any("đã đổi chỗ hai trục" in w for w in warnings)
        assert any("Bản vẽ dùng milimét" in w for w in warnings) == (scale == 1000)
        assert not any("vùng hợp lý" in w for w in warnings)


def test_usual_axis_order_is_never_swapped() -> None:
    model = parse_dxf(_kinked(0)[0], build_model().project)
    assert not any("hai trục" in w for w in model.source.warnings)


def _block_doc(inner: str = "0", **insert) -> ezdxf.document.Drawing:
    """Tuyến thẳng 100 m, cung R=200, thẳng 80 m nằm trong khối, chèn tại `_ORIGIN`."""
    doc = ezdxf.new()
    a = radians(45)
    end = (200 * sin(a), 200 * (1 - cos(a)))
    points = [(-100, 0, 0), (0, 0, tan(a / 4)), (*end, 0), (end[0] + 80 * cos(a), end[1] + 80 * sin(a), 0)]
    doc.blocks.new("TUYEN").add_lwpolyline(points, format="xyb", dxfattribs={"layer": inner})
    doc.modelspace().add_blockref("TUYEN", _ORIGIN, dxfattribs={"layer": "TIM_TUYEN", **insert})
    return doc


def _bytes(doc: ezdxf.document.Drawing) -> bytes:
    stream = StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


@pytest.mark.parametrize(("insert", "heading", "turn"), [
    ({}, 90, "left"), ({"rotation": 90}, 0, "left"), ({"yscale": -1}, 90, "right"),
])  # fmt: skip
def test_centreline_inside_a_block_is_read_in_place(insert: dict, heading: float, turn: str) -> None:
    project = build_model().project
    data = _bytes(_block_doc(**insert))
    model = parse_dxf(data, project)
    line, arc, _ = model.alignment.horizontal
    assert (line.length, line.bearing_deg) == (pytest.approx(100), pytest.approx(heading, abs=1e-6))
    assert (arc.radius, arc.dir) == (pytest.approx(200), turn)
    assert point_at(model, 100) == pytest.approx(_ORIGIN, abs=1e-3)
    plan = read_dxf_plan(data, project)
    assert plan.default_layer and [c.layer for c in plan.candidates] == ["TIM_TUYEN"] and plan.candidates[0].line
    assert not any("khối" in w for w in plan.warnings)


def test_block_line_on_its_own_layer_and_nested_blocks() -> None:
    project = build_model().project
    doc = _block_doc("C-ROAD")
    outer = doc.blocks.new("NGOAI")
    outer.add_blockref("TUYEN", (10, 0), dxfattribs={"layer": "KHAC"})
    doc.modelspace().add_blockref("NGOAI", (_ORIGIN[0], _ORIGIN[1] + 500))
    plan = read_dxf_plan(_bytes(doc), project)
    assert [(c.layer, c.part) for c in plan.candidates] == [("C-ROAD", 1), ("C-ROAD", 2)]
    second = parse_dxf(_bytes(doc), project, layer="C-ROAD", part=2)
    assert point_at(second, 100) == pytest.approx((_ORIGIN[0] + 10, _ORIGIN[1] + 500), abs=1e-3)


def test_symbols_in_blocks_do_not_disturb_the_drawn_line() -> None:
    project = build_model().project
    doc = ezdxf.read(StringIO(_kinked(0)[0].decode()))
    doc.blocks.new("COC").add_line((0, -5), (0, 5))
    for n in range(3):
        doc.modelspace().add_blockref("COC", (_ORIGIN[0] - 10 * n, _ORIGIN[1]), dxfattribs={"layer": "TIM_TUYEN"})
    data = _bytes(doc)
    assert parse_dxf(data, project).alignment == parse_dxf(_kinked(0)[0], project).alignment
    plan = read_dxf_plan(data, project)
    assert plan.default_layer and (plan.candidates[0].part, len(plan.candidates)) == (1, 4)
    assert parse_dxf(data, project, part=2).alignment.horizontal[0].length == pytest.approx(10)


def test_oversized_blocks_are_skipped_quickly_and_reported() -> None:
    project = build_model().project
    doc = _block_doc()
    doc.blocks.new("B0").add_line((0, 0), (1, 0))
    for level in range(1, 7):  # khối lồng nhau, 10 lần mỗi tầng: một triệu nét
        block = doc.blocks.new(f"B{level}")
        for n in range(10):
            block.add_blockref(f"B{level - 1}", (n, 0))
    for _ in range(50):
        doc.modelspace().add_blockref("B6", (0, 0))
    doc.modelspace().add_blockref("B0", (0, 0), dxfattribs={"row_count": 30000, "column_count": 30000, "row_spacing": 1})
    data, began = _bytes(doc), perf_counter()
    plan = read_dxf_plan(data, project)
    assert perf_counter() - began < 20
    assert plan.default_layer
    assert any("Bỏ qua 51 khối" in w for w in plan.warnings)


def test_external_references_are_reported() -> None:
    doc = _block_doc()
    doc.add_xref_def("nen.dwg", "NEN")
    doc.modelspace().add_blockref("NEN", (0, 0))
    plan = read_dxf_plan(_bytes(doc), build_model().project)
    assert any("1 tệp ngoài (XREF)" in w for w in plan.warnings) and plan.default_layer


def test_block_budget_is_kept_for_the_centreline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.drawing.parsers.dxf._MAX_BLOCK_ENTITIES", 100)
    project = build_model().project

    def plan(big: int, small: int):
        doc = ezdxf.new()
        for name, lines in ("LON", 200), ("CAY", 1):
            block = doc.blocks.new(name)
            for n in range(lines):
                block.add_line((0, 3 * n), (1, 3 * n), dxfattribs={"layer": name})
        for name, count in ("LON", big), ("CAY", small):
            for n in range(count):
                doc.modelspace().add_blockref(name, (5 * n, 0))
        source = _block_doc()
        doc.blocks.new("TUYEN").add_foreign_entity(source.blocks.get("TUYEN")[0])
        doc.modelspace().add_blockref("TUYEN", _ORIGIN, dxfattribs={"layer": "TIM_TUYEN"})
        return read_dxf_plan(_bytes(doc), project)

    # Ký hiệu chèn nhiều lần dùng hết hạn mức thì tim tuyến, chèn một lần và nằm cuối tệp, vẫn được đọc.
    assert plan(0, 80).default_layer
    # Khối quá lớn chèn nhiều lần chỉ tốn công một lần, không lấy hết phần của khối khác.
    found = plan(25, 26)
    assert any(c.layer == "CAY" for c in found.candidates) and any("Bỏ qua 25 khối" in w for w in found.warnings)


def _local(scale: float = 1, turn: int = 1) -> bytes:
    """Tuyến 100 m thẳng, cung R=200 góc 45°, 80 m thẳng; vẽ từ gốc (40, 25), không theo hệ dự án."""
    a = radians(45)
    end = (200 * sin(a), turn * 200 * (1 - cos(a)))
    points = [(-100, 0, 0), (0, 0, turn * tan(a / 4)), (*end, 0), (end[0] + 80 * cos(a), end[1] + turn * 80 * sin(a), 0)]
    points = [((x + 40) * scale, (y + 25) * scale, b) for x, y, b in points]
    return _dxf(lambda m: m.add_lwpolyline(points, format="xyb", dxfattribs={"layer": "TIM"}))


_START, _TOWARD = (105.90, 20.60), (105.903, 20.601)


@pytest.mark.parametrize("turn", [1, -1])
@pytest.mark.parametrize(("scale", "unit"), [(1, 1), (10, 0.1), (100, 0.01), (1000, 0.001)])
def test_local_drawing_is_placed_by_two_points_without_stretching(scale: float, unit: float, turn: int) -> None:
    project = build_model().project
    data = _local(scale, turn)
    (candidate,) = read_dxf_plan(data, project).candidates
    assert candidate.line is None and candidate.shape[0] == (0, 0)
    assert candidate.shape[-1] == pytest.approx((scale * (100 + 280 * sin(pi / 4)), turn * scale * (200 - 120 * cos(pi / 4))))
    model = parse_dxf(data, project, layer="TIM", part=1, place=DxfPlacement(start=_START, toward=_TOWARD, unit_m=unit))
    length = 100 + 50 * pi + 80
    assert [e.length for e in model.alignment.horizontal] == pytest.approx([100, 50 * pi, 80], abs=1e-6)
    (arc,) = (e for e in model.alignment.horizontal if isinstance(e, Arc))
    assert (arc.radius, arc.dir) == (pytest.approx(200), "left" if turn > 0 else "right")
    first, toward = from_wgs84(project.crs, _START), from_wgs84(project.crs, _TOWARD)
    assert point_at(model, 0) == pytest.approx(first, abs=1e-6)
    last = point_at(model, length - 1e-9)
    # Cuối tuyến nằm trên tia từ điểm 1 qua điểm 2, đúng khoảng cách của bản vẽ.
    ray = [(b - a) / dist(first, toward) for a, b in zip(first, toward)]
    drawn = dist((0, 0), candidate.shape[-1]) * unit
    assert last == pytest.approx([a + drawn * r for a, r in zip(first, ray)], abs=1e-4)
    assert any("do người dùng chọn trên bản đồ" in w and f"{unit:g} m" in w for w in model.source.warnings)
    assert not any("vùng hợp lý" in w or "đọc tọa độ như mét" in w for w in model.source.warnings)


def test_flipped_local_drawing_turns_the_other_way() -> None:
    project = build_model().project
    place = {"start": _START, "toward": _TOWARD}
    plain, flipped = (
        parse_dxf(_local(turn=turn), project, layer="TIM", place=DxfPlacement(**place, swap_axes=swap))
        for turn, swap in ((-1, False), (1, True))
    )
    # Lật bản vẽ rẽ trái cho đúng tuyến của bản vẽ rẽ phải, cùng chỗ và cùng kích thước.
    for sta in (0, 60, 150, 250, 330):
        assert point_at(flipped, sta) == pytest.approx(point_at(plain, sta), abs=1e-4)
    assert [getattr(e, "dir", None) for e in flipped.alignment.horizontal] == [None, "right", None]
    assert any("đã lật hình" in w for w in flipped.source.warnings)
    assert not any("đã lật hình" in w for w in plain.source.warnings)


def test_drawing_already_in_place_has_no_shape_to_place() -> None:
    doc = ezdxf.read(StringIO(_kinked(0)[0].decode()))
    doc.modelspace().add_line((0, 0), (300, 0), dxfattribs={"layer": "GHI_CHU"})
    drawn, stray = read_dxf_plan(_bytes(doc), build_model().project).candidates
    assert drawn.line and stray.line is None and drawn.shape is stray.shape is None


@pytest.mark.parametrize(("place", "message"), [
    ({"start": _START, "toward": _START}, "gần trùng nhau"),
    ({"start": (2.35, 48.85), "toward": _TOWARD}, "ngoài vùng hỗ trợ"),
])  # fmt: skip
def test_unusable_placement_is_refused(place: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_dxf(_local(), build_model().project, layer="TIM", place=DxfPlacement(**place))


def test_place_local_drawing_through_api(settings: Settings, db: Session) -> None:
    make_user(db, "designer", "contributor")
    with TestClient(create_app(settings)) as client:
        client.headers.update(login_headers(client, "designer"))
        created = client.post("/drawing/projects", json=build_model().project.model_dump())
        url = f"/drawing/projects/{created.json()['id']}"
        file = {"file": ("cuc-bo.dxf", _local(1000))}
        params = {"layer": "TIM", "part": 1, "start": _START, "toward": _TOWARD, "unit_m": 0.001, "swap_axes": True}
        for bad in {"toward": None}, {"start": [105.9]}, {"unit_m": 0.5}, {"start": [205, 20]}:
            sent = {k: v for k, v in (params | bad).items() if v is not None}
            assert client.post(url + "/files", params=sent, files=file).status_code == 422
        assert client.post(url + "/files", params=params, files={"file": ("a.xml", b"<a/>")}).status_code == 422
        assert client.post(url + "/files", params=params, files=file).status_code == 200
        # Khai thêm mặt cắt tạo phiên bản mới, chỗ đặt phải còn nguyên.
        state = client.get(url + "/supplement").json()
        section = {"lanes": 2, "lane_width": 3.5, "shoulder_width": 0, "median_width": 0, "crown_pct": 2}
        saved = client.post(url + "/supplement", json={"revision": state["revision"], "confirmed": True, "section": section})
        assert saved.status_code == 201, saved.text
        job = client.post(url + "/process")
        assert client.get(f"/jobs/{job.json()['job_id']}").json()["status"] == "succeeded"
        line = client.get(url + "/model").json()["centerline"]["coordinates"]
        assert line[0][:2] == pytest.approx(_START, abs=1e-7)
        elements = client.get(url + "/model").json()["model"]["alignment"]["horizontal"]
        assert [e["dir"] for e in elements if e["type"] == "arc"] == ["right"]
        found = [v for v in client.get(url + "/violations").json() if v["rule_id"] == "H-RMIN"]
        assert found and found[0]["measured"]["value"] == pytest.approx(200)


def _design(shares: list[float], radius: float, side: int, step: float = 10) -> tuple[list[tuple[float, float]], float]:
    """Điểm cách `step` m trên tuyến thẳng, chuyển tiếp, cung, chuyển tiếp, thẳng; và hướng cuối (rad)."""
    marks = np.cumsum([0, *shares])
    s = np.linspace(0, marks[-1], round(marks[-1] / 0.05) + 1)
    k = np.interp(s, marks[1:5], [0, 1, 1, 0], left=0, right=0) * side / radius
    h = s[1]
    angle = np.concatenate([[0], np.cumsum((k[1:] + k[:-1]) / 2) * h])
    path = complex(*_ORIGIN) + np.concatenate([[0], np.cumsum(np.exp(1j * (angle[1:] + angle[:-1]) / 2)) * h])
    return [(p.real, p.imag) for p in path[:: round(step / h)]], angle[-1]


def _shape(model) -> list[tuple[str, float]]:
    return [(e.type, e.length) for e in model.alignment.horizontal]


_TIM = {"layer": "TIM_TUYEN"}


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("scale", [1, 1000])
def test_one_spline_gives_back_the_designed_curve(side: int, scale: float) -> None:
    points, _ = _design([60, 70, 120, 50, 100], 250, side)
    project = build_model().project
    data = _dxf(lambda m: m.add_spline([(x * scale, y * scale) for x, y in points], dxfattribs=_TIM))
    plan = read_dxf_plan(data, project)
    assert plan.default_layer and plan.candidates[0].length_m == pytest.approx(400, abs=0.01)
    model = parse_dxf(data, project)
    kinds = ["line", "spiral", "arc", "spiral", "line"]
    assert [k for k, _ in _shape(model)] == kinds
    assert [v for _, v in _shape(model)] == pytest.approx([60, 70, 120, 50, 100], abs=0.1)
    arc = model.alignment.horizontal[2]
    assert (arc.radius, arc.dir) == (pytest.approx(250, abs=0.1), "left" if side > 0 else "right")
    last = model.alignment.horizontal[-1]
    for n, p in enumerate(points):
        assert dist(point_at(model, min(10 * n, last.sta_start + last.length)), p) < 0.05
    assert any("Bán kính là số suy ra" in w for w in model.source.warnings)


@pytest.mark.parametrize("reverse", [False, True])
def test_spline_transitions_between_line_and_arc(reverse: bool) -> None:
    before, _ = _design([0, 80, 0, 0, 0.001], 300, 1, 5)
    whole, end = _design([0, 80, 150, 80, 0], 300, 1, 5)
    assert dist(before[-1], whole[16]) < 0.01
    first, last = whole[:17], whole[46:]
    if reverse:
        first, last = first[::-1], last[::-1]
    middle = whole[31]
    a, b = whole[16], whole[46]
    chord = dist(a, b)
    rise = dist(middle, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))

    def build(msp) -> None:
        msp.add_line((_ORIGIN[0] - 100, _ORIGIN[1]), _ORIGIN, dxfattribs=_TIM)
        msp.add_spline(first, dxfattribs=_TIM)
        msp.add_lwpolyline([(*a, 2 * rise / chord), (*b, 0)], format="xyb", dxfattribs=_TIM)
        msp.add_spline(last, dxfattribs=_TIM)
        tip = whole[-1]
        msp.add_line(tip, (tip[0] + 120 * cos(end), tip[1] + 120 * sin(end)), dxfattribs=_TIM)

    data, project = _dxf(build), build_model().project
    model = parse_dxf(data, project)
    assert [k for k, _ in _shape(model)] == ["line", "spiral", "arc", "spiral", "line"]
    assert [v for _, v in _shape(model)] == pytest.approx([100, 80, 150, 80, 120], abs=0.02)
    assert model.alignment.horizontal[2].radius == pytest.approx(300, abs=0.05)
    assert not any("gãy góc" in w for w in model.source.warnings)
    # Chỉ liệt kê cả tuyến, không liệt kê lại từng mảnh của nó.
    (found,) = read_dxf_plan(data, project).candidates
    assert (found.length_m, found.segments) == (pytest.approx(530, abs=0.02), 5)
    assert _shape(parse_dxf(data, project, layer="TIM_TUYEN", part=found.part)) == _shape(model)


def test_straight_and_round_curves_keep_their_exact_shape() -> None:
    project = build_model().project
    x, y = _ORIGIN
    straight = parse_dxf(_dxf(lambda m: m.add_spline([(x, y), (x + 30, y + 40), (x + 60, y + 80)], dxfattribs=_TIM)), project)
    assert _shape(straight) == [("line", pytest.approx(100))]

    def quarter(msp) -> None:
        msp.add_line((x - 50, y), (x, y), dxfattribs=_TIM)
        msp.add_ellipse((x, y + 200), (200, 0), 1, 1.5 * pi, 2 * pi, dxfattribs=_TIM)

    model = parse_dxf(_dxf(quarter), project)
    assert _shape(model) == [("line", pytest.approx(50)), ("arc", pytest.approx(100 * pi))]
    assert model.alignment.horizontal[1].radius == pytest.approx(200)
    assert not any("suy ra" in w for w in model.source.warnings)


def test_spline_inside_a_block_and_in_local_coordinates() -> None:
    points, _ = _design([60, 70, 120, 50, 100], 250, 1)
    x, y = _ORIGIN
    doc = ezdxf.new()
    doc.blocks.new("TUYEN").add_spline([(u - x, v - y) for u, v in points], dxfattribs={"layer": "0"})
    doc.modelspace().add_blockref("TUYEN", _ORIGIN, dxfattribs=_TIM)
    project = build_model().project
    model = parse_dxf(_bytes(doc), project)
    assert [v for _, v in _shape(model)] == pytest.approx([60, 70, 120, 50, 100], abs=0.1)

    local = _dxf(lambda m: m.add_spline([(v - y, u - x) for u, v in points], dxfattribs=_TIM))
    place = DxfPlacement(start=_START, toward=_TOWARD, swap_axes=True)
    placed = parse_dxf(local, project, place=place)
    assert [v for _, v in _shape(placed)] == pytest.approx([60, 70, 120, 50, 100], abs=0.1)
    assert placed.alignment.horizontal[2].dir == "left"
    shape = read_dxf_plan(local, project).candidates[0].shape
    assert len(shape) > 20 and shape[0] == (0, 0)


def test_free_curves_are_refused_and_loose_ones_reported() -> None:
    project = build_model().project
    x, y = _ORIGIN
    free = [(x, y), (x + 300, y + 40), (x + 500, y + 200), (x + 900, y + 210), (x + 1300, y - 50)]
    with pytest.raises(ValueError, match="cong tự do"):
        parse_dxf(_dxf(lambda m: m.add_spline(free, dxfattribs=_TIM)), project)

    def loose(msp) -> None:
        msp.add_line((x, y), (x + 100, y), dxfattribs=_TIM)
        msp.add_spline([(u, v + 500) for u, v in free], dxfattribs=_TIM)
        msp.add_ellipse((x, y), (5, 0), 0.5, dxfattribs=_TIM)  # khép kín

    model = parse_dxf(_dxf(loose), project)
    assert _shape(model) == [("line", pytest.approx(100))]
    assert any("còn 1 nét SPLINE" in w for w in model.source.warnings)


def test_oval_is_read_as_several_arcs() -> None:
    project = build_model().project
    model = parse_dxf(_dxf(lambda m: m.add_ellipse(_ORIGIN, (300, 0), 0.5, 0, pi / 2, dxfattribs=_TIM)), project)
    end = sum(v for _, v in _shape(model))
    for t in np.linspace(0, pi / 2, 30):
        p = (_ORIGIN[0] + 300 * cos(t), _ORIGIN[1] + 150 * sin(t))
        assert min(dist(point_at(model, s), p) for s in np.linspace(0, end, 1500)) < 0.2
    assert any("Bán kính là số suy ra" in w for w in model.source.warnings)


def test_layers_full_of_curves_and_broken_curves_are_reported() -> None:
    project = build_model().project
    x, y = _ORIGIN

    def build(msp) -> None:
        msp.add_line((x, y), (x + 100, y), dxfattribs=_TIM)
        msp.add_spline(dxfattribs=_TIM).control_points = [(x, y, 0), (x + 5, y, 0)]  # thiếu điểm, bộ đọc tự xóa
        flat = msp.add_spline(dxfattribs=_TIM)
        flat.control_points, flat.knots = [(x, y), (x + 5, y), (x + 9, y + 1), (x + 12, y)], [0] * 8
        for i in range(3000):
            msp.add_spline([(x + 10 * j, y + i + j % 2) for j in range(20)], dxfattribs={"layer": "DONG_MUC"})

    data = _dxf(build)
    start = perf_counter()
    plan = read_dxf_plan(data, project)
    assert perf_counter() - start < 5
    assert [c.layer for c in plan.candidates] == ["TIM_TUYEN"]
    assert any("DONG_MUC có 3000 nét" in w for w in plan.warnings)
    warnings = parse_dxf(data, project).source.warnings
    assert any("TIM_TUYEN có 1 nét SPLINE hoặc ELLIPSE bị lỗi" in w for w in warnings)
    assert any("Tệp có 1 nét SPLINE hoặc ELLIPSE bị lỗi" in w for w in warnings)
    assert not any("DONG_MUC" in w for w in warnings)
