"""Đoạn văn của tài liệu kỹ thuật: đọc tệp, chỉ mục riêng và tìm đoạn (CCR-003, phần C).

Kết quả chỉ để người đọc tham khảo. Mô hình ngôn ngữ không nhận các đoạn này, nên câu trả lời của hỏi đáp không đổi.
"""

import logging
from hashlib import file_digest
from pathlib import Path
from textwrap import wrap
from typing import Any, BinaryIO

from sqlalchemy import Select, and_, delete, select, update
from sqlalchemy.orm import Session

from app.auth.models import User
from app.core.config import get_settings
from app.documents.models import DatasetFile, StoredFile
from app.documents.service import audit
from app.ingest.extract import Line, RawDocument, extract
from app.ingest.models import Chunk, SourceDocument
from app.jobs import queue
from app.jobs.registry import job_handler
from app.knowledge.models import KnowledgeIndexVersion, KnowledgeRecord, KnowledgeSource
from app.knowledge.service import LABEL, InvalidSource, SourceInput, reject_duplicate, save_source
from app.retrieval.embed import get_embedder
from app.retrieval.hybrid import Retriever
from app.retrieval.index import write_index

logger = logging.getLogger(__name__)
DOC_JOB, INDEX_JOB = "knowledge_document", "knowledge_reindex"
_TYPES = {".pdf": ("technical_pdf", b"%PDF"), ".docx": ("technical_docx", b"PK")}
PASSAGE_CHARS = 1200
# Cùng mức với kho pháp lý. Chưa đo trên tài liệu kỹ thuật nên chỉ dùng để nhắc, không dùng để giấu đoạn.
MIN_COVERAGE = 0.24
READING = "Đang đọc chữ trong tài liệu."
UNREADABLE = "Không mở được tệp này, có thể tệp hỏng hoặc có mật khẩu. Hãy gỡ nguồn và nạp bản khác."
NO_INDEX = "Chưa có tài liệu kỹ thuật nào được đưa vào tra cứu."
NOTHING = "Không thấy đoạn nào trong tài liệu kỹ thuật có từ của câu hỏi."
WEAK = "Các đoạn kỹ thuật bên dưới chỉ trùng vài từ với câu hỏi, có thể không liên quan."


def add_document(db: Session, user: User, fileobj: BinaryIO, name: str, content_type: str | None,
                 data: SourceInput) -> tuple[KnowledgeSource, int]:
    """Lưu tệp và xếp việc đọc chữ. Trả về nguồn và mã tác vụ."""
    known = _TYPES.get(Path(name).suffix.lower())
    fileobj.seek(0)
    if known is None or not fileobj.read(4).startswith(known[1]):
        raise InvalidSource("Tài liệu chữ phải là tệp PDF hoặc DOCX. Bảng số thì nạp bằng tệp CSV hoặc XLSX.")
    fileobj.seek(0)
    digest = file_digest(fileobj, "sha256").hexdigest()
    if data.sha256 is not None and data.sha256.lower() != digest:
        raise InvalidSource("SHA-256 khai báo không khớp với tệp")
    reject_duplicate(db, digest)
    jobs = []

    def fill(source: KnowledgeSource) -> None:
        jobs.append(queue.enqueue(db, DOC_JOB, {"source_id": source.id, "doc_type": known[0]}, user.id))
        audit(db, user.id, "knowledge.upload", "knowledge_source", source.id, confidential=data.confidential)

    return save_source(db, user, fileobj, name, content_type, data, digest, [READING], fill), jobs[0].id


def split(raw: RawDocument, *, paged: bool) -> list[tuple[str, int, str]]:
    """Các đoạn (nhãn, trang, nguyên văn), không đoạn nào vắt qua hai trang. Bảng số không đưa vào."""
    pages: dict[int, list[str]] = {}
    for item in raw.elements:
        if isinstance(item, Line):
            pages.setdefault(item.page, []).extend(wrap(item.text, PASSAGE_CHARS))
    out = []
    for page, lines in sorted(pages.items()):
        parts = [""]
        for line in lines:
            if parts[-1] and len(parts[-1]) + len(line) >= PASSAGE_CHARS:
                parts.append("")
            parts[-1] += ("\n" if parts[-1] else "") + line
        for number, text in enumerate(parts, start=1):
            # Tệp Word không ghi số trang nên chỉ đánh số đoạn.
            label = f"Đoạn {number}" if not paged else f"Trang {page}" + (f", phần {number}" if len(parts) > 1 else "")
            out.append((label, page, text))
    return out


@job_handler(DOC_JOB)
def read_document(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    source = db.get(KnowledgeSource, payload["source_id"])
    if source is None:
        return {"passages": 0, "warnings": ["Nguồn đã được gỡ trước khi đọc xong."]}
    stored = db.get(StoredFile, source.stored_file_id)
    paged = payload["doc_type"] == "technical_pdf"
    try:
        raw = extract(Path(stored.path), "application/pdf" if paged else "application/vnd.wordprocessingml.document")
    except Exception:  # thư viện đọc tệp ném nhiều loại lỗi; người nạp cần thấy lỗi ngay ở nguồn
        logger.exception("Không đọc được tài liệu kỹ thuật %s", source.id)
        source.warnings = [UNREADABLE]
        db.commit()
        return {"passages": 0, "warnings": source.warnings}
    parts = split(raw, paged=paged)
    tables = sum(not isinstance(item, Line) for item in raw.elements)
    warnings = []
    if not parts:
        warnings.append("Không đọc được chữ nào, có thể là bản quét. Tài liệu này chưa tra cứu được.")
    elif raw.ocr_pages:
        warnings.append(f"{len(raw.ocr_pages)} trên {raw.page_count} trang là ảnh hoặc chữ hỏng nên không tra cứu được.")
    if tables:
        warnings.append(f"{tables} bảng trong tài liệu không đưa vào tra cứu chữ. Cần số liệu thì nạp bảng bằng CSV hoặc XLSX.")
    _drop_text(db, source)
    document = SourceDocument(
        stored_file_id=stored.id, dataset_version_id=source.dataset_version_id, doc_type=payload["doc_type"],
        title=source.title, needs_ocr=raw.needs_ocr, page_count=raw.page_count,
        full_text="\n".join(text for _, _, text in parts))
    db.add(document)
    db.flush()
    start = 0
    for seq, (label, page, text) in enumerate(parts):
        db.add(Chunk(source_document_id=document.id, seq=seq, label=label, path=[label], kind="technical", text=text,
                     page_from=page, page_to=page, char_start=start, char_end=start + len(text)))
        start += len(text) + 1
    source.warnings = warnings
    db.commit()
    return {"passages": len(parts), "warnings": warnings}


def _text_of(source: KnowledgeSource) -> Select[tuple[int]]:
    return select(SourceDocument.id).where(SourceDocument.stored_file_id == source.stored_file_id,
                                           SourceDocument.dataset_version_id == source.dataset_version_id)


def _drop_text(db: Session, source: KnowledgeSource) -> None:
    ids = db.scalars(_text_of(source)).all()
    db.execute(delete(Chunk).where(Chunk.source_document_id.in_(ids)))
    db.execute(delete(SourceDocument).where(SourceDocument.id.in_(ids)))


def passages_of(db: Session, source: KnowledgeSource) -> list[Chunk]:
    return list(db.scalars(select(Chunk).where(Chunk.source_document_id.in_(_text_of(source))).order_by(Chunk.seq)))


def remove_source(db: Session, user: User, source: KnowledgeSource) -> None:
    """Gỡ nguồn khỏi kho kỹ thuật. Tệp gốc vẫn nằm trong kho lưu trữ vì nơi khác có thể đang dùng cùng tệp."""
    _drop_text(db, source)
    db.execute(delete(KnowledgeRecord).where(KnowledgeRecord.source_id == source.id))
    db.execute(delete(DatasetFile).where(DatasetFile.dataset_version_id == source.dataset_version_id,
                                         DatasetFile.stored_file_id == source.stored_file_id))
    audit(db, user.id, "knowledge.remove", "knowledge_source", source.id, sha256=source.sha256)
    db.delete(source)
    db.commit()


def technical_chunks() -> Select[tuple[int, str, int]]:
    """Các đoạn được phép tra cứu. Nguồn mật không bao giờ vào chỉ mục."""
    return (
        select(Chunk.id, Chunk.text, Chunk.source_document_id)
        .join(SourceDocument, SourceDocument.id == Chunk.source_document_id)
        .join(KnowledgeSource, and_(KnowledgeSource.stored_file_id == SourceDocument.stored_file_id,
                                    KnowledgeSource.dataset_version_id == SourceDocument.dataset_version_id))
        .where(KnowledgeSource.confidential.is_(False))
    )


@job_handler(INDEX_JOB)
def build_technical_index(db: Session, _payload: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    # Chưa có câu hỏi mẫu cho kho kỹ thuật để đo mô hình e5-small, nên "auto" ở đây vẫn là tra theo từ.
    embedder = get_embedder("fake" if settings.embedder == "auto" else settings.embedder)
    version = KnowledgeIndexVersion(embedder=embedder.name, n_chunks=0, path="", status="ready")
    write_index(db, version, technical_chunks(), embedder, settings.data_dir / "knowledge-index")
    db.commit()
    return {"index_version_id": version.id, "n_chunks": version.n_chunks}


def promote(db: Session, version: KnowledgeIndexVersion) -> None:
    db.execute(update(KnowledgeIndexVersion).where(KnowledgeIndexVersion.status == "active").values(status="archived"))
    version.status = "active"


def search(db: Session, question: str, k: int = 5) -> tuple[list[dict], str | None]:
    """Các đoạn gần câu hỏi nhất, kèm lời nhắc khi không có hoặc khi chỉ trùng vài từ."""
    version = db.scalar(select(KnowledgeIndexVersion).where(KnowledgeIndexVersion.status == "active")
                        .order_by(KnowledgeIndexVersion.id.desc()))
    if version is None:
        return [], NO_INDEX
    retriever = Retriever(db, version, get_embedder(version.embedder), corpus=technical_chunks)
    hits = retriever.search(question, k=k)
    if not hits:
        return [], NOTHING
    rows = {chunk.id: (chunk, document, source) for chunk, document, source in db.execute(
        select(Chunk, SourceDocument, KnowledgeSource)
        .join(SourceDocument, SourceDocument.id == Chunk.source_document_id)
        .join(KnowledgeSource, and_(KnowledgeSource.stored_file_id == SourceDocument.stored_file_id,
                                    KnowledgeSource.dataset_version_id == SourceDocument.dataset_version_id))
        .where(Chunk.id.in_([hit.chunk_id for hit in hits])))}
    found = []
    for hit in hits:
        chunk, document, source = rows[hit.chunk_id]
        found.append({
            "chunk_id": chunk.id, "source_id": source.id, "title": source.title, "authors": source.authors,
            "year": source.year, "doi": source.doi, "url": source.url, "license": source.license,
            "origin": source.origin, "evidence": source.evidence, "file_sha256": source.sha256,
            "page": chunk.page_from if document.doc_type == "technical_pdf" else None,
            "position": chunk.label, "text": chunk.text, "label": LABEL})
    return found, WEAK if retriever.coverage(question, hits) < MIN_COVERAGE else None
