from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from app.core.config import Settings
from app.documents.models import StoredFile
from app.documents.service import UPLOAD_BLOCK_SIZE, UploadTooLarge, save_upload
from app.documents.storage import FakeFileStorage, LocalFileStorage
from sqlalchemy import func, select
from sqlalchemy.orm import Session


def test_upload_empty_file_local_and_fake(settings: Settings, db: Session) -> None:
    digest = sha256(b"").hexdigest()
    expected_path = settings.upload_dir / digest[:2] / digest

    stored_local = save_upload(
        db,
        BytesIO(b""),
        "empty.txt",
        "text/plain",
        storage=LocalFileStorage(settings.upload_dir),
    )
    assert stored_local.size == 0
    assert stored_local.sha256 == digest
    assert Path(stored_local.path) == expected_path
    assert expected_path.read_bytes() == b""
    assert list(settings.upload_dir.glob(".upload-*")) == []

    # Dùng nội dung khác (1 byte) để kiểm tra FakeFileStorage không ghi ra đĩa.
    fake_storage = FakeFileStorage()
    fake_content = b"a"
    fake_digest = sha256(fake_content).hexdigest()
    fake_expected_path = settings.upload_dir / fake_digest[:2] / fake_digest
    stored_fake = save_upload(
        db,
        BytesIO(fake_content),
        "one_byte.txt",
        "application/octet-stream",
        storage=fake_storage,
    )
    assert stored_fake.size == 1
    assert stored_fake.sha256 == fake_digest
    assert Path(stored_fake.path) == fake_expected_path
    assert fake_storage.files == {fake_expected_path: fake_content}
    assert not fake_expected_path.exists()


def test_upload_at_exact_limit_succeeds(settings: Settings, db: Session) -> None:
    limit = settings.max_upload_mb * UPLOAD_BLOCK_SIZE
    content = b"b" * limit
    digest = sha256(content).hexdigest()
    expected_path = settings.upload_dir / digest[:2] / digest

    stored = save_upload(db, BytesIO(content), "exact.bin", None)
    assert stored.size == limit
    assert stored.sha256 == digest
    assert Path(stored.path) == expected_path
    assert expected_path.read_bytes() == content
    assert list(settings.upload_dir.glob(".upload-*")) == []


def test_upload_over_limit_by_one_byte_fails_and_cleans_temp(
    settings: Settings, db: Session
) -> None:
    limit = settings.max_upload_mb * UPLOAD_BLOCK_SIZE
    content = b"c" * (limit + 1)

    with pytest.raises(UploadTooLarge):
        save_upload(db, BytesIO(content), "too_big.bin", "application/octet-stream")

    assert list(settings.upload_dir.glob(".upload-*")) == []
    assert list(settings.upload_dir.iterdir()) == []
    assert db.scalar(select(func.count()).select_from(StoredFile)) == 0

    fake_storage = FakeFileStorage()
    with pytest.raises(UploadTooLarge):
        save_upload(db, BytesIO(content), "too_big.bin", None, storage=fake_storage)
    assert fake_storage.files == {}


@pytest.mark.parametrize("use_fake", [False, True])
def test_upload_deduplicates_same_content(
    use_fake: bool, settings: Settings, db: Session
) -> None:
    content = b"noi dung trung lap"
    digest = sha256(content).hexdigest()
    expected_path = settings.upload_dir / digest[:2] / digest
    storage = FakeFileStorage() if use_fake else LocalFileStorage(settings.upload_dir)

    first = save_upload(db, BytesIO(content), "first.pdf", "application/pdf", storage=storage)
    second = save_upload(db, BytesIO(content), "second.pdf", "application/pdf", storage=storage)

    assert first.id == second.id
    assert first.sha256 == digest
    assert Path(first.path) == expected_path
    assert db.scalar(select(func.count()).select_from(StoredFile)) == 1

    if isinstance(storage, FakeFileStorage):
        assert len(storage.files) == 1
        assert storage.files[expected_path] == content
    else:
        published_files = [p for p in settings.upload_dir.rglob("*") if p.is_file()]
        assert published_files == [expected_path]
        assert expected_path.read_bytes() == content
        assert list(settings.upload_dir.glob(".upload-*")) == []


@pytest.mark.parametrize(
    ("raw_name", "expected_name"),
    [
        ("../../etc/passwd", "passwd"),
        ("..\\..\\x", "x"),
        ("\x00\x01\n\r\t\x1b", "tep"),
        ("", "tep"),
        ("   ", "tep"),
        ("..", "tep"),
        (".", "tep"),
    ],
)
def test_upload_sanitizes_malicious_filenames(
    raw_name: str, expected_name: str, settings: Settings, db: Session
) -> None:
    content = f"payload-{raw_name!r}".encode()
    digest = sha256(content).hexdigest()
    expected_path = settings.upload_dir / digest[:2] / digest

    stored = save_upload(db, BytesIO(content), raw_name, "text/plain")

    assert stored.original_name == expected_name
    stored_path = Path(stored.path)
    assert stored_path == expected_path
    assert stored_path.resolve().is_relative_to(settings.upload_dir.resolve())
    assert stored_path.read_bytes() == content
