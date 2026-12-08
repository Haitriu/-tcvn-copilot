from asyncio import run
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from app.api.main import create_app
from app.auth.models import User
from app.core.config import Settings
from app.documents.models import Dataset, StoredFile
from app.documents.service import UploadTooLarge, new_version, save_upload
from app.jobs import queue
from app.jobs.registry import job_handler
from app.jobs.worker import run_once
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session


def test_health(settings: Settings) -> None:
    app = create_app(settings)

    async def check_health() -> None:
        async with (
            app.router.lifespan_context(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
        ):
            response = await client.get("/health")
            assert response.status_code == 200
            assert response.json() == {"status": "ok"}

    run(check_health())


def test_upload_deduplicates(settings: Settings, db: Session) -> None:
    content = b"same contents"
    first = save_upload(db, BytesIO(content), r"..\folder/first.txt", "text/plain")
    second = save_upload(db, BytesIO(content), "second.txt", "text/plain")

    digest = sha256(content).hexdigest()
    assert first.id == second.id
    assert first.sha256 == digest
    assert first.original_name == "first.txt"
    assert first.size == len(content)
    assert Path(first.path) == settings.upload_dir / digest[:2] / digest
    assert Path(first.path).read_bytes() == content
    assert db.scalar(select(func.count()).select_from(StoredFile)) == 1
    assert list(settings.upload_dir.glob(".upload-*")) == []


def test_oversized_upload_cleans_up(settings: Settings, db: Session) -> None:
    content = b"x" * (settings.max_upload_mb * 1024 * 1024 + 1)
    with pytest.raises(UploadTooLarge):
        save_upload(db, BytesIO(content), "large.txt", "text/plain")
    assert list(settings.upload_dir.iterdir()) == []
    assert db.scalar(select(func.count()).select_from(StoredFile)) == 0


def test_worker_succeeds(db: Session) -> None:
    job = queue.enqueue(db, "noop", {})
    assert run_once(db, "worker-1")
    assert job.status == "succeeded"
    assert job.result == {"ok": True}
    assert job.attempts == 1
    assert job.locked_by is None
    assert not run_once(db, "worker-1")


@job_handler("smoke_failing_job")
def _failing_job(db: Session, _payload: dict[str, Any]) -> dict[str, Any]:
    db.add(User(username="rollback", password_hash="hash", role="viewer"))
    db.flush()
    raise RuntimeError("Lỗi kiểm thử")


def test_worker_retries_then_fails(db: Session) -> None:
    job = queue.enqueue(db, "smoke_failing_job", {})

    for attempt in range(1, job.max_attempts + 1):
        assert run_once(db, "worker-1")
        assert job.attempts == attempt
        assert job.status == ("queued" if attempt < job.max_attempts else "failed")
        assert job.locked_by is None
        assert "RuntimeError: Lỗi kiểm thử" in (job.error or "")

    assert job.finished_at is not None
    assert db.scalar(select(func.count()).select_from(User)) == 0
    assert not run_once(db, "worker-1")


def test_dataset_version_increments(db: Session) -> None:
    user = User(username="contributor", password_hash="hash", role="contributor")
    db.add(user)
    db.flush()
    dataset = Dataset(name="Mẫu", kind="legal_corpus", created_by=user.id)
    another_dataset = Dataset(name="Mẫu khác", kind="golden_set", created_by=user.id)
    db.add_all((dataset, another_dataset))
    db.flush()

    assert new_version(db, dataset.id, user.id, None).version == 1
    second = new_version(db, dataset.id, user.id, "Bổ sung")
    assert second.version == 2
    assert second.note == "Bổ sung"
    assert second.status == "draft"
    assert new_version(db, another_dataset.id, user.id, None).version == 1
