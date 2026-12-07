import os
import signal
import threading
import time
from typing import Any

import pytest
from app.core.config import Settings, get_settings
from app.core.db import make_engine
from app.jobs import queue, registry, worker
from app.jobs.models import Job
from sqlalchemy.orm import Session, sessionmaker


def test_run_once_with_temporary_success_and_failing_handlers(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def success_handler(_db: Session, payload: dict[str, Any]) -> dict[str, Any]:
        return {"echo": payload["value"] * 2}

    def failing_handler(_db: Session, payload: dict[str, Any]) -> dict[str, Any]:
        raise ValueError(f"bad:{payload['reason']}")

    monkeypatch.setitem(registry._handlers, "tmp_success", success_handler)
    monkeypatch.setitem(registry._handlers, "tmp_fail", failing_handler)

    ok_job = queue.enqueue(db, "tmp_success", {"value": 21})
    bad_job = queue.enqueue(db, "tmp_fail", {"reason": "invalid"})
    bad_job.max_attempts = 1
    db.commit()

    assert worker.run_once(db, "w-1")
    ok_refreshed = db.get(Job, ok_job.id, populate_existing=True)
    assert ok_refreshed is not None
    assert ok_refreshed.status == "succeeded"
    assert ok_refreshed.result == {"echo": 42}
    assert ok_refreshed.error is None
    assert ok_refreshed.finished_at is not None

    assert worker.run_once(db, "w-1")
    bad_refreshed = db.get(Job, bad_job.id, populate_existing=True)
    assert bad_refreshed is not None
    assert bad_refreshed.status == "failed"
    assert bad_refreshed.finished_at is not None
    assert "ValueError: bad:invalid" in (bad_refreshed.error or "")
    assert not worker.run_once(db, "w-1")


def test_run_once_truncates_deep_and_long_traceback(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def outer_frame_should_be_trimmed(depth: int) -> None:
        inner_recursive_frame(depth)

    def inner_recursive_frame(depth: int) -> None:
        if depth > 0:
            inner_recursive_frame(depth - 1)
        raise RuntimeError("Z" * 5000)

    def deep_handler(_db: Session, _payload: dict[str, Any]) -> dict[str, Any]:
        outer_frame_should_be_trimmed(12)
        return {}

    monkeypatch.setitem(registry._handlers, "tmp_deep", deep_handler)
    job = queue.enqueue(db, "tmp_deep", {})
    job.max_attempts = 1
    db.commit()

    assert worker.run_once(db, "w-1")
    refreshed = db.get(Job, job.id, populate_existing=True)
    assert refreshed is not None
    assert refreshed.status == "failed"
    error = refreshed.error or ""
    assert len(error) == 4000
    assert error.rstrip().endswith("Z" * 100)

    # Kiểm tra riêng giới hạn 8 khung stack khi thông báo lỗi ngắn.
    def short_deep_handler(_db: Session, _payload: dict[str, Any]) -> dict[str, Any]:
        def outer_marker() -> None:
            def recurse(n: int) -> None:
                if n > 0:
                    recurse(n - 1)
                raise RuntimeError("short-msg")

            recurse(12)

        outer_marker()
        return {}

    monkeypatch.setitem(registry._handlers, "tmp_deep_short", short_deep_handler)
    short_job = queue.enqueue(db, "tmp_deep_short", {})
    short_job.max_attempts = 1
    db.commit()

    assert worker.run_once(db, "w-1")
    short_refreshed = db.get(Job, short_job.id, populate_existing=True)
    assert short_refreshed is not None
    short_error = short_refreshed.error or ""
    assert "outer_marker" not in short_error
    assert "recurse" in short_error
    assert "RuntimeError: short-msg" in short_error


def test_run_once_missing_handler_fails_job(db: Session) -> None:
    job = queue.enqueue(db, "unregistered_kind_xyz", {})
    job.max_attempts = 1
    db.commit()

    assert worker.run_once(db, "w-1")
    refreshed = db.get(Job, job.id, populate_existing=True)
    assert refreshed is not None
    assert refreshed.status == "failed"
    assert refreshed.finished_at is not None
    assert "LookupError" in (refreshed.error or "")


def test_worker_main_stops_on_sigterm(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    if threading.current_thread() is not threading.main_thread():
        pytest.skip("signal.signal chỉ hoạt động trên main thread")

    monkeypatch.setenv("JOB_POLL_INTERVAL_S", "0.2")
    get_settings.cache_clear()
    test_engine = make_engine(settings.database_url)
    test_session_local = sessionmaker(bind=test_engine, expire_on_commit=False)
    monkeypatch.setattr(worker, "engine", test_engine)
    monkeypatch.setattr(worker, "SessionLocal", test_session_local)

    original_sigterm = signal.getsignal(signal.SIGTERM)
    original_sigint = signal.getsignal(signal.SIGINT)
    sent_signal = threading.Event()

    def send_sigterm_when_ready() -> None:
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            if signal.getsignal(signal.SIGTERM) is not original_sigterm:
                os.kill(os.getpid(), signal.SIGTERM)
                sent_signal.set()
                return
            time.sleep(0.01)

    sender = threading.Thread(target=send_sigterm_when_ready, daemon=True)
    sender.start()
    try:
        worker.main()
    finally:
        sender.join(timeout=1.0)
        test_engine.dispose()

    assert sent_signal.is_set()
    assert signal.getsignal(signal.SIGTERM) == original_sigterm
    assert signal.getsignal(signal.SIGINT) == original_sigint
