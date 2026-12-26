"""API khai thêm mặt cắt ngang, trắc dọc cho bản vẽ thiếu (CCR-012)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from pyproj.exceptions import ProjError
from sqlalchemy.orm import Session

from app.auth.deps import require_role
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.drawing import pipeline
from app.drawing.models import RoadModel
from app.drawing.parsers.landxml_sections import DrawnSection, read_drawn_section
from app.drawing.router import record_upload
from app.drawing.supplement import Part, Supplement, apply_supplement, missing_parts

router = APIRouter(prefix="/drawing", tags=["drawing"])
_SETTINGS = Annotated[Settings, Depends(get_settings)]


class SupplementState(BaseModel):
    """`missing`: phần chính bản vẽ không có. `current`: số liệu đã khai cho phiên bản hiện hành.

    `drawn`: mặt cắt chi tiết ghi trong LandXML, chỉ để đối chiếu khi khai.
    """

    revision: str
    missing: list[Part]
    length_m: float
    current: Supplement | None
    drawn: DrawnSection | None = None


class SupplementRequest(Supplement):
    revision: str
    confirmed: Literal[True]


class SupplementSaved(BaseModel):
    project_id: str
    revision: str
    previous_revision: str
    warnings: list[str]


def _bare(settings: Settings, key: str) -> tuple[pipeline.LocalStorage, str, pipeline.Upload, bytes, RoadModel]:
    """Bản vẽ của phiên bản hiện hành, chưa áp số liệu khai thêm."""
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    try:
        project = pipeline.project_for(store, key)
    except FileNotFoundError:
        raise HTTPException(404, "Không tìm thấy dự án.") from None
    try:
        revision = pipeline.current(store, key)
        info = pipeline.upload_info(store, key, revision)
        data = store.read(f"{key}/{revision}/{info.input_name}")
    except FileNotFoundError:
        raise HTTPException(409, "Chưa tải lên bản vẽ.") from None
    try:
        return store, revision, info, data, pipeline.read_input(info, data, project)
    except (ValueError, ProjError, OverflowError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/projects/{id}/supplement", dependencies=[Depends(require_role("viewer"))])
def get_supplement(id: str, settings: _SETTINGS) -> SupplementState:
    _, revision, info, data, model = _bare(settings, id)
    missing = missing_parts(model)
    landxml = not (info.road_model or info.sketch or info.is_dxf or info.is_ifc)
    return SupplementState(
        revision=revision,
        missing=missing,
        length_m=sum(e.length for e in model.alignment.horizontal),
        current=info.supplement,
        drawn=read_drawn_section(data, info.part) if landxml and "section" in missing else None,
    )


@router.post("/projects/{id}/supplement", status_code=201, dependencies=[Depends(require_role("contributor"))])
def save_supplement(
    id: str, body: SupplementRequest, settings: _SETTINGS, db: Annotated[Session, Depends(get_db)]
) -> SupplementSaved:
    """Tạo phiên bản mới gồm cùng bản vẽ và số liệu khai. Khai lại thì thay toàn bộ lần khai trước."""
    store, revision, info, data, model = _bare(settings, id)
    if revision != body.revision:
        raise HTTPException(409, "Bản vẽ đã đổi. Hãy tải lại trang rồi khai lại.")
    given = Supplement(section=body.section, section_changes=body.section_changes, profile=body.profile)
    try:
        filled = apply_supplement(model, given)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    created = pipeline.upload(
        store,
        id,
        info.filename,
        data,
        sketch=info.sketch,
        road_model=info.road_model,
        layer=info.layer,
        part=info.part,
        place=info.place,
        supplement=given,
    )
    record_upload(db, store, id, created, info.filename, data, sketch=info.sketch)
    return SupplementSaved(
        project_id=id, revision=created, previous_revision=revision, warnings=filled.source.warnings
    )
