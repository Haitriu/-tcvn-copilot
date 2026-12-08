import json
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path

import docx
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.documents.models import AuditLog, DatasetFile
from app.eval.models import EvalRun
from app.eval.runner import challenge
from app.ingest.models import Chunk, SourceDocument
from app.jobs.models import Job
from app.jobs.worker import run_once
from app.retrieval.embed import FakeEmbedder
from app.retrieval.index import active_index, build_index
from app.retrieval.models import IndexVersion
from app.review.export import to_xlsx
from app.review.models import Finding, ReviewRun
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from .conftest import login_headers, make_user


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as app_client:
        yield app_client


def _headers(client: TestClient, db: Session, role: str) -> dict[str, str]:
    make_user(db, role, role)
    return login_headers(client, role)


def _finish_job(db: Session, job_id: int) -> dict:
    assert run_once(db, "security-test")
    job = db.get(Job, job_id, populate_existing=True)
    assert job.status == "succeeded", job.error
    return job.result


def test_evaluation_requires_explicit_admin_promotion(client: TestClient, db: Session) -> None:
    contributor = _headers(client, db, "contributor")
    admin = _headers(client, db, "admin")
    build = client.post("/index/reindex", headers=contributor)
    assert build.status_code == 202
    version_id = _finish_job(db, build.json()["job_id"])["index_version_id"]
    golden = json.dumps({"question": "Bề rộng làn xe?", "expected": [{"doc_number": "TCVN", "label": "Mục 1"}]})
    evaluation = client.post(f"/index/{version_id}/evaluate", headers=contributor, files={"golden": ("g.jsonl", golden)})
    assert evaluation.status_code == 202
    result = _finish_job(db, evaluation.json()["job_id"])

    assert db.get(IndexVersion, version_id).status == "ready"
    assert result["would_promote"] is True and result["champion_metrics"] is None
    assert db.scalars(select(EvalRun).where(EvalRun.index_version_id == version_id)).one().metrics == result["metrics"]
    promote = f"/index/{version_id}/promote"
    log = select(AuditLog).where(AuditLog.action == "index.promote", AuditLog.entity_id == version_id)
    assert client.post(promote, headers=contributor).status_code == 403
    assert db.scalar(log) is None
    assert client.post(promote, headers=admin).status_code == 200
    assert db.get(IndexVersion, version_id, populate_existing=True).status == "active"
    assert db.scalars(log).one().user_id == client.get("/auth/me", headers=admin).json()["id"]


def test_explicit_apply_promotes(db: Session, tmp_path: Path) -> None:
    embedder = FakeEmbedder()
    version = build_index(db, embedder, root=tmp_path)
    would_promote, _, _ = challenge(db, version, embedder, [], apply=True)
    assert would_promote and active_index(db).id == version.id


def _upload(client: TestClient, db: Session, headers: dict[str, str], name: str, *, project: bool = False,
            confidential: bool = False) -> int:
    document = docx.Document()
    document.add_paragraph(f"Điều 1. Quy định về {name}")
    document.add_paragraph(f"Bề rộng làn xe trong {name} áp dụng cho các dự án xây dựng đường giao thông.")
    buf = BytesIO()
    document.save(buf)
    response = client.post("/reviews" if project else "/corpus/upload", headers=headers,
                           files={"file": (f"{name}.docx", buf.getvalue())},
                           data={"source": "Dữ liệu mẫu", "confidential": str(confidential).lower()})
    assert response.status_code == 202, response.text
    doc_id = _finish_job(db, response.json()["job_id"])["source_document_id"]
    assert db.scalar(select(Chunk.id).where(Chunk.source_document_id == doc_id)) is not None
    return doc_id


@pytest.mark.parametrize("previously_public", [False, True], ids=["new-index", "existing-index"])
def test_only_public_corpus_reaches_qa(client: TestClient, db: Session, previously_public: bool) -> None:
    contributor = _headers(client, db, "contributor")
    admin = _headers(client, db, "admin")
    viewer = _headers(client, db, "viewer")
    _upload(client, db, contributor, "hồ sơ", project=True)
    private = _upload(client, db, contributor, "văn bản mật", confidential=not previously_public)
    public = _upload(client, db, contributor, "văn bản thường")
    built = client.post("/index/reindex", headers=contributor)
    assert built.status_code == 202
    version_id = _finish_job(db, built.json()["job_id"])["index_version_id"]
    public_chunks = set(db.scalars(select(Chunk.id).where(Chunk.source_document_id == public)))
    if previously_public:
        # Chỉ mục trên đĩa còn chứa đoạn từng được phép đọc.
        document = db.get(SourceDocument, private)
        file = db.get(DatasetFile, (document.dataset_version_id, document.stored_file_id))
        file.confidential = True
        db.commit()
    else:
        ids_file = Path(db.get(IndexVersion, version_id).path) / "ids.json"
        assert json.loads(ids_file.read_text()) == sorted(public_chunks)
    assert client.post(f"/index/{version_id}/promote", headers=admin).status_code == 200
    answer = client.post("/qa/ask", headers=viewer, json={"question": "Bề rộng làn xe?", "k": 10})
    assert answer.status_code == 200
    assert {source["chunk_id"] for source in answer.json()["sources"]} == public_chunks


def test_viewer_can_read_only_corpus_chunks(client: TestClient, db: Session) -> None:
    contributor = _headers(client, db, "contributor")
    viewer = _headers(client, db, "viewer")
    project = _upload(client, db, contributor, "hồ sơ", project=True)
    public = _upload(client, db, contributor, "văn bản thường")
    chunks = client.get(f"/documents/{public}/chunks", headers=viewer)
    assert chunks.status_code == 200 and chunks.json()[0]["text"]
    assert client.get(f"/documents/{project}/chunks", headers=viewer).status_code == 404


@pytest.mark.parametrize("patches", [
    [{"is_active": False}, {"is_active": True}], [{"role": "contributor"}],
], ids=["reactivated", "role-changed"])
def test_admin_changes_revoke_refresh_tokens(client: TestClient, db: Session, patches: list[dict]) -> None:
    admin = _headers(client, db, "admin")
    user_id = make_user(db, "alice", "viewer")
    login = client.post("/auth/login", json={"username": "alice", "password": "mat-khau-an-toan-123"})
    assert login.status_code == 200
    refresh = login.json()["refresh_token"]
    for patch in patches:
        assert client.patch(f"/admin/users/{user_id}", headers=admin, json=patch).status_code == 200
    assert client.post("/auth/refresh", json={"refresh_token": refresh}).status_code == 401


def test_job_errors_scoped_by_role(client: TestClient, db: Session) -> None:
    error = 'Traceback (most recent call last):\n  File "worker.py", line 12\nValueError: ' + "x" * 320 + "\n"
    legacy = Job(kind="review_upload", status="failed", max_attempts=1, payload={}, error=error)
    failed = Job(kind="unregistered", max_attempts=1, payload={})
    db.add_all([legacy, failed])
    db.commit()
    assert run_once(db, "security-test")
    db.refresh(failed)
    assert failed.status == "failed"
    for role, expected in (("admin", error[-300:]), ("viewer", "ValueError"), ("contributor", "ValueError")):
        jobs = client.get("/jobs", headers=_headers(client, db, role))
        assert jobs.status_code == 200
        errors = {j["id"]: j["error"] for j in jobs.json()}
        assert errors[legacy.id] == expected
        if role == "admin":
            assert errors[failed.id].endswith("LookupError: Chưa đăng ký hàm xử lý cho job unregistered\n")
        else:
            assert errors[failed.id] == "LookupError"


def test_job_limit_bounds(client: TestClient, db: Session) -> None:
    headers = _headers(client, db, "viewer")
    for limit in (1, 200):
        assert client.get("/jobs", params={"limit": limit}, headers=headers).status_code == 200
    for limit in (0, -1, 201):
        assert client.get("/jobs", params={"limit": limit}, headers=headers).status_code == 422


def test_xlsx_keeps_finding_text_literal() -> None:
    values = ['=HYPERLINK("http://x","a")', "+1", "-2", "@name", "\ttext", "\rtext"]
    findings = [Finding(category=value, severity="error", message=value, evidence=value, clause=value, location=value)
                for value in values]
    sheet = load_workbook(BytesIO(to_xlsx(ReviewRun(), findings))).active
    for row, value in zip(sheet.iter_rows(min_row=2, min_col=3, max_col=7), values, strict=True):
        for cell in row:
            assert cell.data_type == "s" and cell.value == value


def test_validation_errors_omit_request_input(client: TestClient, db: Session) -> None:
    password = "mat-khau-gia-12345"
    response = client.post("/admin/users", headers=_headers(client, db, "admin"),
                           json={"username": "alice", "password": password})
    assert response.status_code == 422
    assert password not in response.text
    error, = response.json()["detail"]
    assert set(error) == {"loc", "msg", "type"} and error["loc"] == ["body", "role"]


def test_apps_with_shared_db_use_separate_jwt_keys(settings: Settings, db: Session) -> None:
    make_user(db, "alice", "viewer")
    app_a = create_app(settings.model_copy(update={"jwt_secret": "a" * 32}))
    app_b = create_app(settings.model_copy(update={"jwt_secret": "b" * 32}))
    with TestClient(app_a) as a, TestClient(app_b) as b:
        headers = login_headers(a, "alice")
        assert a.get("/auth/me", headers=headers).status_code == 200
        assert b.get("/auth/me", headers=headers).status_code == 401
        assert b.get("/auth/me", headers=login_headers(b, "alice")).status_code == 200
