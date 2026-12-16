from io import BytesIO, StringIO
from math import pi

import ezdxf
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.geometry import point_at
from app.drawing.models import Arc, Line, Spiral
from app.drawing.parsers.dxf import parse_dxf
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
