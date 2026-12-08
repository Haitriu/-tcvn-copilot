"""Băm mật khẩu (argon2) và JWT access/refresh có xoay vòng refresh token."""

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth.models import RefreshToken, User
from app.core.config import Settings
from app.core.db import utcnow

ALGORITHM = "HS256"
MIN_PASSWORD_LENGTH = 10
TokenType = Literal["access", "refresh"]

_hasher = PasswordHasher()
# Hash giả để thời gian xử lý khi user không tồn tại tương đương khi sai mật khẩu.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


class InvalidToken(Exception):
    """Token sai, hết hạn, sai loại, hoặc user không còn hợp lệ."""


class RefreshTokenReused(InvalidToken):
    """Refresh token đã thu hồi bị dùng lại — coi như bị đánh cắp."""

    def __init__(self, user_id: int) -> None:
        super().__init__("refresh token reused")
        self.user_id = user_id


def validate_password(username: str, password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Mật khẩu phải có ít nhất {MIN_PASSWORD_LENGTH} ký tự")
    if password.strip().casefold() == username.strip().casefold():
        raise ValueError("Mật khẩu không được trùng tên đăng nhập")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def authenticate(db: Session, username: str, password: str) -> User | None:
    """Trả user nếu đúng mật khẩu và đang hoạt động; luôn chạy argon2 đúng một lần."""
    user = db.scalar(select(User).where(User.username == username))
    stored = user.password_hash if user is not None else _DUMMY_HASH
    try:
        _hasher.verify(stored, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return None
    if user is None or not user.is_active:
        return None
    if _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = _hasher.hash(password)
    return user


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: str = "bearer"


def _encode(user: User, kind: TokenType, lifetime: timedelta, settings: Settings) -> tuple[str, str, datetime]:
    now = datetime.now(UTC)
    jti = secrets.token_hex(16)
    expires = now + lifetime
    claims = {"sub": str(user.id), "role": user.role, "type": kind, "jti": jti, "iat": now, "exp": expires}
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM), jti, expires


def _decode(token: str, kind: TokenType, settings: Settings) -> dict[str, Any]:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[ALGORITHM],
            options={"require": ["sub", "type", "jti", "iat", "exp"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidToken(str(exc)) from None
    if claims.get("type") != kind:
        raise InvalidToken("wrong token type")
    return claims


def _active_user(db: Session, claims: dict[str, Any], *, lock: bool = False) -> User:
    try:
        user_id = int(claims["sub"])
    except (TypeError, ValueError):
        raise InvalidToken("bad subject") from None
    user = db.get(User, user_id, with_for_update=lock, populate_existing=lock)
    if user is None or not user.is_active:
        raise InvalidToken("inactive user")
    return user


def issue_tokens(db: Session, user: User, settings: Settings) -> TokenPair:
    """Tạo cặp token; refresh token được ghi vào giao dịch hiện tại (bên gọi commit)."""
    access_lifetime = timedelta(minutes=settings.jwt_access_minutes)
    access, _, _ = _encode(user, "access", access_lifetime, settings)
    refresh, jti, expires = _encode(user, "refresh", timedelta(days=settings.jwt_refresh_days), settings)
    db.add(RefreshToken(jti=jti, user_id=user.id, expires_at=expires, revoked_at=None))
    db.flush()
    return TokenPair(access, refresh, int(access_lifetime.total_seconds()))


def access_user(db: Session, token: str, settings: Settings) -> User:
    """User của access token. Vai trò luôn lấy từ DB, không tin claim `role`."""
    return _active_user(db, _decode(token, "access", settings))


def revoke_all(db: Session, user_id: int) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


def rotate_refresh(db: Session, token: str, settings: Settings) -> tuple[User, TokenPair]:
    """Đổi refresh token lấy cặp mới; token cũ chỉ dùng được một lần.

    Dùng lại token đã thu hồi ⇒ thu hồi mọi refresh token của user và ném `RefreshTokenReused`
    (bên gọi phải commit việc thu hồi trước khi trả lỗi).
    """
    claims = _decode(token, "refresh", settings)
    # Giữ khoá user trước hàng token, cùng thứ tự với giao dịch đổi vai trò/khoá tài khoản.
    user = _active_user(db, claims, lock=True)
    record = db.get(RefreshToken, claims["jti"])
    if record is None or str(record.user_id) != str(claims["sub"]):
        raise InvalidToken("unknown refresh token")
    # Cập nhật có điều kiện: chỉ một yêu cầu đồng thời thắng.
    claimed = db.execute(
        update(RefreshToken)
        .where(RefreshToken.jti == record.jti, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    if claimed.rowcount != 1:
        revoke_all(db, record.user_id)
        raise RefreshTokenReused(record.user_id)
    return user, issue_tokens(db, user, settings)


def revoke_refresh(db: Session, token: str, settings: Settings) -> int | None:
    """Thu hồi một refresh token (logout). Trả user_id nếu token hợp lệ."""
    claims = _decode(token, "refresh", settings)
    record = db.get(RefreshToken, claims["jti"])
    if record is None:
        raise InvalidToken("unknown refresh token")
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.jti == record.jti, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    return record.user_id
