from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.auth.models import LoginAttempt, lock_auth_state
from app.core.db import utcnow

WINDOW = timedelta(minutes=15)
USERNAME_LIMIT = 5
IP_LIMIT = 20


def _limited(db: Session, username: str, ip_address: str, cutoff: datetime) -> bool:
    recent = select(func.count()).select_from(LoginAttempt).where(LoginAttempt.attempted_at > cutoff)
    username_count = recent.where(LoginAttempt.username == username).scalar_subquery()
    ip_count = recent.where(LoginAttempt.ip_address == ip_address).scalar_subquery()
    return bool(db.scalar(select((username_count >= USERNAME_LIMIT) | (ip_count >= IP_LIMIT))))


def is_login_limited(db: Session, username: str, ip_address: str) -> bool:
    """Kiểm tra trước khi dành tài nguyên cho Argon2."""
    return _limited(db, username, ip_address, utcnow() - WINDOW)


def admit_login(db: Session, username: str, ip_address: str) -> bool:
    """Giữ khoá đến khi bên gọi đã ghi nhận kết quả và kết thúc giao dịch."""
    lock_auth_state(db, "login")
    now = utcnow()
    cutoff = now - WINDOW
    db.execute(delete(LoginAttempt).where(LoginAttempt.attempted_at <= cutoff))
    return not _limited(db, username, ip_address, cutoff)


def record_failure(db: Session, username: str, ip_address: str) -> None:
    db.add(LoginAttempt(username=username, ip_address=ip_address))
