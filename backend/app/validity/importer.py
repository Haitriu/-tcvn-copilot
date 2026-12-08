"""Nạp văn bản và quan hệ hiệu lực từ CSV (thành viên nạp qua web)."""

import csv
import io
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import BinaryIO, TextIO, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.validity.models import RELATIONS, STATUSES, Alias, LegalDoc, Relation
from app.validity.refs import doc_type_of, normalize_ref
from app.validity.service import _alias_key

MAX_CSV_ROWS = 50_000
MAX_CSV_ERRORS = 100
_REL_VI = {"thay_the": "replaces", "sua_doi": "amends", "bai_bo": "repeals", "huong_dan": "guides"}


class InvalidCSV(ValueError):
    pass


@dataclass
class ImportReport:
    created: int = 0
    updated: int = 0
    errors: list[tuple[int, str]] = field(default_factory=list)
    error_count: int = 0

    def add_error(self, line: int, error: Exception) -> None:
        self.error_count += 1
        if len(self.errors) < MAX_CSV_ERRORS:
            self.errors.append((line, str(error)))


def parse_date(value: str | None) -> date | None:
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Ngày không hợp lệ: '{value}' (dùng YYYY-MM-DD hoặc DD/MM/YYYY)")


def _rows(fileobj: BinaryIO | TextIO) -> Iterator[tuple[int, dict[str, str | None]]]:
    text = (
        io.TextIOWrapper(cast(BinaryIO, fileobj), encoding="utf-8-sig", newline="")
        if isinstance(fileobj.read(0), bytes) else None
    )
    try:
        reader = csv.DictReader(text if text is not None else cast(TextIO, fileobj))
        for line, row in enumerate(reader, start=2):
            if line > MAX_CSV_ROWS + 1:
                raise InvalidCSV(f"Tệp CSV vượt quá giới hạn {MAX_CSV_ROWS} dòng dữ liệu")
            yield line, row
    except UnicodeDecodeError as exc:
        raise InvalidCSV("Tệp CSV phải dùng mã hóa UTF-8") from exc
    except csv.Error as exc:
        raise InvalidCSV("Tệp CSV không hợp lệ hoặc có trường quá dài") from exc
    finally:
        if text is not None:
            text.detach()


def _get_or_create(db: Session, key: str) -> tuple[LegalDoc, bool]:
    doc = db.scalar(select(LegalDoc).where(LegalDoc.key == key))
    if doc is not None:
        return doc, False
    doc = LegalDoc(key=key, doc_type=doc_type_of(key), status="unknown")
    db.add(doc)
    db.flush()
    return doc, True


def import_docs_csv(db: Session, fileobj: BinaryIO | TextIO) -> ImportReport:
    report = ImportReport()
    for line, row in _rows(fileobj):
        try:
            with db.begin_nested():
                key = normalize_ref(row.get("key") or "")
                if not key:
                    raise ValueError("Thiếu cột key")
                status = (row.get("status") or "unknown").strip() or "unknown"
                if status not in STATUSES:
                    raise ValueError(f"status không hợp lệ: {status}")
                doc, created = _get_or_create(db, key)
                doc.doc_type = (row.get("doc_type") or "").strip() or doc_type_of(key)
                doc.title = (row.get("title") or "").strip() or doc.title
                doc.issuer = (row.get("issuer") or "").strip() or doc.issuer
                doc.issued_date = parse_date(row.get("issued_date")) or doc.issued_date
                doc.effective_date = parse_date(row.get("effective_date")) or doc.effective_date
                doc.expired_date = parse_date(row.get("expired_date")) or doc.expired_date
                doc.status = status
                doc.source_url = (row.get("source_url") or "").strip() or doc.source_url
                doc.note = (row.get("note") or "").strip() or doc.note
                tail = key.split(":")[-1][:4] if ":" in key else key.split("/")[1] if key.count("/") >= 2 else ""
                doc.year = int(tail) if tail.isdigit() else doc.year
                for alias in filter(None, (a.strip() for a in (row.get("aliases") or "").split(";"))):
                    existing = db.scalar(select(Alias).where(Alias.alias == _alias_key(alias)))
                    if existing is None:
                        db.add(Alias(alias=_alias_key(alias), doc_id=doc.id))
                    elif existing.doc_id != doc.id:
                        raise ValueError(f"Bí danh '{alias}' đã gán cho văn bản khác")
                db.flush()
            report.created += created
            report.updated += not created
        except Exception as exc:  # noqa: BLE001 — lỗi từng dòng không làm hỏng dòng khác
            report.add_error(line, exc)
    return report


def import_relations_csv(db: Session, fileobj: BinaryIO | TextIO) -> ImportReport:
    report = ImportReport()
    for line, row in _rows(fileobj):
        try:
            with db.begin_nested():
                relation = (row.get("relation") or "").strip().lower()
                relation = _REL_VI.get(relation, relation)
                if relation not in RELATIONS:
                    raise ValueError(f"relation không hợp lệ: '{row.get('relation')}'")
                from_key, to_key = normalize_ref(row.get("from_doc") or ""), normalize_ref(row.get("to_doc") or "")
                if not from_key or not to_key:
                    raise ValueError("Thiếu from_doc hoặc to_doc")
                if from_key == to_key:
                    raise ValueError("Văn bản không thể quan hệ với chính nó")
                src, _ = _get_or_create(db, from_key)
                dst, _ = _get_or_create(db, to_key)
                effective = parse_date(row.get("effective_date"))
                existing = db.scalar(
                    select(Relation).where(
                        Relation.from_doc_id == src.id, Relation.relation == relation, Relation.to_doc_id == dst.id
                    )
                )
                if existing is None:
                    db.add(Relation(from_doc_id=src.id, relation=relation, to_doc_id=dst.id,
                                    effective_date=effective, note=(row.get("note") or "").strip() or None))
                else:
                    existing.effective_date = effective or existing.effective_date
                    existing.note = (row.get("note") or "").strip() or existing.note
                db.flush()
            report.created += existing is None
            report.updated += existing is not None
        except Exception as exc:  # noqa: BLE001
            report.add_error(line, exc)
    return report
