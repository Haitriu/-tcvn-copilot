"""API hạ tầng theo dự án: tải mô hình, đặt lên bản đồ, lấy GLB cầu."""

from collections.abc import Iterator
from urllib.parse import unquote

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.corridor import corridor_origin
from app.drawing.geo import to_wgs84
from app.drawing.geometry import point_at
from app.drawing.samples import build_model
from app.infra import infra_from_road
from app.infra.models import Bridge, InfraModel
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

_ROOT = "/drawing/projects"
_PROJECT = {"name": "Cầu thử", "crs": "EPSG:5897", "design_speed_kmh": 100, "terrain": "dong_bang"}


def _bridge(**changes: object) -> dict:
    base = {
        "id": "C1",
        "alignment_id": "A1",
        "sta_from": 100.0,
        "sta_to": 160.0,
        "spans": [{"length": 30.0, "girder_type": "dam", "deck_depth": 1.8}] * 2,
        "piers": [{"sta": 130.0, "type": "tru", "footprint": [2.0, 6.0]}],
        "abutments": [{"sta": 100.0, "type": "mo", "length": 4.0}, {"sta": 160.0, "type": "mo", "length": 4.0}],
        "approaches": [],
    }
    return base | changes


def _infra(**bridge: object) -> dict:
    model = infra_from_road(build_model(clean=True))
    model = model.model_copy(update={"structures": [Bridge.model_validate(_bridge(**bridge))]})
    return model.model_dump(mode="json")


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "inf-viewer", "viewer")
    make_user(db, "inf-contributor", "contributor")
    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture
def project(client: TestClient) -> tuple[str, dict[str, str]]:
    headers = login_headers(client, "inf-contributor")
    return client.post(_ROOT, headers=headers, json=_PROJECT).json()["id"], headers


def test_endpoints_need_the_right_role(client: TestClient, project: tuple[str, dict[str, str]]) -> None:
    key, _ = project
    viewer = login_headers(client, "inf-viewer")
    for method, path in (
        ("put", f"{_ROOT}/{key}/infra"),
        ("post", f"{_ROOT}/{key}/infra/placement"),
        ("get", f"{_ROOT}/{key}/infra"),
        ("get", f"{_ROOT}/{key}/structures/C1/bridge.glb"),
    ):
        assert getattr(client, method)(path).status_code == 401
    assert client.put(f"{_ROOT}/{key}/infra", headers=viewer, json=_infra()).status_code == 403
    assert client.post(f"{_ROOT}/{key}/infra/placement", headers=viewer, json={}).status_code == 403


def test_upload_and_read_back_the_infra_model(client: TestClient, project: tuple[str, dict[str, str]]) -> None:
    key, headers = project
    assert client.get(f"{_ROOT}/{key}/infra", headers=headers).status_code == 409
    saved = client.put(f"{_ROOT}/{key}/infra", headers=headers, json=_infra())
    assert saved.status_code == 200
    assert (saved.json()["alignments"], saved.json()["structures"]) == (1, 1)
    got = client.get(f"{_ROOT}/{key}/infra", headers=headers).json()
    assert InfraModel.model_validate(got) == InfraModel.model_validate(_infra())
    assert client.get(f"{_ROOT}/{key}/infra", params={"placed": True}, headers=headers).status_code == 409


@pytest.mark.parametrize(
    "bad",
    [
        {"schema_version": "1.0"},
        {"alignments": []} | {"structures": [_bridge(alignment_id="A9")]},
        {"project": {"name": "x"}},
    ],
)
def test_invalid_infra_is_rejected_with_422(client: TestClient, project: tuple[str, dict[str, str]], bad: dict) -> None:
    key, headers = project
    assert client.put(f"{_ROOT}/{key}/infra", headers=headers, json=_infra() | bad).status_code == 422
    assert client.get(f"{_ROOT}/{key}/infra", headers=headers).status_code == 409  # không lưu gì


def test_unknown_project_is_404(client: TestClient) -> None:
    headers = login_headers(client, "inf-contributor")
    missing = "0" * 32
    assert client.put(f"{_ROOT}/{missing}/infra", headers=headers, json=_infra()).status_code == 404
    assert client.get(f"{_ROOT}/{missing}/structures/C1/bridge.glb", headers=headers).status_code == 404


def test_bridge_glb_and_its_origin_headers(client: TestClient, project: tuple[str, dict[str, str]]) -> None:
    key, headers = project
    assert client.get(f"{_ROOT}/{key}/structures/C1/bridge.glb", headers=headers).status_code == 409
    client.put(f"{_ROOT}/{key}/infra", headers=headers, json=_infra())
    response = client.get(f"{_ROOT}/{key}/structures/C1/bridge.glb", params={"ground_m": 8}, headers=headers)
    assert response.status_code == 200 and response.content.startswith(b"glTF")
    origin = corridor_origin(build_model(clean=True))
    got = (float(response.headers["X-Origin-Lon"]), float(response.headers["X-Origin-Lat"]))
    assert got == pytest.approx(origin[:2], abs=1e-9)
    assert unquote(response.headers["X-Build-Warnings"]) == ""

    bare = client.get(f"{_ROOT}/{key}/structures/C1/bridge.glb", headers=headers)
    assert bare.status_code == 200 and "đất nền" in unquote(bare.headers["X-Build-Warnings"])
    assert client.get(f"{_ROOT}/{key}/structures/khong-co/bridge.glb", headers=headers).status_code == 404


def test_bridge_that_cannot_be_built_says_why(client: TestClient, project: tuple[str, dict[str, str]]) -> None:
    key, headers = project
    spans = [{"length": 30.0, "girder_type": "dam"}] * 2
    client.put(f"{_ROOT}/{key}/infra", headers=headers, json=_infra(spans=spans))
    response = client.get(f"{_ROOT}/{key}/structures/C1/bridge.glb", headers=headers)
    assert response.status_code == 422 and "deck_depth" in response.json()["detail"]


def _snap_body(local: list[float]) -> dict:
    road = [[105.8200, 21.0040], [105.8200, 21.0060]]
    return {
        "kind": "snap", "crs": "EPSG:5897", "local_point": local, "local_bearing_deg": 90,
        "road": road, "point": [105.8201, 21.0050], "orientation": "perpendicular", "lift_m": 1.5,
    }


def test_placing_moves_the_bridge_to_the_map_and_replacing_does_not_compound(
    client: TestClient, project: tuple[str, dict[str, str]]
) -> None:
    key, headers = project
    client.put(f"{_ROOT}/{key}/infra", headers=headers, json=_infra())
    start = list(point_at(build_model(clean=True), 0))
    first = client.post(f"{_ROOT}/{key}/infra/placement", headers=headers, json=_snap_body(start))
    assert first.status_code == 200
    again = client.post(f"{_ROOT}/{key}/infra/placement", headers=headers, json=_snap_body(start))
    assert again.json() == first.json()  # tính lại từ bản thiết kế, không cộng dồn

    placed = InfraModel.model_validate(client.get(f"{_ROOT}/{key}/infra", params={"placed": True}, headers=headers).json())
    design = InfraModel.model_validate(client.get(f"{_ROOT}/{key}/infra", headers=headers).json())
    assert placed != design and design == InfraModel.model_validate(_infra())  # bản thiết kế không bị sửa
    assert placed.alignments[0].alignment.vertical[0].elev == pytest.approx(
        design.alignments[0].alignment.vertical[0].elev + 1.5
    )

    glb = client.get(f"{_ROOT}/{key}/structures/C1/bridge.glb", params={"ground_m": 9.5}, headers=headers)
    assert glb.status_code == 200
    # Gốc GLB là ảnh của đầu tuyến, chính là điểm khớp trên tim đường.
    lonlat = (float(glb.headers["X-Origin-Lon"]), float(glb.headers["X-Origin-Lat"]))
    assert lonlat == pytest.approx(first.json()["anchor_lonlat"], abs=1e-9)
    assert to_wgs84("EPSG:5897", point_at(placed.road_view("A1"), 0)) == pytest.approx(lonlat, abs=1e-9)


def test_uploading_a_new_design_drops_the_old_placement(client: TestClient, project: tuple[str, dict[str, str]]) -> None:
    key, headers = project
    client.put(f"{_ROOT}/{key}/infra", headers=headers, json=_infra())
    client.post(f"{_ROOT}/{key}/infra/placement", headers=headers, json=_snap_body(list(point_at(build_model(clean=True), 0))))
    client.put(f"{_ROOT}/{key}/infra", headers=headers, json=_infra())
    assert client.get(f"{_ROOT}/{key}/infra", params={"placed": True}, headers=headers).status_code == 409


def test_bad_placement_is_rejected_and_stores_nothing(client: TestClient, project: tuple[str, dict[str, str]]) -> None:
    key, headers = project
    client.put(f"{_ROOT}/{key}/infra", headers=headers, json=_infra())
    bad = _snap_body([0, 0]) | {"road": [[105.82, 21.004], [105.82, 21.004]]}
    assert client.post(f"{_ROOT}/{key}/infra/placement", headers=headers, json=bad).status_code == 422
    assert client.get(f"{_ROOT}/{key}/infra", params={"placed": True}, headers=headers).status_code == 409
