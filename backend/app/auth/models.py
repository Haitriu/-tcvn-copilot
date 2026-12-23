from datetime import datetime
from typing import Literal

from sqlalchemy import Connection, DateTime, Enum, ForeignKey, Index, String, Table, event, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base, utcnow


class LoginAttempt(Base):
    """Một lần đăng nhập sai trong cửa sổ giới hạn."""

    __tablename__ = "login_attempts"
    __table_args__ = (
        Index("ix_login_attempts_username_at", "username", "attempted_at"),
        Index("ix_login_attempts_ip_at", "ip_address", "attempted_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(255))
    ip_address: Mapped[str] = mapped_column(String(255))
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AuthLock(Base):
    __tablename__ = "auth_locks"

    scope: Mapped[str] = mapped_column(String(16), primary_key=True)


@event.listens_for(AuthLock.__table__, "after_create")
def _seed_locks(table: Table, connection: Connection, **_kwargs: object) -> None:
    connection.execute(table.insert(), [{"scope": "login"}, {"scope": "admin"}])


def lock_auth_state(db: Session, scope: Literal["login", "admin"]) -> None:
    """Tuần tự hoá quyết định cần đọc nhiều hàng trong cùng giao dịch."""
    lock = db.execute(update(AuthLock).where(AuthLock.scope == scope).values(scope=AuthLock.scope))
    if lock.rowcount != 1:
        raise RuntimeError("Thiếu hàng khoá xác thực trong cơ sở dữ liệu")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str]
    role: Mapped[str] = mapped_column(
        Enum("admin", "contributor", "viewer", name="user_role", native_enum=False, create_constraint=True)
    )
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserIdentity(Base):
    """Tài khoản bên ngoài (Google) gắn với một người dùng."""

    __tablename__ = "user_identities"

    provider: Mapped[str] = mapped_column(String(16), primary_key=True)
    subject: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    jti: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
