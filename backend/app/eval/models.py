from datetime import datetime

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    index_version_id: Mapped[int] = mapped_column(index=True)
    kind: Mapped[str] = mapped_column(String(32), default="retrieval")
    k: Mapped[int] = mapped_column(default=5)
    n_cases: Mapped[int] = mapped_column(default=0)
    metrics: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
