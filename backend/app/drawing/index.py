"""Chỉ mục DB cho dự án, phiên bản đầu vào và lần chạy của Drawing.

Tệp thật vẫn nằm trong kho tệp (`data/drawing/<dự án>/<phiên bản>/`). DB chỉ giữ
siêu dữ liệu để liệt kê, mở lại và truy vết, không lưu nhị phân lớn.
"""

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import JSON, DateTime, ForeignKey, Index, func, select, true
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base, utcnow
from app.drawing.rules import DEFAULT_RULES_PATH, rules_path
from app.jobs.models import Job

_KEY = "[0-9a-f]{32}"
RunStatus = Literal["queued", "running", "succeeded", "failed", "cancelled", "unknown"]


class DrawingProject(Base):
    __tablename__ = "drawing_projects"

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    road_class: Mapped[str]
    # Dự án nhập từ dữ liệu cũ chưa biết chủ thì để trống, chờ phân quyền.
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    current_revision_id: Mapped[str | None]
    imported: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DrawingRevision(Base):
    __tablename__ = "drawing_revisions"
    __table_args__ = (Index("ix_drawing_revisions_project_created", "project_id", "created_at"),)

    id: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("drawing_projects.id"), index=True)
    filename: Mapped[str]
    format: Mapped[str]
    storage_key: Mapped[str]
    size_bytes: Mapped[int]
    sha256: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DrawingRun(Base):
    __tablename__ = "drawing_runs"
    __table_args__ = (Index("ix_drawing_runs_project_created", "project_id", "created_at", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("drawing_projects.id"))
    revision_id: Mapped[str] = mapped_column(ForeignKey("drawing_revisions.id"))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))
    mode: Mapped[str]
    # Bản chụp tham số lúc xếp hàng: kết quả chạy lại sau này so được với đúng điều kiện cũ.
    params: Mapped[dict[str, Any]] = mapped_column(JSON)
    conclusion: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProjectItem(BaseModel):
    id: str
    name: str
    road_class: str
    owner_id: int | None
    current_revision_id: str | None
    imported: bool
    created_at: datetime
    last_run_status: RunStatus | None = None
    last_run_conclusion: str | None = None


class ProjectPage(BaseModel):
    items: list[ProjectItem]
    total: int
    limit: int
    offset: int


class RevisionItem(BaseModel):
    id: str
    filename: str
    format: str
    size_bytes: int
    sha256: str
    created_at: datetime
    current: bool


class RunItem(BaseModel):
    id: int
    revision_id: str
    job_id: int | None
    mode: str
    status: RunStatus
    conclusion: str | None
    params: dict[str, Any]
    error: str | None = None
    created_at: datetime
    finished_at: datetime | None


def _format_of(filename: str, *, sketch: bool = False) -> str:
    if sketch:
        return "sketch"
    return {".xml": "landxml", ".dxf": "dxf", ".ifc": "ifc", ".json": "road_model"}.get(Path(filename).suffix.lower(), "unknown")


def record_project(db: Session, key: str, name: str, road_class: str, owner_id: int | None) -> None:
    if db.get(DrawingProject, key) is None:
        db.add(DrawingProject(id=key, name=name, road_class=road_class, owner_id=owner_id))
    db.commit()


def set_road_class(db: Session, key: str, road_class: str) -> None:
    project = db.get(DrawingProject, key)
    if project is not None:
        project.road_class = road_class
        db.commit()


def record_revision(
    db: Session, key: str, revision: str, filename: str, data: bytes, *, sketch: bool = False
) -> None:
    """Ghi phiên bản mới và đặt làm hiện hành. Chỉ lần tải lên mới đổi phiên bản hiện hành."""
    project = db.get(DrawingProject, key)
    if project is None:
        raise LookupError(key)
    if db.get(DrawingRevision, revision) is None:
        db.add(
            DrawingRevision(
                id=revision,
                project_id=key,
                filename=filename,
                format=_format_of(filename, sketch=sketch),
                storage_key=f"{key}/{revision}",
                size_bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
            )
        )
    project.current_revision_id = revision
    db.commit()


def rules_sha256(path: Path = DEFAULT_RULES_PATH) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def set_current(db: Session, key: str, revision: str) -> None:
    """Dự án hoặc phiên bản cũ chưa có trong chỉ mục thì bỏ qua: kho tệp mới là nơi quyết định bản hiện hành."""
    project = db.get(DrawingProject, key)
    if project is not None and db.get(DrawingRevision, revision) is not None:
        project.current_revision_id = revision
        db.commit()


def record_run(
    db: Session, key: str, revision: str, job: Job, mode: str, dem_path: str | None
) -> int | None:
    """Ghi lần chạy gắn với job. Dự án cũ chưa nhập chỉ mục thì bỏ qua và trả None."""
    project = db.get(DrawingProject, key)
    if project is None or db.get(DrawingRevision, revision) is None:
        return None
    run = DrawingRun(
        project_id=key,
        revision_id=revision,
        job_id=job.id,
        mode=mode,
        params={
            "mode": mode,
            "dem": Path(dem_path).name if dem_path else None,
            "rules_sha256": rules_sha256(rules_path(project.road_class)),
        },
    )
    db.add(run)
    db.commit()
    return run.id


def finish_run(db: Session, run_id: int | None, conclusion: str) -> None:
    if run_id is None:
        return
    run = db.get(DrawingRun, run_id)
    if run is not None:
        run.conclusion = conclusion
        run.finished_at = utcnow()


def _status(job: Job | None) -> RunStatus:
    return job.status if job is not None else "unknown"  # type: ignore[return-value]


def list_projects(db: Session, limit: int, offset: int, owner_id: int | None = None) -> ProjectPage:
    visible = true() if owner_id is None else DrawingProject.owner_id == owner_id
    total = db.scalar(select(func.count()).select_from(DrawingProject).where(visible)) or 0
    projects = db.scalars(
        select(DrawingProject)
        .where(visible)
        .order_by(DrawingProject.created_at.desc(), DrawingProject.id)
        .limit(limit)
        .offset(offset)
    ).all()
    items = []
    for project in projects:
        last = db.scalar(
            select(DrawingRun)
            .where(DrawingRun.project_id == project.id)
            .order_by(DrawingRun.created_at.desc(), DrawingRun.id.desc())
            .limit(1)
        )
        job = db.get(Job, last.job_id) if last is not None and last.job_id is not None else None
        items.append(
            ProjectItem(
                **{c: getattr(project, c) for c in ProjectItem.model_fields if hasattr(project, c)},
                last_run_status=_status(job) if last is not None else None,
                last_run_conclusion=last.conclusion if last is not None else None,
            )
        )
    return ProjectPage(items=items, total=total, limit=limit, offset=offset)


def list_revisions(db: Session, key: str) -> list[RevisionItem] | None:
    project = db.get(DrawingProject, key)
    if project is None:
        return None
    rows = db.scalars(
        select(DrawingRevision)
        .where(DrawingRevision.project_id == key)
        .order_by(DrawingRevision.created_at.desc(), DrawingRevision.id)
    ).all()
    return [
        RevisionItem(
            id=r.id,
            filename=r.filename,
            format=r.format,
            size_bytes=r.size_bytes,
            sha256=r.sha256,
            created_at=r.created_at,
            current=r.id == project.current_revision_id,
        )
        for r in rows
    ]


def list_runs(db: Session, key: str) -> list[RunItem] | None:
    if db.get(DrawingProject, key) is None:
        return None
    runs = db.scalars(
        select(DrawingRun)
        .where(DrawingRun.project_id == key)
        .order_by(DrawingRun.created_at.desc(), DrawingRun.id.desc())
    ).all()
    items = []
    for run in runs:
        job = db.get(Job, run.job_id) if run.job_id is not None else None
        items.append(
            RunItem(
                id=run.id,
                revision_id=run.revision_id,
                job_id=run.job_id,
                mode=run.mode,
                status=_status(job),
                conclusion=run.conclusion,
                params=run.params,
                error=job.error if job is not None and job.status == "failed" else None,
                created_at=run.created_at,
                finished_at=run.finished_at,
            )
        )
    return items


class ImportReport(BaseModel):
    applied: bool
    projects_new: int = 0
    revisions_new: int = 0
    already_indexed: int = 0
    skipped: list[str] = []


def import_legacy(db: Session, root: Path, *, apply: bool = False) -> ImportReport:
    """Nhập dự án đã có trên đĩa vào chỉ mục. Mặc định chỉ xem trước.

    Không sửa hay xóa tệp nào. Chạy lại không tạo bản sao: bản ghi đã có thì bỏ qua.
    Dự án nhập vào không có chủ (`owner_id` rỗng) và chờ phân quyền.
    """
    report = ImportReport(applied=apply)
    if not root.is_dir():
        return report
    for directory in sorted(p for p in root.iterdir() if p.is_dir()):
        key = directory.name
        if not re.fullmatch(_KEY, key):
            continue
        try:
            meta = json.loads((directory / "project.json").read_text(encoding="utf-8"))
            name, road_class = str(meta["name"]), str(meta.get("road_class", "cao_toc"))
        except (OSError, ValueError, KeyError):
            report.skipped.append(f"{key}: project.json thiếu hoặc hỏng")
            continue
        if db.get(DrawingProject, key) is not None:
            report.already_indexed += 1
        else:
            report.projects_new += 1
            if apply:
                db.add(DrawingProject(id=key, name=name, road_class=road_class, imported=True))
        try:
            current = (directory / "current").read_text(encoding="utf-8").strip()
        except OSError:
            current = None
        for revision_dir in sorted(p for p in directory.iterdir() if p.is_dir()):
            revision = revision_dir.name
            if not re.fullmatch(_KEY, revision) or db.get(DrawingRevision, revision) is not None:
                continue
            try:
                info = json.loads((revision_dir / "upload.json").read_text(encoding="utf-8"))
                filename = str(info["filename"])
                sketch = bool(info.get("sketch"))
                suffix = Path(filename).suffix.lower()
                input_name = "input.json" if sketch or info.get("road_model") else (
                    f"input{suffix}" if suffix in (".dxf", ".ifc") else "input.xml"
                )
                data = (revision_dir / input_name).read_bytes()
            except (OSError, ValueError, KeyError):
                report.skipped.append(f"{key}/{revision}: upload.json hoặc tệp đầu vào thiếu hoặc hỏng")
                continue
            report.revisions_new += 1
            if apply:
                db.flush()
                db.add(
                    DrawingRevision(
                        id=revision,
                        project_id=key,
                        filename=filename,
                        format=_format_of(filename, sketch=sketch),
                        storage_key=f"{key}/{revision}",
                        size_bytes=len(data),
                        sha256=hashlib.sha256(data).hexdigest(),
                    )
                )
        if apply and current is not None:
            db.flush()
            project = db.get(DrawingProject, key)
            if project is not None and project.current_revision_id is None and (
                db.get(DrawingRevision, current) is not None
            ):
                project.current_revision_id = current
    if apply:
        db.commit()
    else:
        db.rollback()
    return report


if __name__ == "__main__":
    import argparse

    from app.core.config import get_settings
    from app.core.db import SessionLocal, engine, init_db

    parser = argparse.ArgumentParser(description="Nhập dự án Drawing cũ vào chỉ mục DB (mặc định chỉ xem trước).")
    parser.add_argument("--apply", action="store_true", help="Ghi vào DB. Không sửa hay xóa tệp.")
    args = parser.parse_args()
    init_db(engine)
    with SessionLocal() as session:
        print(import_legacy(session, get_settings().data_dir / "drawing", apply=args.apply).model_dump_json(indent=2))
