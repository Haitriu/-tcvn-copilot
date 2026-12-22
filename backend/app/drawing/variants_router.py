"""API đề xuất biến thể tuyến (G5). Chỉ tính và trả kết quả, không ghi đè thiết kế gốc hay kết quả xử lý."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.auth.deps import require_role
from app.core.config import Settings, get_settings
from app.drawing import pipeline
from app.drawing.models import RoadModel, RuleMode
from app.drawing.optimize import Bounds, Proposal, search
from app.drawing.parsers.dxf import parse_dxf
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.rules import load_rules
from app.drawing.sketch import Sketch, build_sketch

router = APIRouter(prefix="/drawing", tags=["drawing"])
_SETTINGS = Annotated[Settings, Depends(get_settings)]
MAX_BUDGET = 1000


class VariantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    budget: int = Field(200, ge=1, le=MAX_BUDGET, description="Số lần chạy bộ luật tối đa.")
    bounds: Bounds = Field(default_factory=Bounds)
    mode: RuleMode = "demo"
    max_variants: int = Field(3, ge=1, le=10)


class VariantsResult(Proposal):
    project_id: str
    revision: str
    filename: str


def _model(store: pipeline.LocalStorage, key: str, revision: str) -> tuple[RoadModel, str]:
    """Đọc bản vẽ của phiên bản như bước xử lý, không ghi gì vào kho."""
    info = pipeline.upload_info(store, key, revision)
    if not info.sketch and not info.is_dxf and not info.contains_xml_markup:
        raise HTTPException(422, "Tệp minh họa không chứa XML. Không tạo được biến thể.")
    project = pipeline.project_for(store, key)
    data = store.read(f"{key}/{revision}/{info.input_name}")
    try:
        if info.sketch:
            model = build_sketch(Sketch.model_validate_json(data), project)
        else:
            model = (parse_dxf if info.is_dxf else parse_landxml)(data, project)
    except ValueError as exc:
        raise HTTPException(422, f"Không đọc được bản vẽ: {exc}") from exc
    model.source.file = info.filename
    return model, info.filename


@router.post("/projects/{id}/variants", dependencies=[Depends(require_role("contributor"))])
def propose_variants(
    id: str,
    settings: _SETTINGS,
    request: Annotated[VariantRequest | None, Body()] = None,
) -> VariantsResult:
    """Tìm biến thể giảm vi phạm trên phiên bản bản vẽ mới nhất. Đề xuất để kỹ sư quyết định."""
    request = request or VariantRequest()
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    try:
        pipeline.project_for(store, id)
    except FileNotFoundError:
        raise HTTPException(404, "Không tìm thấy dự án.") from None
    try:
        revision = pipeline.current(store, id)
    except FileNotFoundError:
        raise HTTPException(409, "Chưa tải lên bản vẽ.") from None
    model, filename = _model(store, id, revision)
    proposal = search(
        model,
        load_rules(allow_unverified=True),
        budget=request.budget,
        bounds=request.bounds,
        mode=request.mode,
        max_variants=request.max_variants,
    )
    return VariantsResult(project_id=id, revision=revision, filename=filename, **proposal.model_dump())
