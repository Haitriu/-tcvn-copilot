from hashlib import sha256
from typing import Any, BinaryIO

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.documents.models import AuditLog, Dataset, DatasetVersion, StoredFile
from app.documents.storage import FileStorage, LocalFileStorage

UPLOAD_BLOCK_SIZE = 1024 * 1024
CORPUS = "Kho văn bản"


class UploadTooLarge(ValueError):
    pass


def audit(db: Session, user_id: int | None, action: str, entity: str, entity_id: int, **detail: Any) -> AuditLog:
    entry = AuditLog(user_id=user_id, action=action, entity=entity, entity_id=entity_id, detail=detail)
    db.add(entry)
    db.flush()
    return entry


def _clean_name(original_name: str) -> str:
    basename = original_name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(char for char in basename if char.isprintable()).strip()
    return name if name not in ("", ".", "..") else "tep"


def save_upload(
    db: Session,
    fileobj: BinaryIO,
    original_name: str,
    content_type: str | None,
    *,
    storage: FileStorage | None = None,
) -> StoredFile:
    """Ghi tệp theo SHA-256 và thêm metadata vào giao dịch hiện tại."""
    settings = get_settings()
    storage = storage if storage is not None else LocalFileStorage(settings.upload_dir)
    limit = settings.max_upload_mb * UPLOAD_BLOCK_SIZE
    checksum = sha256()
    size = 0

    with storage.stage() as (stream, publish):
        while block := fileobj.read(UPLOAD_BLOCK_SIZE):
            size += len(block)
            if size > limit:
                raise UploadTooLarge(f"Tệp vượt quá giới hạn {settings.max_upload_mb} MB")
            checksum.update(block)
            stream.write(block)

        digest = checksum.hexdigest()
        destination = settings.upload_dir / digest[:2] / digest
        stored_file = StoredFile(
            sha256=digest,
            original_name=_clean_name(original_name),
            size=size,
            content_type=content_type,
            path=str(destination),
        )
        try:
            with db.begin_nested():
                db.add(stored_file)
                db.flush()
                publish(destination)
        except IntegrityError:
            existing = db.scalar(select(StoredFile).where(StoredFile.sha256 == digest))
            if existing is None:
                raise
            return existing
        return stored_file


def new_version(db: Session, dataset_id: int, user_id: int, note: str | None) -> DatasetVersion:
    # Khoá hàng dataset trước khi đọc số phiên bản gần nhất.
    lock = db.execute(update(Dataset).where(Dataset.id == dataset_id).values(name=Dataset.name))
    if lock.rowcount != 1:
        raise LookupError(f"Không tìm thấy bộ dữ liệu {dataset_id}")

    latest = db.scalar(select(func.max(DatasetVersion.version)).where(DatasetVersion.dataset_id == dataset_id))
    version = DatasetVersion(dataset_id=dataset_id, version=(latest or 0) + 1, created_by=user_id, note=note)
    db.add(version)
    db.flush()
    return version


def draft_version(db: Session, name: str, kind: str, user_id: int) -> DatasetVersion:
    """Phiên bản nháp mới nhất của bộ dữ liệu; tạo bộ dữ liệu hoặc phiên bản nếu chưa có."""
    dataset = db.scalar(select(Dataset).where(Dataset.name == name))
    if dataset is None:
        dataset = Dataset(name=name, kind=kind, created_by=user_id)
        db.add(dataset)
        db.flush()
    latest = db.scalar(select(DatasetVersion).where(DatasetVersion.dataset_id == dataset.id, DatasetVersion.status == "draft")
                       .order_by(DatasetVersion.version.desc()))
    return latest or new_version(db, dataset.id, user_id, None)
