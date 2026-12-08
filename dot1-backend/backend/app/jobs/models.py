from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Connection, DateTime, Enum, ForeignKey, Index, Table, Text, event
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow


class JobEnqueueLock(Base):
    __tablename__ = "job_enqueue_locks"

    kind: Mapped[str] = mapped_column(primary_key=True)


@event.listens_for(JobEnqueueLock.__table__, "after_create")
def _seed_enqueue_locks(table: Table, connection: Connection, **_kwargs: object) -> None:
    connection.execute(table.insert().values(kind="reindex"))


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status_created_at_id", "status", "created_at", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str]
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(
        Enum(
            "queued", "running", "succeeded", "failed", "cancelled",
            name="job_status", native_enum=False, create_constraint=True,
        ),
        default="queued",
    )
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int]
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_by: Mapped[str | None]
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
