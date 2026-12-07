import pytest
from app.auth.models import User
from app.documents.models import AuditLog, Dataset
from app.documents.service import audit, new_version
from sqlalchemy import select
from sqlalchemy.orm import Session


def _create_user(db: Session, username: str = "editor") -> User:
    user = User(username=username, password_hash="hash", role="contributor")
    db.add(user)
    db.flush()
    return user


def test_new_version_increments_sequentially_per_dataset(db: Session) -> None:
    user = _create_user(db)
    dataset_a = Dataset(name="TCVN A", kind="legal_corpus", created_by=user.id)
    dataset_b = Dataset(name="TCVN B", kind="golden_set", created_by=user.id)
    db.add_all((dataset_a, dataset_b))
    db.flush()

    v1_a = new_version(db, dataset_a.id, user.id, "Lần 1")
    v2_a = new_version(db, dataset_a.id, user.id, "Lần 2")
    v3_a = new_version(db, dataset_a.id, user.id, None)

    v1_b = new_version(db, dataset_b.id, user.id, "Khởi tạo B")
    v2_b = new_version(db, dataset_b.id, user.id, "Cập nhật B")

    assert [v1_a.version, v2_a.version, v3_a.version] == [1, 2, 3]
    assert [v1_b.version, v2_b.version] == [1, 2]
    assert v1_a.dataset_id == dataset_a.id
    assert v1_b.dataset_id == dataset_b.id
    assert v2_a.note == "Lần 2"
    assert v3_a.note is None


def test_new_version_missing_dataset_raises_lookup_error(db: Session) -> None:
    user = _create_user(db)
    with pytest.raises(LookupError):
        new_version(db, 999_999, user.id, "Không tồn tại")


def test_audit_persists_json_detail(db: Session) -> None:
    user = _create_user(db)
    entry = audit(
        db,
        user.id,
        "upload",
        "dataset_version",
        42,
        filename="tcvn.pdf",
        count=3,
        tags=["a", "b"],
        nested={"ok": True},
    )
    anonymous_entry = audit(db, None, "cleanup", "stored_file", 7)
    db.commit()

    db.expire_all()
    loaded = db.scalar(select(AuditLog).where(AuditLog.id == entry.id))
    loaded_anon = db.scalar(select(AuditLog).where(AuditLog.id == anonymous_entry.id))

    assert loaded is not None
    assert loaded.user_id == user.id
    assert loaded.action == "upload"
    assert loaded.entity == "dataset_version"
    assert loaded.entity_id == 42
    assert loaded.detail == {
        "filename": "tcvn.pdf",
        "count": 3,
        "tags": ["a", "b"],
        "nested": {"ok": True},
    }

    assert loaded_anon is not None
    assert loaded_anon.user_id is None
    assert loaded_anon.detail == {}
