"""Nạp nguồn kỹ thuật và tra số liệu. Kho pháp lý, bộ luật và phần trả lời của hỏi đáp không được import module này (CCR-003)."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Any, BinaryIO

from sqlalchemy import ColumnElement, insert, or_, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.deps import has_role
from app.auth.models import User
from app.documents.models import DatasetFile, StoredFile
from app.documents.service import audit, draft_version, save_upload
from app.knowledge.models import EVIDENCE, KnowledgeRecord, KnowledgeSource
from app.knowledge.reader import Row, UnreadableTable, read_table

DATASET = "Kho kiến thức kỹ thuật"
DATASET_KIND = "technical_learning"
LABEL = "Tham khảo kỹ thuật, không phải căn cứ pháp lý"


class InvalidSource(ValueError):
    pass


class DuplicateSource(ValueError):
    pass


@dataclass
class SourceInput:
    title: str | None
    license: str | None
    origin: str | None
    evidence: str | None
    url: str | None = None
    doi: str | None = None
    authors: str | None = None
    year: int | None = None
    confidential: bool = False
    record_type: str | None = None
    sha256: str | None = None
    units: dict[str, str | None] = field(default_factory=dict)
    group_by: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        for name in ("title", "license", "origin", "evidence", "url", "doi", "authors", "record_type", "sha256"):
            setattr(self, name, (getattr(self, name) or "").strip() or None)
        labels = {"title": "tên nguồn", "license": "giấy phép", "origin": "nơi có số liệu", "evidence": "loại bằng chứng"}
        missing = [f"{label} ({name})" for name, label in labels.items() if getattr(self, name) is None]
        if self.url is None and self.doi is None:
            missing.append("đường dẫn hoặc mã DOI (url, doi)")
        if missing:
            raise InvalidSource(f"Thiếu thông tin bắt buộc: {', '.join(missing)}")
        self.origin = self.origin.upper()
        if not re.fullmatch(r"[A-Z]{2}", self.origin):
            raise InvalidSource("Nơi có số liệu (origin) phải là mã quốc gia hai chữ cái, ví dụ VN, DE")
        if self.evidence not in EVIDENCE:
            raise InvalidSource(f"Loại bằng chứng (evidence) phải là một trong: {', '.join(EVIDENCE)}")
        if self.url is not None and not re.fullmatch(r"https?://\S+", self.url):
            raise InvalidSource("Đường dẫn (url) phải bắt đầu bằng http:// hoặc https://")
        if self.doi is not None and not re.fullmatch(r"10\.\d{4,9}/\S+", self.doi):
            raise InvalidSource("Mã DOI (doi) phải có dạng 10.xxxx/yyyy")


def parse_units(text: str | None) -> dict[str, str | None]:
    units = _parse_json(text, {})
    if not isinstance(units, dict) or any(not isinstance(unit, str | None) for unit in units.values()):
        raise InvalidSource('units phải là đối tượng JSON {tên cột: đơn vị}, ví dụ {"Tải": "kN"}')
    return units


def parse_group_by(text: str | None) -> list[str]:
    columns = _parse_json(text, [])
    if not isinstance(columns, list) or any(not isinstance(column, str) for column in columns):
        raise InvalidSource('group_by phải là danh sách JSON các tên cột, ví dụ ["Mã cọc"]')
    return columns


def _parse_json(text: str | None, default: Any) -> Any:
    if not text or not text.strip():
        return default
    try:
        value = json.loads(text)
        json.dumps(value, ensure_ascii=False).encode()  # chuỗi thoát như "\\ud800" không ghi được ra UTF-8
        return value
    except (ValueError, RecursionError):
        return None


def visible_to(user: User) -> ColumnElement[bool]:
    """Nguồn mật chỉ hiện cho người nạp và quản trị viên. Mọi truy vấn đọc phải dùng điều kiện này."""
    if has_role(user, "admin"):
        return true()
    return or_(KnowledgeSource.confidential.is_(False), KnowledgeSource.created_by == user.id)


def _check_columns(rows: list[Row], data: SourceInput) -> None:
    sheets = {row.sheet: row.values.keys() for row in rows}  # các dòng cùng trang có cùng bộ cột
    known = {column for columns in sheets.values() for column in columns}
    if unknown := [column for column in data.units if column not in known]:
        raise InvalidSource(f"units nêu cột không có trong tệp: {', '.join(unknown)}")
    for sheet, columns in sheets.items():
        if unknown := [column for column in data.group_by if column not in columns]:
            place = f"trang '{sheet}'" if sheet else "tệp"
            raise InvalidSource(f"group_by nêu cột không có trong {place}: {', '.join(unknown)}")


def _group_key(values: dict[str, Any], data: SourceInput, digest: str) -> str:
    """Khóa nhóm trùng. Số đo và số mô phỏng không bao giờ chung nhóm.

    Mặc định so mọi cột, nên hai tệp chứa cùng một dòng vẫn tính một nhóm. Khi người nạp chọn cột,
    khóa chỉ có nghĩa trong tệp đó: cọc "1" của hai nguồn là hai cọc khác nhau.
    """
    by_columns = any(values[column] is not None for column in data.group_by)
    pairs = sorted((column, values[column]) for column in (set(data.group_by) if by_columns else values))
    scope = digest if by_columns else None
    return sha256(json.dumps([data.evidence, scope, pairs], ensure_ascii=False).encode()).hexdigest()


def add_source(db: Session, user: User, fileobj: BinaryIO, name: str, content_type: str | None,
               data: SourceInput) -> KnowledgeSource:
    """Kiểm tra và đọc hết tệp trước, rồi mới ghi; lỗi ở bước nào cũng không để lại bản ghi hay tệp."""
    fileobj.seek(0)
    digest = file_digest(fileobj, "sha256").hexdigest()
    if data.sha256 is not None and data.sha256.lower() != digest:
        raise InvalidSource("SHA-256 khai báo không khớp với tệp")
    reject_duplicate(db, digest)
    fileobj.seek(0)
    try:
        table = read_table(fileobj, name)
    except UnreadableTable as exc:
        raise InvalidSource(str(exc)) from exc
    _check_columns(table.rows, data)
    if data.group_by and (ungrouped := sum(all(row.values[c] is None for c in data.group_by) for row in table.rows)):
        table.warnings.append(f"{ungrouped} dòng để trống mọi cột group_by, được nhóm theo toàn bộ giá trị của dòng")

    def fill(source: KnowledgeSource) -> None:
        db.execute(insert(KnowledgeRecord), [
            {"source_id": source.id, "sheet": row.sheet, "row_no": row.row_no, "record_type": data.record_type,
             "values": row.values, "units": {column: data.units.get(column) or None for column in row.values},
             "group_key": _group_key(row.values, data, digest)}
            for row in table.rows
        ])
        audit(db, user.id, "knowledge.upload", "knowledge_source", source.id, rows=len(table.rows),
              confidential=data.confidential)

    return save_source(db, user, fileobj, name, content_type, data, digest, table.warnings, fill)


def save_source(db: Session, user: User, fileobj: BinaryIO, name: str, content_type: str | None, data: SourceInput,
                digest: str, warnings: list[str], fill: Callable[[KnowledgeSource], None]) -> KnowledgeSource:
    """Lưu tệp và thông tin nguồn, gọi `fill` để ghi nội dung, tất cả trong một giao dịch."""
    fileobj.seek(0)
    path = None
    try:
        stored = save_upload(db, fileobj, name, content_type)
        path = Path(stored.path)
        version = draft_version(db, DATASET, DATASET_KIND, user.id)
        db.add(DatasetFile(dataset_version_id=version.id, stored_file_id=stored.id, source=data.url or data.doi,
                           license=data.license, confidential=data.confidential))
        source = KnowledgeSource(
            dataset_version_id=version.id, stored_file_id=stored.id, title=data.title, authors=data.authors,
            year=data.year, doi=data.doi, url=data.url, license=data.license, sha256=digest, origin=data.origin,
            evidence=data.evidence, confidential=data.confidential, warnings=warnings, created_by=user.id,
        )
        db.add(source)
        db.flush()
        fill(source)
        db.commit()
    except Exception as exc:
        db.rollback()
        # Tệp có thể đã được kho khác lưu từ trước; chỉ xóa khi không còn bản ghi nào trỏ tới.
        if path is not None and db.scalar(select(StoredFile.id).where(StoredFile.sha256 == digest)) is None:
            path.unlink(missing_ok=True)
        if isinstance(exc, IntegrityError):
            reject_duplicate(db, digest)  # hai người nạp cùng một tệp cùng lúc
        raise
    db.refresh(source)  # đọc lại từ DB để phản hồi giống hệt GET
    return source


def reject_duplicate(db: Session, digest: str) -> None:
    if db.scalar(select(KnowledgeSource.id).where(KnowledgeSource.sha256 == digest)) is not None:
        raise DuplicateSource("Tệp này đã có trong kho kiến thức kỹ thuật")
