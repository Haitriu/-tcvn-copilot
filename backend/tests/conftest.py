import os
from collections.abc import Iterator
from pathlib import Path

# Đặt trước khi nạp numpy, giống tiến trình đọc PDF: nhiều luồng BLAS giành nhau CPU làm bài đo thời gian sai.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import pytest
from app.core.config import Settings, get_settings
from app.core.db import init_db, make_engine
from sqlalchemy.orm import Session


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'app.db'}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    monkeypatch.setenv("JOB_MAX_ATTEMPTS", "3")
    get_settings.cache_clear()
    try:
        yield get_settings()
    finally:
        get_settings.cache_clear()


@pytest.fixture
def db(settings: Settings) -> Iterator[Session]:
    engine = make_engine(settings.database_url)
    try:
        init_db(engine)
        with Session(engine, expire_on_commit=False) as session:
            yield session
    finally:
        engine.dispose()


def make_user(db: Session, username: str, role: str, password: str = "mat-khau-an-toan-123") -> int:
    """Tạo user trực tiếp trong DB cho test; trả id."""
    from app.auth.models import User
    from app.auth.security import hash_password

    user = User(username=username, password_hash=hash_password(password), role=role)
    db.add(user)
    db.commit()
    return user.id


def login_headers(client: object, username: str, password: str = "mat-khau-an-toan-123") -> dict[str, str]:
    response = client.post("/auth/login", json={"username": username, "password": password})  # type: ignore[attr-defined]
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def corpus_version_id(db: Session, stored_file_id: int, *, confidential: bool = False) -> int:
    """Gắn một tệp vào kho văn bản chuẩn (dataset legal_corpus) như khi nạp qua API; trả dataset_version_id."""
    from app.auth.models import User
    from app.auth.security import hash_password
    from app.documents.models import Dataset, DatasetFile
    from app.documents.service import new_version
    from sqlalchemy import select

    user = db.scalar(select(User).where(User.username == "corpus-seed"))
    if user is None:
        user = User(username="corpus-seed", password_hash=hash_password("mat-khau-an-toan-123"), role="contributor")
        db.add(user)
        db.flush()
    dataset = db.scalar(select(Dataset).where(Dataset.name == "Kho văn bản"))
    if dataset is None:
        dataset = Dataset(name="Kho văn bản", kind="legal_corpus", created_by=user.id)
        db.add(dataset)
        db.flush()
    version = new_version(db, dataset.id, user.id, None)
    db.add(DatasetFile(dataset_version_id=version.id, stored_file_id=stored_file_id, source="test", confidential=confidential))
    db.flush()
    return version.id
