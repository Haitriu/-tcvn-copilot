"""API đọc bình đồ PDF vector. Đọc chỉ trả ứng viên; người dùng xác nhận thì mới tạo phiên bản bản vẽ."""

import json
from pathlib import PurePath
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, ValidationError
from pyproj.exceptions import ProjError
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user, require_role
from app.auth.models import User
from app.core.config import Settings, get_settings
from app.core.db import get_db, utcnow
from app.drawing import pipeline
from app.drawing.models import Project
from app.drawing.parsers.pdf import PdfBusyError, PdfPlanError, PdfPlanResult, draft_infra, read_pdf_plan
from app.drawing.pdf_confirm import PdfConfirmation, PlacedPlan, build_confirmed
from app.drawing.router import record_upload
from app.infra.models import InfraModel

router = APIRouter(prefix="/drawing", tags=["drawing"])
_WRITE = [Depends(require_role("contributor"))]
_SETTINGS = Annotated[Settings, Depends(get_settings)]


class PdfPlanResponse(PdfPlanResult):
    # Nháp hệ cục bộ theo trang cho ứng viên đã chọn; None khi chưa có tỉ lệ hoặc ứng viên.
    draft: InfraModel | None = None


def _read_upload(
    settings: Settings, id: str, file: UploadFile
) -> tuple[pipeline.LocalStorage, Project, bytes]:
    if file.size is not None and file.size > settings.max_upload_mb * 1024**2:
        raise HTTPException(413, f"Tệp vượt quá giới hạn {settings.max_upload_mb} MiB.")
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    try:
        project = pipeline.project_for(store, id)
    except FileNotFoundError:
        raise HTTPException(404, "Không tìm thấy dự án.") from None
    data = file.file.read(settings.max_upload_mb * 1024**2 + 1)
    if len(data) > settings.max_upload_mb * 1024**2:
        raise HTTPException(413, f"Tệp vượt quá giới hạn {settings.max_upload_mb} MiB.")
    if b"%PDF-" not in data[:1024]:
        raise HTTPException(422, "Tệp không phải PDF.")
    return store, project, data


@router.post("/projects/{id}/pdf-plan", dependencies=_WRITE)
def read_pdf_plan_upload(
    id: str,
    file: Annotated[UploadFile, File()],
    settings: _SETTINGS,
    page: Annotated[int | None, Query(ge=1)] = None,
    scale: Annotated[
        float | None, Query(ge=1, le=1_000_000, description="Mẫu số tỉ lệ, 1000 cho 1:1000.")
    ] = None,
    layer: Annotated[str | None, Query(max_length=200, description="Tên lớp OCG của tim tuyến.")] = None,
    color: Annotated[str | None, Query(pattern=r"^#?[0-9a-fA-F]{6}$", description="Màu nét #rrggbb.")] = None,
    width: Annotated[float | None, Query(ge=0, le=100, description="Bề rộng nét (pt).")] = None,
    fit_tolerance_pt: Annotated[
        float, Query(gt=0, le=20, description="Giả định minh họa, chưa duyệt.")
    ] = 0.5,
    candidate: Annotated[str, Query(pattern=r"^C\d{1,2}$")] = "C1",
) -> PdfPlanResponse:
    """Đọc một trang PDF vector thành ứng viên tim tuyến. Người dùng phải xác nhận trước khi chạy kiểm tra."""
    _, project, data = _read_upload(settings, id, file)
    try:
        result = read_pdf_plan(
            data,
            page=page,
            scale=scale,
            layer=layer,
            color=color,
            width=width,
            fit_tolerance_pt=fit_tolerance_pt,
        )
    except PdfBusyError as exc:
        raise HTTPException(503, str(exc)) from exc
    except PdfPlanError as exc:
        raise HTTPException(422, str(exc)) from exc
    draft = draft_infra(
        result, project, filename=PurePath(file.filename or "binh-do.pdf").name, candidate=candidate
    )
    return PdfPlanResponse(**result.model_dump(), draft=draft)


class PdfPlanConfirmed(BaseModel):
    project_id: str
    revision: str
    filename: str
    format: Literal["pdf"] = "pdf"
    warnings: list[str]
    placement: PlacedPlan


_FIELDS = {
    "page": "trang", "scale": "tỉ lệ", "layer": "lớp", "color": "màu nét", "width": "bề rộng nét",
    "fit_tolerance_pt": "dung sai khớp", "candidate": "ứng viên", "start": "điểm đầu tuyến",
    "toward": "điểm chỉ hướng", "lanes": "số làn", "lane_width": "bề rộng làn",
    "shoulder_width": "bề rộng lề", "median_width": "dải phân cách", "crown_pct": "dốc ngang", "section_changes": "chỗ đổi mặt cắt", "right": "bên phải mặt cắt", "profile": "trắc dọc",
}  # fmt: skip


def _explain(exc: ValidationError) -> str:
    """Lỗi nhập liệu bằng tiếng Việt, chỉ nêu lỗi đầu tiên để người dùng sửa từng bước."""
    error = exc.errors(include_url=False, include_context=False, include_input=False)[0]
    field = str(error["loc"][0]) if error["loc"] else ""
    if field == "confirmed":
        return "Cần người dùng xác nhận (confirmed) đã kiểm tra tuyến trước khi dựng."
    if error["type"] == "value_error":
        return error["msg"].removeprefix("Value error, ")
    if field in _FIELDS:
        row = f" (dòng {error['loc'][1] + 1})" if field == "profile" and len(error["loc"]) > 1 else ""
        problem = "thiếu" if error["type"] == "missing" else "sai hoặc ngoài khoảng cho phép"
        return f"Dữ liệu xác nhận: {_FIELDS[field]}{row} {problem}."
    return "Dữ liệu xác nhận không hợp lệ."


@router.post("/projects/{id}/pdf-plan/confirm", status_code=201, dependencies=_WRITE)
def confirm_pdf_plan(
    id: str,
    file: Annotated[UploadFile, File()],
    confirmation: Annotated[str, Form(description="JSON theo lược đồ PdfConfirmation.")],
    settings: _SETTINGS,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
) -> PdfPlanConfirmed:
    """Dựng tuyến từ ứng viên người dùng đã xác nhận và đặt trên bản đồ, lưu thành phiên bản bản vẽ mới.

    Máy chủ đọc lại PDF (bộ đọc tất định) với cùng tùy chọn thay vì nhận hình học do trình duyệt gửi lên.
    PDF gốc và phiếu xác nhận lưu cùng phiên bản để truy vết.
    """
    store, project, data = _read_upload(settings, id, file)
    try:
        request = PdfConfirmation.model_validate_json(confirmation)
    except ValidationError as exc:
        raise HTTPException(422, _explain(exc)) from exc
    filename = PurePath(file.filename or "binh-do.pdf").name
    now = utcnow()
    try:
        model, placed, plan, provenance = build_confirmed(
            data, request, project, filename=filename, user=user.username, at=now
        )
    except PdfBusyError as exc:
        raise HTTPException(503, str(exc)) from exc
    except (ValueError, ProjError, OverflowError) as exc:
        raise HTTPException(422, f"Không dựng được tuyến. {exc}") from exc
    record = {
        "confirmed_by": {"id": user.id, "username": user.username},
        "confirmed_at": now.isoformat(),
        "file": filename,
        "file_sha256": plan.file_sha256,
        "request": request.model_dump(mode="json"),
        "read": plan.model_dump(
            mode="json",
            include={"page", "page_count", "scale_denominator", "scale_source", "meters_per_pt", "warnings"},
        ),
        "placement": placed.model_dump(),
        "provenance": {key: value.model_dump(mode="json") for key, value in provenance.items()},
    }
    # Đầu vào của phiên bản là mô hình tuyến JSON; tên giữ tên PDF để người dùng nhận ra.
    name = f"{filename}.json"
    content = model.model_dump_json().encode()
    revision = pipeline.upload(
        store,
        id,
        name,
        content,
        road_model=True,
        attachments={
            "source.pdf": data,
            "confirmation.json": json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False).encode(),
        },
    )
    record_upload(db, store, id, revision, name, content)
    return PdfPlanConfirmed(
        project_id=id, revision=revision, filename=filename, warnings=model.source.warnings, placement=placed
    )
