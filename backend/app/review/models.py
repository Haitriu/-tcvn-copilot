from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, Enum, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow

SEVERITIES = ("error", "warning", "info")


class ReviewRun(Base):
    __tablename__ = "review_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_document_id: Mapped[int] = mapped_column(ForeignKey("source_documents.id"), index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    at_date: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    index_version_id: Mapped[int | None]
    summary: Mapped[dict | None] = mapped_column(JSON)


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id", ondelete="CASCADE"), index=True)
    severity: Mapped[str] = mapped_column(
        Enum(*SEVERITIES, name="finding_severity", native_enum=False, create_constraint=True))
    category: Mapped[str] = mapped_column(String(16))  # validity | rule | judge
    message: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str | None] = mapped_column(Text)  # trích từ hồ sơ
    clause: Mapped[str | None] = mapped_column(Text)  # điều khoản tham chiếu
    location: Mapped[str | None]
    citation: Mapped[dict | None] = mapped_column(JSON)
    feedback: Mapped[str | None] = mapped_column(String(16))  # accepted | rejected (T8)
