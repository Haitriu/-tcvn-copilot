"""Tra cứu hiệu lực văn bản. Nguồn sự thật duy nhất — LLM không quyết định hiệu lực."""

import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.validity.models import Alias, LegalDoc, Relation
from app.validity.refs import RefMention, extract_refs, normalize_ref

Severity = Literal["ok", "warning", "error"]
Status = Literal["in_force", "partially_amended", "expired", "not_yet_effective", "unknown", "not_found"]
_RANK = {"ok": 0, "warning": 1, "error": 2}
MAX_CHAIN = 50


@dataclass
class Resolution:
    mention_key: str
    found: bool
    doc: LegalDoc | None = None
    status_at_date: Status = "not_found"
    replaced_by_chain: list[str] = field(default_factory=list)
    current_doc_key: str | None = None
    amended_by: list[str] = field(default_factory=list)
    severity: Severity = "warning"
    message: str = ""


def _alias_key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split()).casefold()


def _find(db: Session, key: str) -> LegalDoc | None:
    doc = db.scalar(select(LegalDoc).where(LegalDoc.key == key))
    if doc is None:
        doc = db.scalar(select(LegalDoc).join(Alias, Alias.doc_id == LegalDoc.id).where(Alias.alias == _alias_key(key)))
    return doc


def _own_status(doc: LegalDoc, at: date) -> Status:
    if doc.effective_date and at < doc.effective_date:
        return "not_yet_effective"
    if doc.expired_date and at >= doc.expired_date:
        return "expired"
    if doc.status in ("expired", "not_yet_effective") and not (doc.effective_date or doc.expired_date):
        return doc.status  # type: ignore[return-value]
    return "in_force" if doc.status == "unknown" and doc.effective_date else doc.status  # type: ignore[return-value]


def _inbound(db: Session, doc: LegalDoc, kinds: tuple[str, ...], at: date) -> list[tuple[Relation, LegalDoc]]:
    rows = db.execute(
        select(Relation, LegalDoc)
        .join(LegalDoc, LegalDoc.id == Relation.from_doc_id)
        .where(Relation.to_doc_id == doc.id, Relation.relation.in_(kinds))
        .order_by(Relation.effective_date, Relation.id)
    ).all()
    # Quan hệ không có ngày hiệu lực được coi là đã hiệu lực (dữ liệu nhập tay thường thiếu).
    return [(r, d) for r, d in rows if r.effective_date is None or r.effective_date <= at]


def _replacement_chain(db: Session, doc: LegalDoc, at: date) -> list[LegalDoc]:
    chain: list[LegalDoc] = []
    seen = {doc.id}
    current = doc
    while len(chain) < MAX_CHAIN:
        successors = [d for _, d in _inbound(db, current, ("replaces", "repeals"), at) if d.id not in seen]
        if not successors:
            break
        current = successors[-1]
        seen.add(current.id)
        chain.append(current)
    return chain


def _versions_of(db: Session, key: str) -> list[LegalDoc]:
    """TCVN không năm: mọi phiên bản cùng số (`TCVN 4054` → `TCVN 4054:1998`, `TCVN 4054:2005`)."""
    return list(db.scalars(select(LegalDoc).where(LegalDoc.key.like(f"{key}:%")).order_by(LegalDoc.key)))


def resolve(db: Session, ref: str, at_date: date, *, ambiguous: bool = False) -> Resolution:
    key = normalize_ref(ref)
    doc = _find(db, key)
    note = ""
    if doc is None and ambiguous:
        versions = _versions_of(db, key)
        in_force = [v for v in versions if _own_status(v, at_date) in ("in_force", "partially_amended")]
        if in_force:
            doc = in_force[-1]
            note = f"Tham chiếu '{key}' không ghi năm; đang áp dụng bản {doc.key}. "
        elif versions:
            doc = versions[-1]
            note = f"Tham chiếu '{key}' không ghi năm. "
    if doc is None:
        return Resolution(key, False, message=f"Không tìm thấy '{key}' trong cơ sở dữ liệu hiệu lực; cần kiểm tra thủ công.")

    status = _own_status(doc, at_date)
    chain = _replacement_chain(db, doc, at_date)
    amenders = [d.key for _, d in _inbound(db, doc, ("amends",), at_date)]
    res = Resolution(key, True, doc, status, [d.key for d in chain], (chain[-1].key if chain else doc.key), amenders)

    if chain or status == "expired":
        res.status_at_date, res.severity = "expired", "error"
        res.message = note + (
            f"{doc.key} đã hết hiệu lực/được thay thế; văn bản hiện hành: {res.current_doc_key}."
            if chain
            else f"{doc.key} đã hết hiệu lực và chưa có văn bản thay thế trong cơ sở dữ liệu."
        )
    elif status == "not_yet_effective":
        res.severity = "warning"
        res.message = note + f"{doc.key} chưa có hiệu lực tại ngày {at_date.isoformat()}."
    elif amenders or status == "partially_amended":
        res.status_at_date, res.severity = "partially_amended", "warning"
        res.message = note + f"{doc.key} đang hiệu lực nhưng đã được sửa đổi/bổ sung bởi: {', '.join(amenders) or 'văn bản khác'}."
    elif status == "unknown":
        res.severity = "warning"
        res.message = note + f"Chưa xác định được hiệu lực của {doc.key}."
    else:
        res.severity = "warning" if note else "ok"
        res.message = (note + f"{doc.key} đang có hiệu lực.").strip()
    return res


def replaces(db: Session, doc: LegalDoc) -> set[str]:
    """Các văn bản mà `doc` thay thế, kể cả khi việc thay thế chưa tới ngày."""
    return set(db.scalars(select(LegalDoc.key).join(Relation, Relation.to_doc_id == LegalDoc.id)
                          .where(Relation.from_doc_id == doc.id, Relation.relation == "replaces")))


def upcoming(db: Session, ref: str, at_date: date) -> str | None:
    """Lời nhắc khi văn bản đang dùng sẽ bị thay thế; văn bản mới đã ban hành nhưng chưa tới ngày áp dụng."""
    doc = _find(db, normalize_ref(ref))
    if doc is None or _replacement_chain(db, doc, at_date):
        return None
    row = db.execute(select(Relation.effective_date, LegalDoc.key).join(LegalDoc, LegalDoc.id == Relation.from_doc_id)
                     .where(Relation.to_doc_id == doc.id, Relation.relation == "replaces", Relation.effective_date > at_date)
                     .order_by(Relation.effective_date, Relation.id)).first()
    return row and (f"Từ ngày {row.effective_date:%d/%m/%Y}, {doc.key} được thay bằng {row.key}. "
                    "Chọn ngày áp dụng từ ngày đó để tra văn bản mới.")


def check_text(db: Session, text: str, at_date: date) -> list[Resolution]:
    seen: dict[str, Resolution] = {}
    for mention in extract_refs(text):
        if mention.key not in seen:
            seen[mention.key] = _resolve_mention(db, mention, at_date)
    return list(seen.values())


def _resolve_mention(db: Session, mention: RefMention, at_date: date) -> Resolution:
    return resolve(db, mention.key, at_date, ambiguous=mention.ambiguous)


def worst(resolutions: list[Resolution]) -> Severity:
    return max((r.severity for r in resolutions), key=_RANK.__getitem__, default="ok")
