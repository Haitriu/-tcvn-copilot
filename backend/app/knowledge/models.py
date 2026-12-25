from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, DateTime, Enum, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow

EVIDENCE = ("measured", "simulated", "study", "guidance")


class KnowledgeSource(Base):
    """Một tệp dữ liệu kỹ thuật đã nạp. Chỉ để tham khảo, không phải căn cứ pháp lý."""

    __tablename__ = "knowledge_sources"
    __table_args__ = (
        CheckConstraint("length(trim(license)) > 0", name="knowledge_source_license_required"),
        CheckConstraint("url IS NOT NULL OR doi IS NOT NULL", name="knowledge_source_locator_required"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_version_id: Mapped[int] = mapped_column(ForeignKey("dataset_versions.id"), index=True)
    stored_file_id: Mapped[int] = mapped_column(ForeignKey("stored_files.id"), index=True)
    title: Mapped[str] = mapped_column(Text)
    authors: Mapped[str | None] = mapped_column(Text)
    year: Mapped[int | None]
    doi: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    license: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    origin: Mapped[str] = mapped_column(String(2), index=True)
    evidence: Mapped[str] = mapped_column(
        Enum(*EVIDENCE, name="knowledge_evidence", native_enum=False, create_constraint=True), index=True
    )
    confidential: Mapped[bool] = mapped_column(default=False)
    warnings: Mapped[list[str]] = mapped_column(JSON, default=list)  # ô không đọc được giá trị khi nạp
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class KnowledgeRecord(Base):
    """Một dòng số liệu, giá trị giữ nguyên như trong tệp nguồn."""

    __tablename__ = "knowledge_records"
    __table_args__ = (
        CheckConstraint("row_no IS NOT NULL OR page IS NOT NULL", name="knowledge_record_position_required"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("knowledge_sources.id", ondelete="CASCADE"), index=True)
    sheet: Mapped[str | None] = mapped_column(Text)
    page: Mapped[int | None]
    row_no: Mapped[int | None]
    record_type: Mapped[str | None] = mapped_column(String(64), index=True)
    values: Mapped[dict[str, Any]] = mapped_column(JSON)
    units: Mapped[dict[str, str | None]] = mapped_column(JSON)
    group_key: Mapped[str] = mapped_column(String(64), index=True)


class KnowledgeIndexVersion(Base):
    """Chỉ mục đoạn văn của riêng kho kỹ thuật, cùng cách dùng với `IndexVersion` của kho pháp lý."""

    __tablename__ = "knowledge_index_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    embedder: Mapped[str] = mapped_column(String(64))
    n_chunks: Mapped[int] = mapped_column(default=0)
    path: Mapped[str]
    status: Mapped[str] = mapped_column(
        Enum("ready", "active", "archived", name="knowledge_index_status", native_enum=False, create_constraint=True),
        default="ready",
    )
