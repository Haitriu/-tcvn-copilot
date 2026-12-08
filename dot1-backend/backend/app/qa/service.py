"""Hỏi đáp có trích dẫn trên chỉ mục đang hoạt động."""

from datetime import date

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.ingest.models import Chunk
from app.llm.base import get_provider
from app.qa.answer import Answer, answer_question
from app.qa.verifier import Passage
from app.retrieval.embed import get_embedder
from app.retrieval.hybrid import Retriever
from app.retrieval.index import active_index


def get_retriever(db: Session, settings: Settings) -> Retriever | None:
    """Dựng Retriever từ chỉ mục đang hoạt động (ma trận nhỏ, tải .npy nhanh nên dựng theo từng yêu cầu)."""
    version = active_index(db)
    return None if version is None else Retriever(db, version, get_embedder(version.embedder))


def ask(db: Session, settings: Settings, question: str, at_date: date | None = None, k: int = 5) -> tuple[Answer, list[dict]]:
    retriever = get_retriever(db, settings)
    if retriever is None:
        return Answer("Chưa có chỉ mục nào đang hoạt động. Hãy nạp văn bản và chạy re-index."), []
    hits = retriever.search(question, k=k, at_date=at_date)
    chunks = {c.id: c for c in db.query(Chunk).filter(Chunk.id.in_([h.chunk_id for h in hits]))}
    passages = [Passage(h.chunk_id, chunks[h.chunk_id].text, chunks[h.chunk_id].label) for h in hits]
    answer = answer_question(get_provider(settings), question, passages, model=settings.llm_model_judge)
    sources = [{"chunk_id": p.chunk_id, "label": p.label, "text": p.text} for p in passages]
    return answer, sources
