from io import BytesIO, StringIO
from math import dist, pi

import ezdxf
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.geo import from_wgs84
from app.drawing.geometry import point_at
from app.drawing.models import Arc, Line, Spiral
from app.drawing.parsers.dxf import parse_dxf, read_dxf_plan
from app.drawing.samples import DEFAULT_DIR, build_model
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


def test_declared_millimetres_and_blocks_are_reported() -> None:
    project = build_model().project
    doc = ezdxf.readfile(_SAMPLE)
    doc.units = 4
    doc.blocks.new("KY_HIEU")
    doc.modelspace().add_blockref("KY_HIEU", (0, 0))
    stream = StringIO()
    doc.write(stream)
    data = stream.getvalue().encode()
    assert any("milimét" in w for w in parse_dxf(data, project).source.warnings)
    warnings = read_dxf_plan(data, project).warnings
    assert any("milimét" in w for w in warnings) and any("1 khối" in w for w in warnings)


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
