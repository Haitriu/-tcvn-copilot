from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow


class SourceDocument(Base):
    __tablename__ = "source_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    stored_file_id: Mapped[int] = mapped_column(ForeignKey("stored_files.id"), index=True)
    dataset_version_id: Mapped[int | None] = mapped_column(ForeignKey("dataset_versions.id"), index=True)
    doc_type: Mapped[str] = mapped_column(String(32))
    doc_number: Mapped[str | None] = mapped_column(String(255))
    title: Mapped[str | None]
    needs_ocr: Mapped[bool] = mapped_column(default=False)
    page_count: Mapped[int] = mapped_column(default=0)
    full_text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (UniqueConstraint("source_document_id", "seq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_document_id: Mapped[int] = mapped_column(ForeignKey("source_documents.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int]
    label: Mapped[str] = mapped_column(String(255))
    path: Mapped[list] = mapped_column(JSON)
    kind: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    table_markdown: Mapped[str | None] = mapped_column(Text)
    page_from: Mapped[int]
    page_to: Mapped[int]
    char_start: Mapped[int]
    char_end: Mapped[int]
