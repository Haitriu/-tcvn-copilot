"""Chỉ mục DB: liệt kê dự án, phiên bản, lần chạy, nhập dự án cũ."""

from collections.abc import Iterator

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing import index, pipeline
from app.drawing.models import Project
from app.drawing.samples import DEFAULT_DIR
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

_ROOT = "/drawing/projects"
_PROJECT = {"name": "Dự án A", "crs": "EPSG:9207", "design_speed_kmh": 100, "terrain": "dong_bang"}


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "idx-viewer", "viewer")
    make_user(db, "idx-contributor", "contributor")
    with TestClient(create_app(settings)) as c:
        yield c


def _xml(name: str = "tuyen_sach.xml") -> bytes:
    return (DEFAULT_DIR / name).read_bytes()


def _make(client: TestClient, headers: dict[str, str], name: str = "Dự án A") -> str:
    created = client.post(_ROOT, headers=headers, json=dict(_PROJECT, name=name))
    assert created.status_code == 201
    return created.json()["id"]


def test_index_endpoints_require_login(client: TestClient) -> None:
    for path in (_ROOT, f"{_ROOT}/x/revisions", f"{_ROOT}/x/runs"):
        assert client.get(path).status_code == 401


def test_new_project_is_listed_with_owner_and_paginated(client: TestClient, db: Session) -> None:
    headers = login_headers(client, "idx-contributor")
    first = _make(client, headers, "Một")
    second = _make(client, headers, "Hai")
    page = client.get(_ROOT, headers=login_headers(client, "idx-viewer")).json()
    assert page["total"] == 2
    assert {item["id"] for item in page["items"]} == {first, second}
    assert all(item["owner_id"] is not None and not item["imported"] for item in page["items"])
    assert all(item["current_revision_id"] is None and item["last_run_status"] is None for item in page["items"])

    one = client.get(_ROOT, params={"limit": 1, "offset": 1}, headers=headers).json()
    assert one["total"] == 2 and len(one["items"]) == 1
    assert client.get(_ROOT, params={"limit": 0}, headers=headers).status_code == 422
    assert client.get(_ROOT, params={"limit": 101}, headers=headers).status_code == 422


def test_unknown_project_has_no_revisions_or_runs(client: TestClient) -> None:
    headers = login_headers(client, "idx-viewer")
    assert client.get(f"{_ROOT}/{'0' * 32}/revisions", headers=headers).status_code == 404
    assert client.get(f"{_ROOT}/{'0' * 32}/runs", headers=headers).status_code == 404


def test_upload_a_then_b_keeps_b_current_even_if_a_finishes_last(client: TestClient, settings: Settings) -> None:
    headers = login_headers(client, "idx-contributor")
    key = _make(client, headers)
    for name in ("a.xml", "b.xml"):
        response = client.post(f"{_ROOT}/{key}/files", headers=headers, files={"file": (name, _xml())})
        assert response.status_code == 200
    revisions = client.get(f"{_ROOT}/{key}/revisions", headers=headers).json()
    assert {r["filename"]: r["current"] for r in revisions} == {"a.xml": False, "b.xml": True}
    assert all(len(r["sha256"]) == 64 and r["size_bytes"] == len(_xml()) for r in revisions)
    old = next(r["id"] for r in revisions if r["filename"] == "a.xml")

    # A xử lý xong sau khi B đã được tải lên: không được thay phiên bản đang xem.
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    pipeline.process_project(store, key, old)
    assert client.get(f"{_ROOT}/{key}/model", headers=headers).status_code == 409

    assert client.post(f"{_ROOT}/{key}/process", headers=headers).json()["status"] == "queued"
    assert client.get(f"{_ROOT}/{key}/model", headers=headers).json()["model"]["source"]["file"] == "b.xml"
    listed = client.get(_ROOT, headers=headers).json()["items"][0]
    assert listed["current_revision_id"] == next(r["id"] for r in revisions if r["current"])


def test_run_records_snapshot_status_and_conclusion(client: TestClient) -> None:
    headers = login_headers(client, "idx-contributor")
    key = _make(client, headers)
    client.post(f"{_ROOT}/{key}/files", headers=headers, files={"file": ("a.xml", _xml())})
    for mode in ("demo", "verified"):
        assert client.post(f"{_ROOT}/{key}/process", params={"mode": mode}, headers=headers).status_code == 200
    runs = client.get(f"{_ROOT}/{key}/runs", headers=headers).json()
    assert [r["mode"] for r in runs] == ["verified", "demo"]
    assert all(r["status"] == "succeeded" and r["job_id"] for r in runs)
    assert runs[0]["conclusion"] == "no_basis"
    assert runs[0]["params"]["mode"] == "verified"
    assert len(runs[0]["params"]["rules_sha256"]) == 64
    listed = client.get(_ROOT, headers=headers).json()["items"][0]
    assert listed["last_run_status"] == "succeeded" and listed["last_run_conclusion"] == "no_basis"


def _legacy(settings: Settings) -> tuple[pipeline.LocalStorage, str]:
    """Dự án tạo bằng bản cũ: có tệp trên đĩa nhưng chưa có dòng nào trong DB."""
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    project = Project(**_PROJECT, road_class="cao_toc")
    key = pipeline.create(store, project)
    pipeline.upload(store, key, "cu.xml", _xml())
    return store, key


def test_legacy_import_previews_then_applies_without_duplicates(settings: Settings, db: Session) -> None:
    store, key = _legacy(settings)
    broken = store.root / ("f" * 32)
    broken.mkdir()
    (broken / "project.json").write_text("{hỏng", encoding="utf-8")
    before = sorted(p.relative_to(store.root).as_posix() for p in store.root.rglob("*"))

    preview = index.import_legacy(db, store.root)
    assert (preview.applied, preview.projects_new, preview.revisions_new) == (False, 1, 1)
    assert len(preview.skipped) == 1 and "f" * 32 in preview.skipped[0]
    assert db.get(index.DrawingProject, key) is None

    done = index.import_legacy(db, store.root, apply=True)
    assert (done.projects_new, done.revisions_new, done.already_indexed) == (1, 1, 0)
    project = db.get(index.DrawingProject, key)
    assert project is not None and project.imported and project.owner_id is None
    assert project.current_revision_id == pipeline.current(store, key)

    again = index.import_legacy(db, store.root, apply=True)
    assert (again.projects_new, again.revisions_new, again.already_indexed) == (0, 0, 1)
    assert db.query(index.DrawingProject).count() == 1 and db.query(index.DrawingRevision).count() == 1
    assert before == sorted(p.relative_to(store.root).as_posix() for p in store.root.rglob("*"))


def test_upload_to_unindexed_legacy_project_indexes_it_lazily(
    client: TestClient, settings: Settings, db: Session
) -> None:
    _, key = _legacy(settings)
    headers = login_headers(client, "idx-contributor")
    response = client.post(f"{_ROOT}/{key}/files", headers=headers, files={"file": ("moi.xml", _xml())})
    assert response.status_code == 200
    revisions = client.get(f"{_ROOT}/{key}/revisions", headers=headers).json()
    assert [r["filename"] for r in revisions] == ["moi.xml"] and revisions[0]["current"]
    assert db.get(index.DrawingProject, key).imported is True
