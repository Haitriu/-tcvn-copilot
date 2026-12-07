from app.api.main import create_app
from app.core.config import Settings
from app.jobs import queue
from app.jobs.worker import run_once
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from .conftest import login_headers, make_user


def test_api_health(settings: Settings) -> None:
    with TestClient(create_app(settings)) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


def test_api_get_job_exists_and_404(settings: Settings, db: Session) -> None:
    queued_job = queue.enqueue(db, "noop", {"x": 1})
    done_job = queue.enqueue(db, "noop", {"x": 2})
    db.commit()

    # Chỉ chạy một job (done_job sẽ được nhận sau hoặc chạy tuần tự).
    assert run_once(db, "api-test-worker")
    db.refresh(queued_job)
    db.refresh(done_job)

    make_user(db, "viewer1", "viewer")
    with TestClient(create_app(settings)) as client:
        assert client.get(f"/jobs/{queued_job.id}").status_code == 401
        client.headers.update(login_headers(client, "viewer1"))
        first_resp = client.get(f"/jobs/{queued_job.id}")
        assert first_resp.status_code == 200
        first_data = first_resp.json()
        assert first_data["id"] == queued_job.id
        assert first_data["kind"] == "noop"
        assert first_data["status"] == "succeeded"
        assert first_data["attempts"] == 1
        assert first_data["max_attempts"] == settings.job_max_attempts
        assert first_data["created_at"] is not None
        assert first_data["started_at"] is not None
        assert first_data["finished_at"] is not None

        second_resp = client.get(f"/jobs/{done_job.id}")
        assert second_resp.status_code == 200
        second_data = second_resp.json()
        assert second_data["id"] == done_job.id
        assert second_data["status"] == "queued"
        assert second_data["attempts"] == 0
        assert second_data["started_at"] is None
        assert second_data["finished_at"] is None

        missing_resp = client.get("/jobs/999999")
        assert missing_resp.status_code == 404
        assert missing_resp.json() == {"detail": "Không tìm thấy job"}
