"""Người ngoài tự đăng ký hoặc đăng nhập bằng Google. Chỉ mở khi `OPEN_SIGNUP=1`."""

import re
import secrets
from collections.abc import Callable
from functools import lru_cache
from typing import Annotated, Any

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.admin import UsernameTaken, insert_user
from app.auth.deps import unauthorized
from app.auth.models import LoginAttempt, User, UserIdentity, lock_auth_state
from app.auth.ratelimit import WINDOW, record_failure
from app.auth.router import TokenOut
from app.auth.security import hash_password, issue_tokens, validate_password
from app.core.config import Settings, get_settings
from app.core.db import get_db, utcnow
from app.documents.service import audit

router = APIRouter(prefix="/auth", tags=["auth"])
Database = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]
# Không cho dấu @ để không ai giữ chỗ trước địa chỉ email của người đăng nhập bằng Google.
USERNAME = re.compile(r"[a-z0-9][a-z0-9._-]{2,39}")
RESERVED = {"admin", "administrator", "quantri", "quan-tri", "root", "system"}  # tránh giả danh người vận hành
SIGNUPS_PER_IP = 5
GOOGLE_KEYS = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ["https://accounts.google.com", "accounts.google.com"]


class SignupIn(BaseModel):
    username: str = Field(max_length=255)
    password: SecretStr = Field(max_length=1024)


class GoogleIn(BaseModel):
    credential: str = Field(max_length=8192)


def _require_open(settings: Settings) -> None:
    if not settings.open_signup:
        raise HTTPException(403, "Hệ thống chưa mở đăng ký. Hãy liên hệ quản trị viên.")


def _admit(db: Session, ip_address: str) -> None:
    """Giới hạn số tài khoản mới từ một địa chỉ mạng, đếm chung bảng với đăng nhập sai."""
    lock_auth_state(db, "login")
    marker = f"đăng ký {ip_address}"
    recent = db.scalar(select(func.count()).select_from(LoginAttempt).where(
        LoginAttempt.username == marker, LoginAttempt.attempted_at > utcnow() - WINDOW))
    if (recent or 0) >= SIGNUPS_PER_IP:
        db.rollback()
        raise HTTPException(429, "Có quá nhiều tài khoản vừa được tạo từ mạng này. Vui lòng thử lại sau 15 phút.")
    record_failure(db, marker, ip_address)


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _enter(db: Session, user: User, settings: Settings, action: str, ip_address: str) -> TokenOut:
    pair = issue_tokens(db, user, settings)
    audit(db, user.id, action, "user", user.id, ip=ip_address)
    db.commit()
    return TokenOut.model_validate(pair, from_attributes=True)


@router.get("/options")
def options(settings: AppSettings) -> dict[str, Any]:
    """Trang đăng nhập hỏi trước khi có tài khoản, nên chỉ trả thứ công khai."""
    return {"signup": settings.open_signup,
            "google_client_id": settings.google_client_id or None if settings.open_signup else None}


@router.post("/signup", status_code=201)
def signup(data: SignupIn, request: Request, db: Database, settings: AppSettings) -> TokenOut:
    _require_open(settings)
    if not USERNAME.fullmatch(data.username):
        raise HTTPException(422, "Tên đăng nhập dài 3 đến 40 ký tự, chỉ gồm chữ thường không dấu, số và các dấu . _ -")
    password = data.password.get_secret_value()
    try:
        validate_password(data.username, password)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    _admit(db, _ip(request))
    lock_auth_state(db, "admin")
    if data.username in RESERVED or db.scalar(select(User.id).where(func.lower(User.username) == data.username)) is not None:
        db.commit()  # vẫn tính vào giới hạn, để không dò được danh sách tên
        raise HTTPException(409, "Tên đăng nhập đã có người dùng.")
    user = User(username=data.username, password_hash=hash_password(password), role="contributor")
    insert_user(db, user, None)
    return _enter(db, user, settings, "auth.signup", _ip(request))


@lru_cache
def _google_keys() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(GOOGLE_KEYS, timeout=10)


def google_key(token: str) -> Any:
    return _google_keys().get_signing_key_from_jwt(token).key


def verify_google(token: str, client_id: str, key_for: Callable[[str], Any]) -> dict[str, Any]:
    claims = jwt.decode(token, key_for(token), algorithms=["RS256"], audience=client_id, issuer=GOOGLE_ISSUERS,
                        options={"require": ["sub", "aud", "iss", "exp"]}, leeway=10)
    if claims.get("email_verified") is not True or not claims.get("email"):
        raise jwt.InvalidTokenError("email chưa xác minh")
    return claims


def get_google_key() -> Callable[[str], Any]:
    return google_key


@router.post("/google")
def google(data: GoogleIn, request: Request, db: Database, settings: AppSettings,
           key_for: Annotated[Callable[[str], Any], Depends(get_google_key)]) -> TokenOut:
    _require_open(settings)
    if not settings.google_client_id:
        raise HTTPException(403, "Hệ thống chưa bật đăng nhập bằng Google.")
    try:
        claims = verify_google(data.credential, settings.google_client_id, key_for)
    except jwt.PyJWKClientConnectionError:
        raise HTTPException(503, "Chưa kết nối được Google. Vui lòng thử lại.") from None
    except jwt.PyJWTError:
        raise HTTPException(401, "Google không xác nhận lần đăng nhập này. Vui lòng thử lại.") from None
    lock_auth_state(db, "admin")
    known = db.get(UserIdentity, ("google", claims["sub"]))
    if known is not None:
        user = db.get(User, known.user_id)
        if user is None or not user.is_active:
            raise unauthorized()
        return _enter(db, user, settings, "auth.google", _ip(request))
    _admit(db, _ip(request))
    # Không tự nối vào tài khoản mật khẩu trùng email: tài khoản đó có thể do người khác tạo.
    user = User(username=claims["email"][:255], password_hash=hash_password(secrets.token_urlsafe(32)), role="contributor")
    try:
        insert_user(db, user, None)
    except UsernameTaken:
        user.username = f"{claims['email'][:240]} ({secrets.token_hex(3)})"
        insert_user(db, user, None)
    db.add(UserIdentity(provider="google", subject=claims["sub"], user_id=user.id))
    return _enter(db, user, settings, "auth.signup_google", _ip(request))
