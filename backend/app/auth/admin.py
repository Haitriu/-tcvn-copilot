import secrets
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import forbidden, require_role, unauthorized
from app.auth.models import User, UserIdentity, lock_auth_state
from app.auth.security import hash_password, revoke_all, validate_password
from app.core.db import get_db
from app.documents.service import audit

router = APIRouter(prefix="/admin/users", tags=["admin"])
Role = Literal["admin", "contributor", "viewer"]
Database = Annotated[Session, Depends(get_db)]
Admin = Annotated[User, Depends(require_role("admin"))]


class UserInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: Role
    is_active: bool


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=255)
    password: SecretStr
    role: Role

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("Tên đăng nhập không hợp lệ")
        return value

    def new_user(self) -> User:
        password = self.password.get_secret_value()
        validate_password(self.username, password)
        return User(username=self.username, password_hash=hash_password(password), role=self.role)


class UserPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def check_changes(self) -> Self:
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Cần cung cấp vai trò hoặc trạng thái hoạt động")
        return self


class UsernameTaken(ValueError):
    pass


def uses_google(db: Session, user_id: int) -> bool:
    return db.scalar(select(UserIdentity.user_id).where(UserIdentity.user_id == user_id).limit(1)) is not None


def reset_password(db: Session, user: User, actor_id: int | None) -> str:
    """Đặt mật khẩu tạm và đăng xuất mọi thiết bị. Bên gọi commit và chỉ hiện mật khẩu một lần."""
    password = secrets.token_urlsafe(12)
    user.password_hash = hash_password(password)
    revoke_all(db, user.id)
    audit(db, actor_id, "user.reset_password", "user", user.id)
    return password


def insert_user(db: Session, user: User, actor_id: int | None) -> None:
    """Lưu người dùng trong giao dịch đang giữ khoá quản trị."""
    if db.scalar(select(User.id).where(User.username == user.username)) is not None:
        raise UsernameTaken("Tên đăng nhập đã tồn tại")
    db.add(user)
    db.flush()
    audit(db, actor_id, "user.create", "user", user.id, role=user.role, is_active=user.is_active)


def _lock_and_check_admin(db: Session, actor: User) -> None:
    lock_auth_state(db, "admin")
    # Quyền có thể đã thay đổi trong lúc yêu cầu chờ khoá.
    db.refresh(actor)
    if not actor.is_active:
        raise unauthorized()
    if actor.role != "admin":
        raise forbidden()


@router.post("", status_code=201)
def add_user(data: UserCreate, actor: Admin, db: Database) -> UserInfo:
    try:
        user = data.new_user()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _lock_and_check_admin(db, actor)
    try:
        insert_user(db, user, actor.id)
    except UsernameTaken as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    db.commit()
    return UserInfo.model_validate(user)


@router.patch("/{id}")
def change_user(id: int, data: UserPatch, actor: Admin, db: Database) -> UserInfo:
    _lock_and_check_admin(db, actor)
    user = db.get(User, id)
    if user is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

    if user.id == actor.id and (data.role not in (None, "admin") or data.is_active is False):
        other_admin = select(User.id).where(User.id != actor.id, User.is_active.is_(True), User.role == "admin")
        if db.scalar(other_admin.limit(1)) is None:
            raise HTTPException(status_code=409, detail="Cần duy trì ít nhất một quản trị viên đang hoạt động")

    old_role, old_active = user.role, user.is_active
    if data.role is not None:
        user.role = data.role
    if data.is_active is not None:
        user.is_active = data.is_active
    if (old_active and not user.is_active) or old_role != user.role:
        revoke_all(db, user.id)
    audit(
        db, actor.id, "user.update", "user", user.id,
        previous_role=old_role, previous_is_active=old_active, role=user.role, is_active=user.is_active,
    )
    db.commit()
    return UserInfo.model_validate(user)


@router.post("/{id}/password")
def reset_user_password(id: int, actor: Admin, db: Database) -> dict[str, str]:
    _lock_and_check_admin(db, actor)
    user = db.get(User, id)
    if user is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")
    if uses_google(db, id):
        raise HTTPException(status_code=409, detail="Người này đăng nhập bằng Google, không có mật khẩu ở đây.")
    password = reset_password(db, user, actor.id)
    db.commit()
    return {"password": password}


@router.get("")
def list_users(_actor: Admin, db: Database) -> list[UserInfo]:
    return [UserInfo.model_validate(user) for user in db.scalars(select(User).order_by(User.id))]
