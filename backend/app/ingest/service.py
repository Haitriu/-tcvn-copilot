"""Nạp tệp đã upload thành SourceDocument + Chunk; đăng ký job `ingest_document`."""

from functools import partial
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.documents.models import Dataset, DatasetVersion, StoredFile
from app.ingest import ocr
from app.ingest.chunker import parse
from app.ingest.extract import extract, put_tables
from app.ingest.models import Chunk, SourceDocument
from app.jobs.registry import job_handler


def ingest_file(
    db: Session, stored_file: StoredFile, dataset_version_id: int | None, overrides: dict[str, Any] | None = None,
    scan: dict[str, Any] | None = None,
) -> SourceDocument:
    """`scan` là phần chỉnh cho bản quét của kho pháp luật: khoảng trang, chỗ đọc sai, từ đọc sai và bảng chép lại."""
    # Chỉ đọc bản quét của kho pháp luật. Số liệu trong hồ sơ rà soát không được lấy từ chữ nhận dạng.
    kind = db.scalar(select(Dataset.kind).join(DatasetVersion, DatasetVersion.dataset_id == Dataset.id)
                     .where(DatasetVersion.id == dataset_version_id))
    scans = ocr.read_pages if kind == "legal_corpus" and ocr.available() else None
    scan = scan or {}
    if scans and scan:
        options = {"notes": scan.get("footnotes"), "whole": scan.get("whole_pages")}
        reader = partial(scans, **{k: v for k, v in options.items() if v})
        scans = ocr.corrected(ocr.within(reader, scan.get("first_page", 1), scan.get("last_page")),
                              scan.get("misreads", []), scan.get("words"))
    raw = extract(Path(stored_file.path), stored_file.content_type, scans)
    put_tables(raw, scan.get("tables", []))
    parsed = parse(raw, overrides)
    # Nạp lại cùng tệp trong cùng phiên bản dữ liệu thì thay thế, không nhân đôi.
    # Một tệp gồm nhiều quy chuẩn thì mỗi phần là một văn bản, chỉ thay đúng phần đang nạp.
    same = [SourceDocument.stored_file_id == stored_file.id, SourceDocument.dataset_version_id == dataset_version_id]
    if "first_page" in scan:
        same.append(SourceDocument.doc_number == parsed.doc_number)
    old = db.scalars(select(SourceDocument).where(*same)).all()
    for doc in old:
        db.execute(delete(Chunk).where(Chunk.source_document_id == doc.id))
        db.delete(doc)
    db.flush()
    source = SourceDocument(
        stored_file_id=stored_file.id, dataset_version_id=dataset_version_id, doc_type=parsed.doc_type,
        doc_number=parsed.doc_number, title=parsed.title, needs_ocr=raw.needs_ocr, page_count=raw.page_count,
        full_text=parsed.full_text,
    )
    db.add(source)
    db.flush()
    db.add_all(
        Chunk(source_document_id=source.id, seq=c.seq, label=c.label[:255], path=c.path, kind=c.kind, text=c.text,
              table_markdown=c.table_markdown, page_from=c.page_from, page_to=c.page_to,
              char_start=c.char_start, char_end=c.char_end)
        for c in parsed.chunks
    )
    db.flush()
    return source


@job_handler("ingest_document")
def _handle(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    stored = db.get(StoredFile, payload["stored_file_id"])
    if stored is None:
        raise LookupError(f"Không có tệp {payload['stored_file_id']}")
    source = ingest_file(db, stored, payload.get("dataset_version_id"), payload.get("overrides"))
    db.commit()
    count = db.scalar(select(Chunk).where(Chunk.source_document_id == source.id).with_only_columns(Chunk.id).limit(1))
    return {"source_document_id": source.id, "doc_number": source.doc_number, "needs_ocr": source.needs_ocr,
            "warnings": [] if source.doc_number else ["Không đọc được số hiệu của văn bản. Hãy nạp lại tệp và ghi số hiệu."],
            "has_chunks": count is not None}
