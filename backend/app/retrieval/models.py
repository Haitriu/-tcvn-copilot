from datetime import datetime

from sqlalchemy import JSON, DateTime, Enum, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow


class IndexVersion(Base):
    __tablename__ = "index_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    embedder: Mapped[str] = mapped_column(String(64))
    n_chunks: Mapped[int] = mapped_column(default=0)
    path: Mapped[str]
    status: Mapped[str] = mapped_column(
        Enum("ready", "active", "archived", name="index_status", native_enum=False, create_constraint=True),
        default="ready",
    )
    metrics: Mapped[dict | None] = mapped_column(JSON)
