"""Sửa khai báo của dự án đã tạo: kết quả cũ hết hiệu lực, bản vẽ và cầu giữ nguyên."""

from collections.abc import Iterator

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing import pipeline
from app.drawing.geo import SAMPLE_DIR
from app.infra import store
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

ROOT = "/drawing/projects"
URBAN = {"design_speed_kmh": 60, "road_class": "do_thi", "terrain": "dong_bang", "surface": "be_tong", "street": "lien_khu_vuc"}
HIGHWAY = {"design_speed_kmh": 100, "road_class": "cao_toc", "terrain": "dong_bang", "surface": None, "street": None}
SKETCH = {"source": "map", "points": [[105.82, 21.0], [105.83, 21.0]], "lanes": 2, "lane_width": 3.5, "shoulder_width": 0.5,
          "median_width": 2, "z_start": 12, "z_end": 12, "confirmed": True}
BRIDGE = {"id": "C1", "sta_from": 300, "ground_m": 5, "spans": [{"length": 30, "girder_type": "Hộp", "deck_depth": 1.6}] * 2,
          "pier": {"type": "Trụ đặc", "along": 2, "across": 6}, "abutment": {"type": "Mố chữ U", "length": 4}}


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "sua", "contributor")
    make_user(db, "xem", "viewer")
    with TestClient(create_app(settings)) as c:
        c.headers.update(login_headers(c, "sua"))
        yield c


def _project(client: TestClient, declared: dict = HIGHWAY) -> str:
    made = client.post(ROOT, json={"name": "Tuyến", "crs": "EPSG:5897", **declared})
    return f"{ROOT}/{made.json()['id']}"


def _checked(client: TestClient, url: str) -> dict:
    assert client.post(url + "/process").status_code == 200
    model = client.get(url + "/model")
    assert model.status_code == 200, model.text
    return model.json()["model"]


def _rules(client: TestClient, url: str) -> dict[str, str]:
    return {o["rule_id"]: o["status"] for o in client.get(url + "/coverage").json()["outcomes"]}


def test_old_result_is_not_served_and_the_new_check_uses_the_new_declaration(client: TestClient) -> None:
    url = _project(client)
    assert client.post(url + "/files", files={"file": ("a.xml", (SAMPLE_DIR / "tuyen_mau.xml").read_bytes())}).status_code == 200
    before = _checked(client, url)
    assert "X-LANE" in _rules(client, url)

    changed = client.put(url + "/settings", json=URBAN)
    assert changed.status_code == 200, changed.text
    assert changed.json() == {"name": "Tuyến", "crs": "EPSG:5897", **URBAN}
    for name in ("model", "violations", "coverage", "report.xlsx", "report.html"):
        assert client.get(f"{url}/{name}").status_code == 409, name

    after = _checked(client, url)
    assert after["project"] == changed.json()
    assert after["alignment"] == before["alignment"]
    rules = _rules(client, url)
    assert "X-LANE" not in rules
    assert rules["X-COUNT-DT"] != "insufficient_data"
    assert client.get(ROOT).json()["items"][0]["road_class"] == "do_thi"
    assert len(client.get(url + "/revisions").json()) == 1

    # Đổi về như cũ thì kết quả đang lưu (đô thị) cũng không còn đúng.
    client.put(url + "/settings", json=HIGHWAY)
    assert client.get(url + "/model").status_code == 409
    assert _checked(client, url)["project"]["design_speed_kmh"] == 100


@pytest.mark.parametrize("changed", [{"surface": "da_dam"}, {"street": None}, {"terrain": "nui"}, {"design_speed_kmh": 80}])
def test_each_field_alone_makes_the_result_outdated(client: TestClient, changed: dict) -> None:
    url = _project(client, URBAN)
    assert client.post(url + "/sketch", json=SKETCH).status_code == 200
    _checked(client, url)
    client.put(url + "/settings", json=URBAN)
    assert client.get(url + "/model").status_code == 200  # lưu lại y như cũ thì kết quả còn dùng được
    client.put(url + "/settings", json=URBAN | changed)
    assert client.get(url + "/model").status_code == 409


def test_stored_road_model_follows_the_new_declaration(client: TestClient, settings: Settings) -> None:
    """Phương án đã áp dụng và bình đồ PDF lưu cả khai báo lúc đó trong tệp."""
    url = _project(client, URBAN)
    client.post(url + "/sketch", json=SKETCH)
    _checked(client, url)
    local, key = pipeline.LocalStorage(settings.data_dir / "drawing"), url.rsplit("/", 1)[1]
    model = pipeline.result_for(local, key).model
    pipeline.upload(local, key, "phuong-an-1.json", model.model_dump_json().encode(), road_model=True)
    client.put(url + "/settings", json=URBAN | {"design_speed_kmh": 80})
    assert _checked(client, url)["project"]["design_speed_kmh"] == 80


def test_saved_bridge_stays_and_sight_uses_the_new_speed(client: TestClient, settings: Settings) -> None:
    url = _project(client, URBAN)
    client.post(url + "/sketch", json=SKETCH)
    _checked(client, url)
    made = client.post(url + "/infra/bridge", json=BRIDGE)
    assert made.status_code == 200, made.text
    slow = client.post(url + "/sight", json={}).json()
    client.put(url + "/settings", json=URBAN | {"design_speed_kmh": 80})
    _checked(client, url)
    state = client.get(url + "/infra/bridge").json()
    assert state["placed"] and not state["road_changed"]
    fast = client.post(url + "/sight", json={}).json()
    assert (slow["speed_kmh"], fast["speed_kmh"]) == (60, 80)
    assert fast["required_m"] > slow["required_m"]
    # Mô hình cầu tải lên bằng tệp giữ khai báo của chính nó.
    local, key = pipeline.LocalStorage(settings.data_dir / "drawing"), url.rsplit("/", 1)[1]
    infra = store.load(local, key)
    assert infra.project.design_speed_kmh == 80
    store.save_design(local, key, infra)
    client.put(url + "/settings", json=URBAN)
    assert store.load(local, key).project.design_speed_kmh == 80


@pytest.mark.parametrize("wrong", [
    {"design_speed_kmh": 0}, {"design_speed_kmh": 500}, {"road_class": "khac"}, {"street": "khac"}, {"crs": "EPSG:3405"},
])
def test_bad_values_are_refused_and_nothing_changes(client: TestClient, wrong: dict) -> None:
    url = _project(client)
    assert client.put(url + "/settings", json=HIGHWAY | wrong).status_code == 422
    assert client.put(url + "/settings", json={"design_speed_kmh": 80}).status_code == 422  # thiếu trường thì không đoán
    client.post(url + "/sketch", json=SKETCH)
    assert _checked(client, url)["project"]["design_speed_kmh"] == 100


def test_only_writers_can_change_and_unknown_project_is_404(client: TestClient) -> None:
    url = _project(client)
    assert client.put(f"{ROOT}/{'0' * 32}/settings", json=URBAN).status_code == 404
    assert client.put(url + "/settings", json=URBAN, headers=login_headers(client, "xem")).status_code == 403
