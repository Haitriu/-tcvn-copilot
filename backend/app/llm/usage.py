"""Hạn mức tiền AI theo tháng khi hệ thống trả tiền thay cho người dùng.

Số tiền là ước tính từ số token và bảng giá bên dưới, chỉ để chặn vượt mức. Hoá đơn của hãng mới là số đúng,
và giới hạn chi tiêu đặt ở trang của hãng mới là chốt chặn cuối.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.auth.models import User
from app.core.config import Settings
from app.core.db import Base, utcnow
from app.llm.base import LLMProvider, LLMResult, LLMUnavailable

# USD cho một triệu token (vào, ra). Model lạ tính theo mức cao nhất để không đếm thiếu.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-haiku-4-5": (1, 5), "claude-sonnet-5": (2, 10), "claude-sonnet-5-5": (2, 10),
          "claude-sonnet-5-6": (2, 10), "claude-opus-5-5": (4, 20), "claude-opus-5-6": (4, 20)}
UNKNOWN_PRICE = (10, 50)
USER_LIMIT = "Bạn đã dùng hết hạn mức AI của tháng này. Hạn mức mở lại vào ngày 1 tháng sau."
TOTAL_LIMIT = "Hệ thống đã dùng hết ngân sách AI của tháng này."


class AiUsage(Base):
    __tablename__ = "ai_usage"
    __table_args__ = (Index("ix_ai_usage_month_user", "month", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    model: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cost_usd: Mapped[float]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def cost_usd(result: LLMResult) -> float:
    if result.model.startswith("claude-haiku-5-5") and result.input_tokens > 100_000:
        price_in, price_out = 0.50, 2.50
    else:
        price_in, price_out = PRICES.get(result.model, UNKNOWN_PRICE)
    # Đọc cache rẻ hơn, ghi cache đắt hơn 25%; tính đọc cache bằng giá thường cho an toàn.
    tokens_in = result.input_tokens + result.cache_read_tokens + 1.25 * result.cache_write_tokens
    return (tokens_in * price_in + result.output_tokens * price_out) / 1e6


def _month() -> str:
    return utcnow().strftime("%Y-%m")


def spent(db: Session, user_id: int | None = None) -> float:
    query = select(func.coalesce(func.sum(AiUsage.cost_usd), 0.0)).where(AiUsage.month == _month())
    if user_id is not None:
        query = query.where(AiUsage.user_id == user_id)
    return float(db.scalar(query) or 0)


def limit_message(db: Session, settings: Settings, user_id: int | None) -> str | None:
    if spent(db) >= settings.ai_total_monthly_usd:
        return TOTAL_LIMIT
    user = db.get(User, user_id) if user_id is not None else None
    if (user is None or user.role != "admin") and spent(db, user_id) >= settings.ai_user_monthly_usd:
        return USER_LIMIT
    return None


class MeteredProvider:
    """Kiểm hạn mức trước và ghi chi phí sau mỗi lượt. Các lượt chạy cùng lúc có thể vượt mức một chút.

    Dùng phiên riêng để chi phí vẫn được ghi khi tác vụ gọi nó thất bại và hoàn tác.
    """

    def __init__(self, inner: LLMProvider, settings: Settings, db: Session, user_id: int | None) -> None:
        self._inner, self._settings, self._bind, self._user_id = inner, settings, db.get_bind(), user_id

    def generate(self, system: str, user: str, *, model: str, max_tokens: int = 1024) -> LLMResult:
        with Session(self._bind) as db:
            if message := limit_message(db, self._settings, self._user_id):
                raise LLMUnavailable(message)
        result = self._inner.generate(system, user, model=model, max_tokens=max_tokens)
        with Session(self._bind) as db:
            db.add(AiUsage(month=_month(), user_id=self._user_id, model=result.model[:64], input_tokens=result.input_tokens,
                           output_tokens=result.output_tokens, cost_usd=cost_usd(result)))
            db.commit()
        return result
