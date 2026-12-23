"""Giới hạn dung lượng lưu của từng người khi hệ thống mở đăng ký, để một người không làm đầy ổ đĩa của mọi người."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.documents.models import AuditLog, StoredFile

MB = 1024 * 1024


def used_bytes(db: Session, user_id: int, settings: Settings) -> int:
    """Mọi tệp của các dự án bản vẽ (gồm cả kết quả đã tính) cộng với hồ sơ đã đưa đi rà soát."""
    from app.drawing.index import DrawingProject

    root = settings.data_dir / "drawing"
    drawings = sum(
        path.stat().st_size
        for key in db.scalars(select(DrawingProject.id).where(DrawingProject.owner_id == user_id))
        for path in (root / key).rglob("*") if path.is_file()
    )
    sent = select(AuditLog.entity_id).where(AuditLog.user_id == user_id, AuditLog.action == "review.create")
    return drawings + sum(db.scalars(select(StoredFile.size).where(StoredFile.id.in_(sent))))


def check_quota(db: Session, user_id: int, settings: Settings) -> None:
    if used_bytes(db, user_id, settings) >= settings.user_storage_mb * MB:
        raise HTTPException(413, f"Bạn đã dùng hết {settings.user_storage_mb} MB dung lượng lưu. Hãy liên hệ quản trị viên.")
