"""Hỏi đáp có trích dẫn trên chỉ mục đang hoạt động."""

from datetime import date

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.ingest.models import Chunk, SourceDocument
from app.ingest.ocr import SCAN_NOTE
from app.llm.base import FakeLLM, LLMUnavailable
from app.llm.personal import provider_for
from app.qa.answer import Answer, answer_question
from app.qa.verifier import Passage
from app.retrieval.embed import embedder_of_index
from app.retrieval.hybrid import Retriever
from app.retrieval.index import active_index
from app.validity.service import resolve, upcoming

NO_MODEL = "Chưa nối mô hình ngôn ngữ nên hệ thống không tự viết câu trả lời. Các điều khoản gần nhất với câu hỏi ở bên dưới."

# Đo ngày 26/12/2026: 5 trong 164 câu mẫu trong phạm vi kho bị nhắc nhầm; 14 trong 20 câu ngoài phạm vi được nhắc.
# Vì nhầm cả hai chiều nên chỉ dùng để nhắc, không dùng để giấu nguồn.
MIN_COVERAGE = 0.25
OFF_TOPIC = "Kho văn bản có thể không có quy định về câu hỏi này. Các đoạn bên dưới chỉ trùng vài từ, hãy đọc kỹ trước khi dùng."


def get_retriever(db: Session, settings: Settings) -> Retriever | None:
    """Dựng Retriever từ chỉ mục đang hoạt động (ma trận nhỏ, tải .npy nhanh nên dựng theo từng yêu cầu)."""
    version = active_index(db)
    return None if version is None else Retriever(db, version, embedder_of_index(version.embedder))


def ask(db: Session, settings: Settings, question: str, at_date: date | None = None, k: int = 5,
        user_id: int | None = None) -> tuple[Answer, list[dict]]:
    retriever = get_retriever(db, settings)
    if retriever is None:
        return Answer("Chưa có chỉ mục nào đang hoạt động. Hãy nạp văn bản và chạy re-index."), []
    hits = retriever.search(question, k=k, at_date=at_date)
    chunks = {c.id: c for c in db.query(Chunk).filter(Chunk.id.in_([h.chunk_id for h in hits]))}
    passages = [Passage(h.chunk_id, chunks[h.chunk_id].text, chunks[h.chunk_id].label) for h in hits]
    llm = provider_for(settings, user_id, db)
    no_model = isinstance(llm, FakeLLM)
    try:
        answer = answer_question(llm, question, passages, model=settings.llm_model_judge)
    except LLMUnavailable as exc:
        answer = Answer(f"{exc} Các điều khoản gần nhất với câu hỏi ở bên dưới.")
    documents = db.query(SourceDocument).filter(
        SourceDocument.id.in_({c.source_document_id for c in chunks.values()})).all()
    numbers = {d.id: d.doc_number for d in documents}
    scanned = {d.id for d in documents if d.needs_ocr}
    # Văn bản đã bị sửa đổi hoặc chưa rõ hiệu lực vẫn được trích, nhưng người đọc phải thấy điều đó.
    checks = {i: resolve(db, n, at_date or date.today()) for i, n in numbers.items() if n}
    coming = {i: upcoming(db, n, at_date or date.today()) for i, n in numbers.items() if n}
    sources = []
    for p in passages:
        document = chunks[p.chunk_id].source_document_id
        check = checks.get(document)
        sources.append({"chunk_id": p.chunk_id, "label": p.label, "text": p.text, "doc_number": numbers.get(document),
                        "note": " ".join(filter(None, (
                            check.message if check and check.severity != "ok" else None,
                            coming.get(document),
                            f"{SCAN_NOTE} Trang {chunks[p.chunk_id].page_from}." if document in scanned else None))) or None})
    if no_model and sources and not answer.grounded:
        answer.answer = OFF_TOPIC if retriever.coverage(question, hits) < MIN_COVERAGE else NO_MODEL
    return answer, sources
