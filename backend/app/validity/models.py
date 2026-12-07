from datetime import date

from sqlalchemy import CheckConstraint, Date, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

STATUSES = ("in_force", "partially_amended", "expired", "not_yet_effective", "unknown")
RELATIONS = ("replaces", "amends", "repeals", "guides")


class LegalDoc(Base):
    __tablename__ = "legal_docs"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(255), unique=True)
    doc_type: Mapped[str] = mapped_column(String(32), default="KHAC")
    number: Mapped[str | None] = mapped_column(String(128))
    year: Mapped[int | None]
    title: Mapped[str | None]
    issuer: Mapped[str | None]
    issued_date: Mapped[date | None] = mapped_column(Date)
    effective_date: Mapped[date | None] = mapped_column(Date)
    expired_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(
        Enum(*STATUSES, name="legal_doc_status", native_enum=False, create_constraint=True), default="unknown"
    )
    source_url: Mapped[str | None]
    note: Mapped[str | None]


class Relation(Base):
    __tablename__ = "legal_relations"
    __table_args__ = (
        UniqueConstraint("from_doc_id", "relation", "to_doc_id"),
        CheckConstraint("from_doc_id != to_doc_id", name="ck_relation_not_self"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    from_doc_id: Mapped[int] = mapped_column(ForeignKey("legal_docs.id"), index=True)
    relation: Mapped[str] = mapped_column(
        Enum(*RELATIONS, name="legal_relation_kind", native_enum=False, create_constraint=True)
    )
    to_doc_id: Mapped[int] = mapped_column(ForeignKey("legal_docs.id"), index=True)
    effective_date: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None]


class Alias(Base):
    __tablename__ = "legal_aliases"

    id: Mapped[int] = mapped_column(primary_key=True)
    alias: Mapped[str] = mapped_column(String(255), unique=True)
    doc_id: Mapped[int] = mapped_column(ForeignKey("legal_docs.id"), index=True)
