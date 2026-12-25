import io
from math import cos, dist, pi, radians, sin

import ezdxf
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.geo import from_wgs84, to_wgs84
from app.drawing.geometry import point_at
from app.drawing.geometry.tangents import decompose, junction_errors
from app.drawing.samples import build_model
from app.drawing.sketch import Sketch, build_sketch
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
