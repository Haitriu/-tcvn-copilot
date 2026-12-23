"""Tách dữ liệu của từng người khi hệ thống mở đăng ký (`OPEN_SIGNUP=1`).

Chế độ nhóm nội bộ (mặc định) giữ nguyên: mọi người trong nhóm xem được dự án của nhau.
"""

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.auth.deps import forbidden, get_current_user, require_role
from app.auth.models import User
from app.auth.quota import check_quota
from app.core.config import Settings, get_settings
from app.core.db import get_db

Db = Annotated[Session, Depends(get_db)]
Cfg = Annotated[Settings, Depends(get_settings)]


def only_own(user: User, settings: Settings) -> bool:
    return settings.open_signup and user.role != "admin"


def own_data_only(user: Annotated[User, Depends(get_current_user)], settings: Cfg) -> int | None:
    """Mã người dùng khi chỉ được thấy dữ liệu của mình; None là thấy tất cả."""
    return user.id if only_own(user, settings) else None


def own_project(request: Request, owner: Annotated[int | None, Depends(own_data_only)], db: Db, settings: Cfg) -> None:
    """Gắn cho cả router, nên đường dẫn `/projects/{id}` thêm sau này cũng được chặn.

    Báo "không tìm thấy" để không lộ dự án của người khác có tồn tại hay không.
    """
    from app.drawing.index import DrawingProject

    key = request.path_params.get("id")
    if owner is None or key is None:
        return
    project = db.get(DrawingProject, key)
    if project is None or project.owner_id != owner:
        raise HTTPException(404, "Không tìm thấy dự án.")
    if request.method != "GET":
        check_quota(db, owner, settings)


def has_room(owner: Annotated[int | None, Depends(own_data_only)], db: Db, settings: Cfg) -> None:
    """Cho các đường dẫn tạo dữ liệu mới mà chưa có mã dự án."""
    if owner is not None:
        check_quota(db, owner, settings)


def curator(user: Annotated[User, Depends(require_role("contributor"))], settings: Cfg) -> User:
    """Người được sửa kho dùng chung (văn bản, hiệu lực, chỉ mục, kiến thức)."""
    if only_own(user, settings):
        raise forbidden()
    return user


Owner = Annotated[int | None, Depends(own_data_only)]
Curator = Annotated[User, Depends(curator)]
