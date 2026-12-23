"""Đăng nhập, làm mới token, đăng xuất, thông tin người dùng hiện tại."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy.orm import Session

from app.auth.access import only_own
from app.auth.admin import uses_google
from app.auth.deps import get_current_user, has_role, unauthorized
from app.auth.models import User
from app.auth.ratelimit import admit_login, is_login_limited, record_failure
from app.auth.security import (
    InvalidToken,
    RefreshTokenReused,
    authenticate,
    hash_password,
    issue_tokens,
    revoke_all,
    revoke_refresh,
    rotate_refresh,
    validate_password,
)
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.documents.service import audit

router = APIRouter(prefix="/auth", tags=["auth"])
Database = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]


class LoginIn(BaseModel):
    # Giới hạn độ dài chống tốn tài nguyên băm; NUL bị Postgres từ chối (sẽ thành lỗi 500 nếu lọt xuống DB).
    username: str = Field(max_length=255)
    password: str = Field(max_length=1024)

    @field_validator("username", "password")
    @classmethod
    def no_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("ký tự không hợp lệ")
        return value


class PasswordIn(BaseModel):
    current: str = Field(max_length=1024)
    new: str = Field(max_length=1024)


class RefreshIn(BaseModel):
    refresh_token: str


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str
    expires_in: int


class MeOut(BaseModel):
    id: int
    username: str
    role: str
    is_active: bool
    can_curate: bool  # được sửa kho văn bản dùng chung
    google: bool  # đăng nhập bằng Google, không có mật khẩu ở đây


def _too_many() -> HTTPException:
    return HTTPException(429, "Đăng nhập sai quá nhiều lần. Vui lòng thử lại sau.")


async def _login_payload(request: Request) -> LoginIn:
    content_type = request.headers.get("content-type", "")
    try:
        if content_type.startswith("application/json"):
            return LoginIn.model_validate(await request.json())
        form = await request.form()
        return LoginIn.model_validate({"username": form.get("username"), "password": form.get("password")})
    except (ValidationError, ValueError):
        raise HTTPException(422, "Thiếu tên đăng nhập hoặc mật khẩu.") from None


def _token_out(pair: object) -> TokenOut:
    return TokenOut.model_validate(pair, from_attributes=True)


@router.post("/login")
async def login(request: Request, db: Database, settings: AppSettings) -> TokenOut:
    data = await _login_payload(request)
    ip_address = request.client.host if request.client else "unknown"
    if is_login_limited(db, data.username, ip_address):
        raise _too_many()

    user = authenticate(db, data.username, data.password)
    if not admit_login(db, data.username, ip_address):
        db.rollback()
        raise _too_many()
    if user is None:
        record_failure(db, data.username, ip_address)
        audit(db, None, "auth.login_failed", "user", 0, username=data.username, ip=ip_address)
        db.commit()
        raise unauthorized()

    db.refresh(user, with_for_update=True)
    if not user.is_active:
        raise unauthorized()
    pair = issue_tokens(db, user, settings)
    audit(db, user.id, "auth.login", "user", user.id, ip=ip_address)
    db.commit()
    return _token_out(pair)


@router.post("/refresh")
def refresh(data: RefreshIn, db: Database, settings: AppSettings) -> TokenOut:
    try:
        user, pair = rotate_refresh(db, data.refresh_token, settings)
    except RefreshTokenReused as exc:
        audit(db, exc.user_id, "auth.refresh_reused", "user", exc.user_id)
        db.commit()
        raise unauthorized() from None
    except InvalidToken:
        db.rollback()
        raise unauthorized() from None
    audit(db, user.id, "auth.refresh", "user", user.id)
    db.commit()
    return _token_out(pair)


@router.post("/logout", status_code=204)
def logout(data: RefreshIn, db: Database, settings: AppSettings) -> None:
    try:
        user_id = revoke_refresh(db, data.refresh_token, settings)
    except InvalidToken:
        db.rollback()
        raise unauthorized() from None
    if user_id is not None:
        audit(db, user_id, "auth.logout", "user", user_id)
    db.commit()


@router.post("/password")
def change_password(data: PasswordIn, request: Request, user: Annotated[User, Depends(get_current_user)],
                    db: Database, settings: AppSettings) -> TokenOut:
    """Đổi mật khẩu của mình. Các thiết bị khác bị đăng xuất, thiết bị này nhận phiên mới."""
    if uses_google(db, user.id):
        raise HTTPException(409, "Bạn đăng nhập bằng Google, không có mật khẩu ở đây.")
    ip_address = request.client.host if request.client else "unknown"
    # Đếm chung với đăng nhập sai, để không dò được mật khẩu từ một phiên bị lấy cắp.
    if not admit_login(db, user.username, ip_address):
        db.rollback()
        raise _too_many()
    if authenticate(db, user.username, data.current) is None:
        record_failure(db, user.username, ip_address)
        db.commit()
        raise HTTPException(400, "Mật khẩu hiện tại chưa đúng.")
    try:
        validate_password(user.username, data.new)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from None
    user.password_hash = hash_password(data.new)
    revoke_all(db, user.id)
    pair = issue_tokens(db, user, settings)
    audit(db, user.id, "auth.password", "user", user.id, ip=ip_address)
    db.commit()
    return _token_out(pair)


@router.get("/me")
def me(user: Annotated[User, Depends(get_current_user)], db: Database, settings: AppSettings) -> MeOut:
    return MeOut(id=user.id, username=user.username, role=user.role, is_active=user.is_active,
                 can_curate=has_role(user, "contributor") and not only_own(user, settings),
                 google=uses_google(db, user.id))
