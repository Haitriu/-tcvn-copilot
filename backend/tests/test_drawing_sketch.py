import io

import ezdxf
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.samples import build_model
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
