import logging
import signal
from threading import Event
from types import FrameType
from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal, engine, init_db
from app.jobs import (
    handlers,  # noqa: F401  (đăng ký handler)
    queue,
)
from app.jobs.errors import format_job_error
from app.jobs.registry import get_handler

logger = logging.getLogger(__name__)


def run_once(db: Session, worker_id: str) -> bool:
    job = queue.claim_next(db, worker_id)
    if job is None:
        return False

    job_id, attempt = job.id, job.attempts
    try:
        result = get_handler(job.kind)(db, job.payload)
        if queue.complete(db, job_id, result, attempt=attempt):
            db.commit()
        else:
            db.rollback()
    except Exception as exc:  # noqa: BLE001 — lỗi của handler được ghi vào trạng thái job
        error = format_job_error(exc)
        db.rollback()
        queue.fail(db, job_id, error, attempt=attempt)
        db.commit()
    return True


def main() -> None:
    settings = get_settings()
    stop = Event()
    worker_id = str(uuid4())

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        stop.set()

    previous_handlers = {
        signum: signal.signal(signum, request_stop) for signum in (signal.SIGINT, signal.SIGTERM)
    }
    try:
        init_db(engine)
        while not stop.is_set():
            with SessionLocal() as db:
                try:
                    worked = run_once(db, worker_id)
                except SQLAlchemyError:
                    logger.exception("Worker gặp lỗi khi truy cập cơ sở dữ liệu")
                    worked = False
            if not worked:
                stop.wait(settings.job_poll_interval_s)
    finally:
        for signum, previous in previous_handlers.items():
            signal.signal(signum, previous)


if __name__ == "__main__":
    main()
