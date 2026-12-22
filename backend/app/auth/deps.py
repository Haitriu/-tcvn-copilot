from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth.models import User
from app.auth.security import InvalidToken, access_user
from app.core.config import Settings, get_settings
from app.core.db import get_db

_bearer = HTTPBearer(auto_error=False)
_role_rank = {"viewer": 0, "contributor": 1, "admin": 2}


def unauthorized() -> HTTPException:
    return HTTPException(401, "Thông tin xác thực không hợp lệ.", headers={"WWW-Authenticate": "Bearer"})


def forbidden() -> HTTPException:
    return HTTPException(403, "Bạn không có quyền thực hiện thao tác này.")


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    if credentials is None:
        raise unauthorized()
    try:
        return access_user(db, credentials.credentials, settings)
    except InvalidToken:
        raise unauthorized() from None


def has_role(user: User, role: str) -> bool:
    return _role_rank.get(user.role, -1) >= _role_rank[role]


def require_role(*roles: str) -> Callable[..., User]:
    if not roles or any(role not in _role_rank for role in roles):
        raise ValueError("Cần chỉ định vai trò hợp lệ.")
    minimum_rank = min(_role_rank[role] for role in roles)

    def check(user: Annotated[User, Depends(get_current_user)]) -> User:
        if _role_rank.get(user.role, -1) < minimum_rank:
            raise forbidden()
        return user

    return check
