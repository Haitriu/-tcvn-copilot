from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow


class Feedback(Base):
    """Phản hồi người dùng về một đoạn truy xuất (đúng/sai) hoặc một finding (chấp nhận/bác)."""

    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(
        Enum("retrieval", "finding", name="feedback_kind", native_enum=False, create_constraint=True))
    query: Mapped[str | None] = mapped_column(Text)
    chunk_id: Mapped[int | None] = mapped_column(ForeignKey("chunks.id", ondelete="SET NULL"))
    finding_id: Mapped[int | None] = mapped_column(ForeignKey("findings.id", ondelete="SET NULL"))
    label: Mapped[str] = mapped_column(
        Enum("positive", "negative", name="feedback_label", native_enum=False, create_constraint=True))
    note: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
