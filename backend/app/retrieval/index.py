"""Xây và nạp chỉ mục truy xuất theo phiên bản (champion/challenger ở T8)."""

import json
from pathlib import Path

import numpy as np
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.ingest.models import Chunk
from app.jobs.registry import job_handler
from app.retrieval.embed import Embedder, get_embedder
from app.retrieval.models import IndexVersion

BATCH = 64


def build_index(db: Session, embedder: Embedder, *, root: Path | None = None) -> IndexVersion:
    chunks = db.execute(select(Chunk.id, Chunk.text).order_by(Chunk.id)).all()
    ids = [c.id for c in chunks]
    parts = [embedder.embed([c.text for c in chunks[i:i + BATCH]]) for i in range(0, len(chunks), BATCH)]
    matrix = np.vstack(parts) if parts else np.zeros((0, embedder.dim), dtype=np.float32)
    version = IndexVersion(embedder=embedder.name, n_chunks=len(ids), path="", status="ready")
    db.add(version)
    db.flush()
    directory = (root or get_settings().data_dir / "index") / str(version.id)
    directory.mkdir(parents=True, exist_ok=True)
    np.save(directory / "vectors.npy", matrix)
    (directory / "ids.json").write_text(json.dumps(ids))
    version.path = str(directory)
    db.flush()
    return version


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
