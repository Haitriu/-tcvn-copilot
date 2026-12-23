"""Áp dụng phương án thành phiên bản mới, chạy lại kiểm tra và quay lại phiên bản cũ."""

from collections.abc import Iterator

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing import index, pipeline
from app.drawing.models import RoadModel
from app.drawing.samples import DEFAULT_DIR
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

ROOT = "/drawing/projects"
PROJECT = {
    "name": "Tuyến mẫu", "crs": "EPSG:5897", "design_speed_kmh": 100, "road_class": "cao_toc", "terrain": "dong_bang",
}


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "ky-su", "contributor")
    make_user(db, "nguoi-xem", "viewer")
    with TestClient(create_app(settings)) as client:
        yield client


def _uploaded(client: TestClient, headers: dict) -> str:
    key = client.post(ROOT, headers=headers, json=PROJECT).json()["id"]
    data = (DEFAULT_DIR / "tuyen_mau.xml").read_bytes()
    assert client.post(f"{ROOT}/{key}/files", headers=headers, files={"file": ("tuyen_mau.xml", data)}).is_success
    return key


def _violations(client: TestClient, headers: dict, key: str) -> list[str]:
    assert client.post(f"{ROOT}/{key}/process", headers=headers).json()["status"] == "queued"
    return sorted(v["rule_id"] for v in client.get(f"{ROOT}/{key}/violations", headers=headers).json())


def test_apply_variant_creates_a_revision_that_reprocesses_with_fewer_violations(
    client: TestClient, settings: Settings
) -> None:
    headers = login_headers(client, "ky-su")
    key = _uploaded(client, headers)
    original = _violations(client, headers, key)
    request = {"budget": 200}
    found = client.post(f"{ROOT}/{key}/variants", headers=headers, json=request).json()
    best = found["variants"][0]
    assert len(found["centerlines"]) == len(found["variants"])
    assert found["centerlines"][0]["coordinates"][0][0] == pytest.approx(105.9, abs=0.2)

    body = {"revision": found["revision"], "rank": 1, "request": request}
    reader = login_headers(client, "nguoi-xem")
    url = f"{ROOT}/{key}/variants/apply"
    assert client.post(url, headers=reader, json=body).status_code == 403
    assert client.post(url, headers=headers, json=body | {"rank": 9}).status_code == 404
    applied = client.post(url, headers=headers, json=body)
    assert applied.status_code == 201
    new = applied.json()
    assert new["previous_revision"] == found["revision"] != new["revision"]

    # Mô hình lưu lại đúng phương án đã xem, chỉ thêm ghi chú nguồn.
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    stored = pipeline.read_model(store, key, new["revision"])
    proposed = RoadModel.model_validate(best["model"])
    assert stored.alignment == proposed.alignment and stored.typical_sections == proposed.typical_sections
    assert any("ky-su chọn áp dụng" in w for w in stored.source.warnings)

    after = _violations(client, headers, key)
    gone = {v["rule_id"] for v in best["resolved"]}
    assert gone and not gone & set(after)
    assert len(after) < len(original)
    assert client.get(f"{ROOT}/{key}/plan.dxf", headers=headers).is_success
    assert client.get(f"{ROOT}/{key}/corridor.glb", headers=headers).is_success

    # Áp dụng lại từ kết quả tìm kiếm cũ bị từ chối vì bản hiện hành đã đổi.
    assert client.post(url, headers=headers, json=body).status_code == 409

    restore = f"{ROOT}/{key}/revisions/{found['revision']}/restore"
    assert client.post(restore, headers=reader).status_code == 403
    assert client.post(restore, headers=headers).status_code == 204
    # Kết quả cũ dùng lại ngay, không cần chạy lại.
    assert sorted(v["rule_id"] for v in client.get(f"{ROOT}/{key}/violations", headers=headers).json()) == original
    revisions = client.get(f"{ROOT}/{key}/revisions", headers=headers).json()
    assert {r["id"]: r["current"] for r in revisions} == {found["revision"]: True, new["revision"]: False}
    assert {r["format"] for r in revisions} == {"landxml", "road_model"}


@pytest.mark.parametrize("revision", ["0" * 32, "current", "..", "project.json"])
def test_restore_rejects_unknown_revisions(client: TestClient, settings: Settings, revision: str) -> None:
    headers = login_headers(client, "ky-su")
    key = _uploaded(client, headers)
    current = (settings.data_dir / "drawing" / key / "current").read_text()
    assert client.post(f"{ROOT}/{key}/revisions/{revision}/restore", headers=headers).status_code in (404, 405)
    assert (settings.data_dir / "drawing" / key / "current").read_text() == current


def test_legacy_import_reads_road_model_revisions(settings: Settings, db: Session, tmp_path) -> None:
    store = pipeline.LocalStorage(tmp_path)
    key = "a" * 32
    store.write(f"{key}/project.json", b'{"name":"cu","road_class":"cao_toc"}')
    pipeline.upload(store, key, "phuong-an-1.json", b"{}", road_model=True)
    report = index.import_legacy(db, tmp_path, apply=True)
    assert report.revisions_new == 1 and not report.skipped


def test_road_class_without_rules_has_no_rule_basis(client: TestClient) -> None:
    """Loại đường chưa có bộ luật không được kiểm bằng luật cao tốc, và không được kết luận gì."""
    headers = login_headers(client, "ky-su")
    key = client.post(ROOT, headers=headers, json=PROJECT | {"road_class": "duong_o_to", "design_speed_kmh": 60}).json()["id"]
    data = (DEFAULT_DIR / "tuyen_mau.xml").read_bytes()
    client.post(f"{ROOT}/{key}/files", headers=headers, files={"file": ("tuyen_mau.xml", data)})
    assert _violations(client, headers, key) == []
    coverage = client.get(f"{ROOT}/{key}/coverage", headers=headers).json()
    assert coverage["conclusion"] == "no_basis"
    assert {o["status"] for o in coverage["outcomes"]} == {"not_applicable"}
    found = client.post(f"{ROOT}/{key}/variants", headers=headers, json={"budget": 50}).json()
    assert found["variants"] == []
