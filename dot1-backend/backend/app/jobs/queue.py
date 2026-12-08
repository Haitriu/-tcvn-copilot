from typing import Any

from sqlalchemy import Update, case, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import utcnow
from app.jobs.models import Job, JobEnqueueLock


def enqueue(db: Session, kind: str, payload: dict[str, Any], user_id: int | None = None) -> Job:
    """Thêm job vào giao dịch hiện tại."""
    job = Job(kind=kind, payload=payload, created_by=user_id, max_attempts=get_settings().job_max_attempts)
    db.add(job)
    db.flush()
    return job


def enqueue_reindex(db: Session, user_id: int) -> tuple[Job, bool]:
    """Tái sử dụng job đang chờ hoặc chạy, giữ khoá đến hết giao dịch."""
    # UPDATE tuần tự hoá các yêu cầu trước khi kiểm tra hàng đợi.
    lock = db.execute(update(JobEnqueueLock).where(JobEnqueueLock.kind == "reindex")
                      .values(kind=JobEnqueueLock.kind))
    if lock.rowcount != 1:
        raise RuntimeError("Thiếu hàng khoá xếp lịch lập chỉ mục")

    existing = db.scalar(
        select(Job).where(Job.kind == "reindex", Job.status.in_(("queued", "running")))
        .order_by(Job.created_at, Job.id).limit(1)
    )
    if existing is not None:
        return existing, True
    return enqueue(db, "reindex", {}, user_id), False


def claim_next(db: Session, worker_id: str) -> Job | None:
    """Nhận và commit một job trước khi worker chạy handler."""
    while True:
        job_id = db.scalar(
            select(Job.id).where(Job.status == "queued").order_by(Job.created_at, Job.id).limit(1)
        )
        if job_id is None:
            db.commit()
            return None

        now = utcnow()
        claimed = db.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == "queued")
            .execution_options(synchronize_session=False)
            .values(
                status="running",
                attempts=Job.attempts + 1,
                started_at=now,
                locked_by=worker_id,
                locked_at=now,
            )
        )
        if claimed.rowcount == 1:
            job = db.get(Job, job_id, populate_existing=True)
            db.commit()
            return job
        db.commit()


def _running_job(job: Job | int, attempt: int | None) -> Update:
    if isinstance(job, Job):
        return update(Job).where(
            Job.id == job.id, Job.status == "running", Job.attempts == job.attempts,
            Job.locked_by == job.locked_by,
        )
    statement = update(Job).where(Job.id == job, Job.status == "running")
    if attempt is not None:
        statement = statement.where(Job.attempts == attempt)
    return statement


def complete(db: Session, job: Job | int, result: dict[str, Any], *, attempt: int | None = None) -> bool:
    updated = db.execute(
        _running_job(job, attempt).values(
            status="succeeded", result=result, error=None, finished_at=utcnow(), locked_by=None, locked_at=None,
        )
    )
    return updated.rowcount == 1


def fail(db: Session, job: Job | int, error: str, *, attempt: int | None = None) -> bool:
    retry = Job.attempts < Job.max_attempts
    updated = db.execute(
        _running_job(job, attempt).values(
            status=case((retry, "queued"), else_="failed"),
            error=error,
            finished_at=case((retry, None), else_=utcnow()),
            locked_by=None,
            locked_at=None,
        )
    )
    return updated.rowcount == 1


def cancel(db: Session, job: Job | int) -> bool:
    job_id = job.id if isinstance(job, Job) else job
    updated = db.execute(
        update(Job)
        .where(Job.id == job_id, Job.status.in_(("queued", "running")))
        .values(status="cancelled", finished_at=utcnow(), locked_by=None, locked_at=None)
    )
    return updated.rowcount == 1
