"""API kho kiến thức kỹ thuật (CCR-003, phần A và B). Số liệu tham khảo, không phải căn cứ pháp lý."""

from os import SEEK_END
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.limits import MEBIBYTE
from app.auth.deps import require_role
from app.auth.models import User
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.documents.service import UploadTooLarge
from app.knowledge.models import KnowledgeRecord, KnowledgeSource
from app.knowledge.service import (
    LABEL,
    DuplicateSource,
    InvalidSource,
    SourceInput,
    add_source,
    parse_group_by,
    parse_units,
    visible_to,
)

router = APIRouter(prefix="/knowledge", tags=["knowledge"])
Db = Annotated[Session, Depends(get_db)]
Viewer = Annotated[User, Depends(require_role("viewer"))]
Contributor = Annotated[User, Depends(require_role("contributor"))]
Text = Annotated[str | None, Form()]
MIXED = "Kết quả gồm cả số đo và số mô phỏng. Không gộp hai loại vào một thống kê; xem số dòng của từng loại ở by_evidence."


def _source_out(source: KnowledgeSource, records: int, groups: int) -> dict:
    return {"id": source.id, "title": source.title, "authors": source.authors, "year": source.year, "doi": source.doi,
            "url": source.url, "license": source.license, "sha256": source.sha256, "origin": source.origin,
            "evidence": source.evidence, "confidential": source.confidential, "label": LABEL, "total_rows": records,
            "distinct_groups": groups, "warnings": source.warnings, "created_at": source.created_at}


def _sources(db: Session, *where: object) -> list[dict]:
    rows = db.execute(
        select(KnowledgeSource, func.count(KnowledgeRecord.id), func.count(KnowledgeRecord.group_key.distinct()))
        .join(KnowledgeRecord, KnowledgeRecord.source_id == KnowledgeSource.id)
        .where(*where).group_by(KnowledgeSource.id).order_by(KnowledgeSource.id.desc())
    )
    return [_source_out(*row) for row in rows]


# Các trường bắt buộc để None ở đây và kiểm trong SourceInput, để báo thiếu bằng tiếng Việt.
@router.post("/sources", status_code=201)
def upload_source(
    user: Contributor, db: Db, settings: Annotated[Settings, Depends(get_settings)],
    file: Annotated[UploadFile | None, File(description="Bắt buộc. Tệp CSV (UTF-8) hoặc XLSX")] = None,
    title: Text = None, license: Text = None, origin: Text = None, evidence: Text = None, url: Text = None,
    doi: Text = None, authors: Text = None, year: Annotated[int | None, Form(ge=1800, le=2100)] = None,
    confidential: Annotated[bool, Form()] = False, record_type: Annotated[str | None, Form(max_length=64)] = None,
    units: Text = None, group_by: Text = None, sha256: Text = None,
) -> dict:
    try:
        data = SourceInput(title=title, license=license, origin=origin, evidence=evidence, url=url, doi=doi,
                           authors=authors, year=year, confidential=confidential, record_type=record_type,
                           sha256=sha256, units=parse_units(units), group_by=parse_group_by(group_by))
        if file is None:
            raise InvalidSource("Thiếu tệp số liệu (file)")
        if file.file.seek(0, SEEK_END) > settings.max_upload_mb * MEBIBYTE:
            raise UploadTooLarge(f"Tệp vượt quá giới hạn {settings.max_upload_mb} MB")
        source = add_source(db, user, file.file, file.filename or "tep", file.content_type, data)
    except InvalidSource as exc:
        raise HTTPException(422, str(exc)) from exc
    except DuplicateSource as exc:
        raise HTTPException(409, str(exc)) from exc
    except UploadTooLarge as exc:
        raise HTTPException(413, str(exc)) from exc
    return _sources(db, KnowledgeSource.id == source.id)[0]


@router.get("/sources")
def list_sources(user: Viewer, db: Db) -> list[dict]:
    return _sources(db, visible_to(user))


@router.get("/records")
def list_records(
    user: Viewer, db: Db, record_type: str | None = None, origin: str | None = None,
    evidence: Literal["measured", "simulated", "study", "guidance"] | None = None, source_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100, offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    where = [visible_to(user)]
    if source_id is not None:
        where.append(KnowledgeSource.id == source_id)
        if db.scalar(select(KnowledgeSource.id).where(*where)) is None:
            raise HTTPException(404, "Không tìm thấy nguồn")
    if record_type is not None:
        where.append(KnowledgeRecord.record_type == record_type)
    if origin is not None:
        where.append(KnowledgeSource.origin == origin.upper())
    if evidence is not None:
        where.append(KnowledgeSource.evidence == evidence)

    joined = select(KnowledgeRecord, KnowledgeSource).join(
        KnowledgeSource, KnowledgeSource.id == KnowledgeRecord.source_id).where(*where)
    counts = joined.with_only_columns(
        KnowledgeSource.evidence, func.count(KnowledgeRecord.id), func.count(KnowledgeRecord.group_key.distinct()),
    ).group_by(KnowledgeSource.evidence)
    by_evidence = {kind: {"rows": rows, "groups": groups} for kind, rows, groups in db.execute(counts)}
    mixed = {"measured", "simulated"} <= by_evidence.keys()
    page = db.execute(joined.order_by(KnowledgeRecord.id).limit(limit).offset(offset))
    return {
        "label": LABEL,
        "total_rows": sum(count["rows"] for count in by_evidence.values()),
        # Khóa nhóm có chứa loại bằng chứng nên cộng theo loại không đếm trùng.
        "distinct_groups": sum(count["groups"] for count in by_evidence.values()),
        "by_evidence": by_evidence,
        "mixed_evidence": mixed,
        "evidence_warning": MIXED if mixed else None,
        "limit": limit,
        "offset": offset,
        "items": [
            {"id": record.id, "source_id": source.id, "source_title": source.title, "origin": source.origin,
             "evidence": source.evidence, "license": source.license, "label": LABEL, "file_sha256": source.sha256,
             "sheet": record.sheet, "page": record.page, "row_no": record.row_no, "record_type": record.record_type,
             "values": record.values, "units": record.units, "group_key": record.group_key}
            for record, source in page
        ],
    }
