"""API pháp lý của dự án: hiệu lực văn bản viện dẫn (G3-07) và danh mục hồ sơ."""

import logging
from datetime import date
from pathlib import PurePath
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user, require_role
from app.auth.models import User
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.drawing import dossier, pipeline
from app.drawing.grade import GradeReport
from app.drawing.index import DrawingRevision
from app.drawing.legal import READERS, LegalCheck, TextItem, check_legal
from app.drawing.rules import load_rules, rules_path
from app.infra import store as infra_store
from app.infra.grade import grade_report

router = APIRouter(prefix="/drawing", tags=["drawing"])
_log = logging.getLogger(__name__)


def _drawing_text(store: pipeline.Storage, key: str, revision: str) -> tuple[str, list[TextItem]] | None:
    """Chữ trong tệp của một phiên bản; None nếu phiên bản do hệ thống dựng và không kèm tệp gốc."""
    info = pipeline.upload_info(store, key, revision)
    if info.sketch or info.road_model:
        try:
            data, suffix = store.read(f"{key}/{revision}/source.pdf"), ".pdf"
        except FileNotFoundError:
            return None
    else:
        data, suffix = store.read(f"{key}/{revision}/{info.input_name}"), PurePath(info.input_name).suffix
    return info.filename, list(READERS[suffix](data))


def project_legal(db: Session, settings: Settings, key: str, at: date) -> LegalCheck:
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    project = pipeline.project_for(store, key)
    revision = pipeline.current(store, key)
    # Phương án hệ thống dựng không có chữ, nên đọc bản vẽ gần nhất trước đó có chữ.
    earlier = db.scalars(
        select(DrawingRevision.id)
        .where(DrawingRevision.project_id == key, DrawingRevision.id != revision)
        .order_by(DrawingRevision.created_at.desc())
    ).all()
    source, items = None, []
    for candidate in (revision, *earlier):
        try:
            text = _drawing_text(store, key, candidate)
        except Exception:  # noqa: BLE001 — tệp không đọc được chữ thì báo thiếu dữ liệu, không làm hỏng phần còn lại
            _log.exception("Không đọc được chữ của phiên bản %s", candidate)
            continue
        if text:
            source, items = text
            break
    basis: dict[str, list[str]] = {}
    for rule in load_rules(rules_path(project.road_class), allow_unverified=True):
        applies = all(getattr(project, k, None) == v for k, v in rule.applies_to.items())
        if applies and rule.citation.doc:
            basis.setdefault(rule.citation.doc, []).append(rule.id)
    return check_legal(db, source, items, basis, at)


@router.get("/projects/{id}/legal", dependencies=[Depends(require_role("viewer"))])
def get_legal(
    id: str,
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[Session, Depends(get_db)],
    at: date | None = None,
) -> LegalCheck:
    try:
        return project_legal(db, settings, id, at or date.today())
    except FileNotFoundError as exc:
        raise HTTPException(404, "Không tìm thấy bản vẽ của dự án.") from exc


def _grades(store: pipeline.LocalStorage, key: str, at: date) -> GradeReport | None:
    try:
        road = pipeline.result_for(store, key).model
    except FileNotFoundError:
        road = None
    try:
        infra, record = infra_store.load(store, key), infra_store.declaration(store, key)
    except FileNotFoundError:
        infra, record = None, None
    return grade_report(road, infra, record.form.ground_m if record else None, at)


def project_dossier(settings: Settings, key: str, at: date) -> dossier.Dossier:
    """FileNotFoundError khi không có dự án."""
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    pipeline.project_for(store, key)
    return dossier.build(dossier.load(store, key), at, _grades(store, key, at))


@router.get("/projects/{id}/legal-dossier", dependencies=[Depends(require_role("viewer"))])
def get_dossier(
    id: str, settings: Annotated[Settings, Depends(get_settings)], at: date | None = None
) -> dossier.Dossier:
    try:
        return project_dossier(settings, id, at or date.today())
    except FileNotFoundError as exc:
        raise HTTPException(404, "Không tìm thấy dự án.") from exc


@router.put("/projects/{id}/legal-dossier", dependencies=[Depends(require_role("contributor"))])
def put_dossier(
    id: str,
    body: dossier.DossierInput,
    settings: Annotated[Settings, Depends(get_settings)],
    user: Annotated[User, Depends(get_current_user)],
    at: date | None = None,
) -> dossier.Dossier:
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    try:
        pipeline.project_for(store, id)
        saved = dossier.save(store, id, body, user.username)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Không tìm thấy dự án.") from exc
    except dossier.DossierConflict as exc:
        raise HTTPException(409, "Người khác vừa sửa danh mục này. Tải lại rồi đánh dấu tiếp.") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return dossier.build(saved, at or date.today(), _grades(store, id, at or date.today()))
