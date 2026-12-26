import json
import struct
from collections.abc import Iterator
from io import BytesIO

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing import RoadModel, Violation
from app.drawing.geo import SAMPLE_DIR
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

_ROOT = "/drawing/projects"
_PROJECT = {"name": "Dự án mẫu", "crs": "EPSG:9207", "design_speed_kmh": 100, "terrain": "dong_bang"}
_WRITES = [
    (_ROOT, {"json": _PROJECT}),
    (f"{_ROOT}/mau/files", {"files": {"file": ("tuyen.xml", b"noi dung")}}),
    (f"{_ROOT}/mau/process", {}),
    (f"{_ROOT}/mau/layers", {"files": {"file": ("ranh.geojson", b"noi dung")}}),
]
_READS = [f"{_ROOT}/mau/{name}" for name in ("model", "corridor.glb", "violations", "report.xlsx")]


@pytest.fixture
def drawing_client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "drawing-viewer", "viewer")
    make_user(db, "drawing-contributor", "contributor")
    with TestClient(create_app(settings)) as client:
        yield client


def test_drawing_endpoints_require_login_and_write_role(drawing_client: TestClient) -> None:
    client = drawing_client
    for path in _READS:
        assert client.get(path).status_code == 401
    viewer = login_headers(client, "drawing-viewer")
    for path, payload in _WRITES:
        assert client.post(path, **payload).status_code == 401
        assert client.post(path, headers=viewer, **payload).status_code == 403


def test_drawing_write_stubs(drawing_client: TestClient, settings: Settings) -> None:
    client = drawing_client
    headers = login_headers(client, "drawing-contributor")
    created = client.post(_ROOT, headers=headers, json=_PROJECT)
    assert created.status_code == 201
    assert created.json()["project"] == dict(_PROJECT, road_class="cao_toc", surface=None, street=None)

    project_url = f"{_ROOT}/{created.json()['id']}"
    for endpoint, filename, expected in [("files", "tuyen.XML", "landxml"), ("layers", "ranh.kml", "kml")]:
        uploaded = client.post(f"{project_url}/{endpoint}", headers=headers, files={"file": (filename, b"?")})
        assert uploaded.status_code == 200
        assert uploaded.json()["format"] == expected
        assert uploaded.json()["warnings"]
    assert not any(settings.upload_dir.glob("**/*"))

    result = client.post(f"{project_url}/process", headers=headers)
    assert result.status_code == 200
    assert result.json()["status"] == "completed"
    assert "minh họa" in result.json()["warning"]


@pytest.mark.parametrize("endpoint", ["files", "layers"])
@pytest.mark.parametrize("overhead", [1, 1024 * 1024])
def test_drawing_rejects_oversized_uploads(
    drawing_client: TestClient, settings: Settings, endpoint: str, overhead: int,
) -> None:
    headers = login_headers(drawing_client, "drawing-contributor")
    content = b"0" * (settings.max_upload_mb * 1024**2 + overhead)
    response = drawing_client.post(f"{_ROOT}/mau/{endpoint}", headers=headers, files={"file": ("mau.xml", content)})
    assert response.status_code == 413


def test_drawing_model_and_violations_are_valid(drawing_client: TestClient) -> None:
    client = drawing_client
    headers = login_headers(client, "drawing-viewer")
    model_response = client.get(f"{_ROOT}/mau/model", headers=headers)
    assert model_response.status_code == 200
    body = model_response.json()
    assert "minh họa" in RoadModel.model_validate(body["model"]).source.warnings[0]
    assert body["centerline"]["type"] == "LineString"
    assert body["km_posts"][0]["coordinates"] == body["centerline"]["coordinates"][0]

    violations_response = client.get(f"{_ROOT}/mau/violations", headers=headers)
    assert violations_response.status_code == 200
    violations = [Violation.model_validate(item) for item in violations_response.json()]
    assert violations and all(item.confidence == "needs_review" for item in violations)


def test_drawing_binary_stubs(drawing_client: TestClient) -> None:
    client = drawing_client
    headers = login_headers(client, "drawing-viewer")
    glb = client.get(f"{_ROOT}/mau/corridor.glb", headers=headers)
    assert glb.status_code == 200
    assert glb.headers["content-type"] == "model/gltf-binary"
    assert len(json.loads(glb.headers["X-Placement-Matrix"])) == 16
    assert struct.unpack_from("<4sII", glb.content) == (b"glTF", 2, len(glb.content))
    size, chunk_type = struct.unpack_from("<I4s", glb.content, 12)
    assert chunk_type == b"JSON"
    assert size % 4 == 0
    assert size == len(glb.content) - 20
    assert json.loads(glb.content[20:])["asset"]["version"] == "2.0"

    xlsx = client.get(f"{_ROOT}/mau/report.xlsx", headers=headers)
    assert xlsx.status_code == 200
    assert xlsx.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    with BytesIO(xlsx.content) as output:
        workbook = load_workbook(output, read_only=True)
        try:
            rows = list(workbook.active.values)
            assert len(rows) == 2
            assert rows[1][0] == "H-RMIN"
            assert "minh họa" in rows[1][-1]
        finally:
            workbook.close()


def test_sample_drawing_is_served_as_is(drawing_client: TestClient) -> None:
    path = "/drawing/samples/tuyen_mau.xml"
    assert drawing_client.get(path).status_code == 401
    response = drawing_client.get(path, headers=login_headers(drawing_client, "drawing-viewer"))
    assert response.status_code == 200
    assert response.content == (SAMPLE_DIR / "tuyen_mau.xml").read_bytes()


def test_drawing_openapi_describes_stub_endpoints() -> None:
    paths = create_app().openapi()["paths"]
    assert {path for path in paths if path.startswith("/drawing/")} == {
        _ROOT,
        "/drawing/references",
        "/drawing/samples/tuyen_mau.xml",
        "/drawing/placement",
        "/drawing/brief",
        "/drawing/brief/plan",
        "/drawing/clearance-presets",
        "/drawing/projects/{id}/clearance",
        "/drawing/projects/{id}/sight",
        f"{_ROOT}/{{id}}/sketch",
        f"{_ROOT}/{{id}}/violations/{{violation_id}}/explain",
        f"{_ROOT}/{{id}}/infra",
        f"{_ROOT}/{{id}}/infra/placement",
        f"{_ROOT}/{{id}}/infra/bridge",
        *(f"{_ROOT}/{{id}}/infra/bridge/{name}" for name in ("versions", "preview", "strength", "spans", "command", "export")),
        f"{_ROOT}/{{id}}/infra/road.glb",
        f"{_ROOT}/{{id}}/infra.ifc",
        f"{_ROOT}/{{id}}/bridge-section",
        f"{_ROOT}/{{id}}/bridge-section.dxf",
        f"{_ROOT}/{{id}}/cross-section",
        f"{_ROOT}/{{id}}/cross-section.dxf",
        f"{_ROOT}/{{id}}/structures/{{structure_id}}/bridge.glb",
        f"{_ROOT}/{{id}}/plan.dxf",
        f"{_ROOT}/{{id}}/pdf-profile",
        f"{_ROOT}/{{id}}/profile-stakes",
        f"{_ROOT}/{{id}}/pdf-section",
        f"{_ROOT}/{{id}}/pdf-plan",
        f"{_ROOT}/{{id}}/pdf-plan/page",
        f"{_ROOT}/{{id}}/dxf-plan",
        f"{_ROOT}/{{id}}/ifc-plan",
        f"{_ROOT}/{{id}}/landxml-plan",
        f"{_ROOT}/{{id}}/supplement",
        f"{_ROOT}/{{id}}/pdf-plan/confirm",
        *(f"{_ROOT}/{{id}}/{name}" for name in
          ("files", "process", "model", "corridor.glb", "violations", "report.xlsx", "report.html", "layers", "coverage",
           "revisions", "revisions/{revision}/restore", "runs", "variants", "variants/apply", "variants/buildings", "variants/area", "legal", "legal-dossier", "settings")),
    }
    binary = paths[f"{_ROOT}/{{id}}/corridor.glb"]["get"]["responses"]["200"]
    assert "X-Placement-Matrix" in binary["headers"]
    assert "model/gltf-binary" in binary["content"]
