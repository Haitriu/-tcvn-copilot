"""Xây và nạp chỉ mục truy xuất theo phiên bản (champion/challenger ở T8)."""

import json
from pathlib import Path

import numpy as np
from sqlalchemy import Select, and_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.documents.models import Dataset, DatasetFile, DatasetVersion
from app.ingest.models import Chunk, SourceDocument
from app.jobs.registry import job_handler
from app.retrieval.embed import Embedder, get_embedder
from app.retrieval.models import IndexVersion

BATCH = 512


def public_corpus_chunks() -> Select[tuple[int, str, int]]:
    return (
        select(Chunk.id, Chunk.text, Chunk.source_document_id)
        .join(SourceDocument, SourceDocument.id == Chunk.source_document_id)
        .join(DatasetVersion, DatasetVersion.id == SourceDocument.dataset_version_id)
        .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
        .join(DatasetFile, and_(DatasetFile.dataset_version_id == SourceDocument.dataset_version_id,
                                DatasetFile.stored_file_id == SourceDocument.stored_file_id))
        .where(Dataset.kind == "legal_corpus", DatasetFile.confidential.is_(False))
    )


def build_index(db: Session, embedder: Embedder, *, root: Path | None = None) -> IndexVersion:
    version = IndexVersion(embedder=embedder.name, n_chunks=0, path="", status="ready")
    write_index(db, version, public_corpus_chunks(), embedder, root or get_settings().data_dir / "index")
    return version


def write_index(db: Session, version: IndexVersion, corpus: Select, embedder: Embedder, root: Path) -> None:
    """Ghi vector và danh sách đoạn của `corpus` vào thư mục riêng của `version`."""
    chunks = db.execute(corpus.order_by(Chunk.id)).all()
    ids = [c.id for c in chunks]
    # Tên văn bản đi kèm từng đoạn, vì khoản thường không nhắc lại mình thuộc luật nào.
    titles = dict(db.execute(select(SourceDocument.id, SourceDocument.title)).all())
    texts = [f"{titles.get(c.source_document_id) or ''}\n{c.text}" for c in chunks]
    parts = [embedder.embed(texts[i:i + BATCH]) for i in range(0, len(texts), BATCH)]
    matrix = np.vstack(parts) if parts else np.zeros((0, embedder.dim), dtype=np.float32)
    version.n_chunks = len(ids)
    db.add(version)
    db.flush()
    directory = root / str(version.id)
    directory.mkdir(parents=True, exist_ok=True)
    np.save(directory / "vectors.npy", matrix)
    (directory / "ids.json").write_text(json.dumps(ids))
    version.path = str(directory)
    db.flush()


def load_index(version: IndexVersion) -> tuple[np.ndarray, list[int]]:
    directory = Path(version.path)
    return np.load(directory / "vectors.npy"), json.loads((directory / "ids.json").read_text())


def promote_index(db: Session, version_id: int) -> None:
    db.execute(update(IndexVersion).where(IndexVersion.status == "active").values(status="archived"))
    db.execute(update(IndexVersion).where(IndexVersion.id == version_id).values(status="active"))


def active_index(db: Session) -> IndexVersion | None:
    return db.scalar(select(IndexVersion).where(IndexVersion.status == "active").order_by(IndexVersion.id.desc()))


@job_handler("reindex")
def _reindex(db: Session, payload: dict) -> dict:
    version = build_index(db, get_embedder(payload.get("embedder") or get_settings().embedder))
    db.commit()
    return {"index_version_id": version.id, "n_chunks": version.n_chunks}
