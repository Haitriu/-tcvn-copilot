import asyncio
from collections.abc import AsyncIterator, Iterator
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Barrier
from zipfile import ZIP_DEFLATED, ZipFile

import docx
import httpx
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.documents.models import AuditLog
from app.ingest import extract as document_parser
from app.jobs import queue
from app.jobs.models import Job
from app.validity import importer
from app.validity.models import LegalDoc
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from sqlalchemy import select
from sqlalchemy.orm import Session

from .conftest import login_headers, make_user


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as app_client:
        yield app_client


@pytest.fixture
def contributor(client: TestClient, db: Session) -> dict[str, str]:
    make_user(db, "contributor", "contributor")
    return login_headers(client, "contributor")


@pytest.mark.parametrize(
    ("content_length", "content_type"),
    [(None, None), ("12", "application/json"), (str(200 * 1024), "application/json")],
)
def test_login_rejects_large_body(settings: Settings, content_length: str | None, content_type: str | None) -> None:
    headers = {}
    if content_type is not None:
        headers["Content-Type"] = content_type
    if content_length is not None:
        headers["Content-Length"] = content_length
    chunks_read = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal chunks_read
        for chunk in (b"{}" + b" " * (40 * 1024 - 2), b" " * (40 * 1024), b" " * (120 * 1024)):
            chunks_read += 1
            yield chunk

    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(settings))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.post("/auth/login", headers=headers, content=body())

    response = asyncio.run(send())

    assert response.status_code == 413
    assert response.json() == {"detail": "Nội dung yêu cầu quá lớn"}
    assert chunks_read == 2


@pytest.mark.parametrize("path", ["/admin/users", "/qa/ask", "/feedback"])
def test_json_endpoints_reject_large_body(client: TestClient, path: str) -> None:
    response = client.post(path, json={"extra": "á" * (32 * 1024)})

    assert response.status_code == 413
    assert response.json() == {"detail": "Nội dung yêu cầu quá lớn"}


@pytest.mark.parametrize(
    ("path", "field"),
    [("/corpus/upload", "file"), ("/validity/import", "docs"), ("/reviews", "file"), ("/index/1/evaluate", "golden")],
)
def test_upload_endpoints_reject_large_multipart_body(client: TestClient, path: str, field: str) -> None:
    response = client.post(path, files={field: ("large.txt", b"0" * (2 * 1024 * 1024))})

    assert response.status_code == 413
    assert response.json() == {"detail": "Nội dung yêu cầu quá lớn"}


def test_upload_body_limit_applies_without_content_type(client: TestClient) -> None:
    response = client.post("/corpus/upload", content=b"0" * (2 * 1024 * 1024 + 1))

    assert response.status_code == 413
    assert response.json() == {"detail": "Nội dung yêu cầu quá lớn"}


def test_small_corpus_upload_still_queues_job(
    client: TestClient, contributor: dict[str, str], db: Session,
) -> None:
    document = docx.Document()
    document.add_paragraph("Điều 1. Quy định chung")
    file = BytesIO()
    document.save(file)
    response = client.post("/corpus/upload", headers=contributor, files={"file": ("small.docx", file.getvalue())},
                           data={"source": "Dữ liệu mẫu"})

    assert response.status_code == 202
    assert db.get(Job, response.json()["job_id"]).kind == "ingest_document"


@pytest.mark.parametrize(
    ("field", "body"),
    [("docs", b"key,status\nTCVN 1:2000,bogus\n"), ("relations", b"from_doc,relation,to_doc\nA,bogus,B\n")],
)
def test_csv_reports_total_errors_and_caps_details(
    client: TestClient, contributor: dict[str, str], db: Session, field: str, body: bytes,
) -> None:
    header, row = body.split(b"\n", 1)
    response = client.post("/validity/import", headers=contributor, files={field: ("data.csv", header + b"\n" + row * 123)})

    assert response.status_code == 200
    report = response.json()[field]
    assert report["error_count"] == 123
    assert [line for line, _ in report["errors"]] == list(range(2, 102))
    log = db.scalars(select(AuditLog).where(AuditLog.action == "validity.import")).one()
    assert log.detail[field]["errors"] == 123


@pytest.mark.parametrize("field", ["docs", "relations"])
def test_csv_rejects_file_over_limit(client: TestClient, contributor: dict[str, str], field: str) -> None:
    body = b"key\nTCVN 1:2000\n" + b"\n" * (1024 * 1024)
    response = client.post("/validity/import", headers=contributor, files={field: ("large.csv", body)})

    assert response.status_code == 413
    assert response.json()["detail"] == "Tệp CSV vượt quá giới hạn 1 MiB"


def test_csv_row_limit_rolls_back_import(
    client: TestClient, contributor: dict[str, str], db: Session, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(importer, "MAX_CSV_ROWS", 2, raising=False)
    relations = b"from_doc,relation,to_doc\nTCVN 1:2000,replaces,TCVN 2:2000\nA,bogus,B\nA,bogus,B\n"
    response = client.post("/validity/import", headers=contributor, files={
        "docs": ("docs.csv", b"key\nTCVN 1:2000\n"),
        "relations": ("relations.csv", relations),
    })

    assert response.status_code == 422
    assert "2 dòng" in response.json()["detail"]
    assert db.scalars(select(LegalDoc)).all() == []


@pytest.mark.parametrize(
    ("limit", "value", "message"),
    [("MAX_DOCX_UNCOMPRESSED_BYTES", 128, "kích thước giải nén"),
     ("MAX_DOCX_ENTRIES", 0, "số mục"),
     ("MAX_DOCX_COMPRESSION_RATIO", 2, "tỉ lệ nén")],
)
def test_docx_checks_zip_limits_before_parsing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str, value: int, message: str,
) -> None:
    path = tmp_path / "document.docx"
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"0" * 4096)
    monkeypatch.setattr(document_parser, limit, value, raising=False)

    with pytest.raises(ValueError, match=message):
        document_parser.extract(path)


def test_pdf_rejects_too_many_pages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "document.pdf"
    writer = PdfWriter()
    for _ in range(2):
        writer.add_blank_page(width=100, height=100)
    writer.write(path)
    monkeypatch.setattr(document_parser, "MAX_PDF_PAGES", 1, raising=False)

    with pytest.raises(ValueError, match="1 trang"):
        document_parser.extract(path)


def test_format_detection_reads_four_bytes() -> None:
    class SignatureStream(BytesIO):
        def read(self, size: int = -1) -> bytes:
            assert size == 4
            return super().read(size)

    class FileWithoutSuffix(Path):
        def open(self, mode: str = "r", *args: object, **kwargs: object) -> SignatureStream:
            assert mode == "rb"
            return SignatureStream(b"unsupported")

    with pytest.raises(ValueError, match="Chỉ hỗ trợ tệp PDF hoặc DOCX"):
        document_parser.extract(FileWithoutSuffix("sha256"))


def test_reindex_reuses_queued_and_running_jobs(
    client: TestClient, contributor: dict[str, str], db: Session,
) -> None:
    first = client.post("/index/reindex", headers=contributor)
    assert first.status_code == 202
    job_id = first.json()["job_id"]
    second = client.post("/index/reindex", headers=contributor)
    claimed = queue.claim_next(db, "worker")
    assert claimed is not None and claimed.id == job_id
    third = client.post("/index/reindex", headers=contributor)

    for response in (second, third):
        assert response.status_code == 202
        assert response.json() == {"job_id": job_id, "deduplicated": True}
    assert db.scalars(select(Job.id)).all() == [job_id]

    assert queue.complete(db, claimed, {})
    db.commit()
    fourth = client.post("/index/reindex", headers=contributor)
    assert fourth.status_code == 202
    assert fourth.json()["job_id"] != job_id


def test_concurrent_reindex_requests_queue_one_job(
    client: TestClient, contributor: dict[str, str], db: Session,
) -> None:
    barrier = Barrier(3)

    def submit(_index: int) -> dict[str, int | bool]:
        barrier.wait(timeout=3)
        response = client.post("/index/reindex", headers=contributor)
        assert response.status_code == 202
        return response.json()

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(submit, range(3)))

    job_id, = db.scalars(select(Job.id)).all()
    assert all(result["job_id"] == job_id for result in results)
    assert sum(result.get("deduplicated", False) for result in results) == 2
