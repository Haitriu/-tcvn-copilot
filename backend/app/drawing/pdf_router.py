"""API đọc bình đồ PDF vector: chỉ trả ứng viên tim tuyến, không lưu và không tự xác nhận."""

from pathlib import PurePath
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile

from app.auth.deps import require_role
from app.core.config import Settings, get_settings
from app.drawing import pipeline
from app.drawing.parsers.pdf import PdfPlanError, PdfPlanResult, draft_infra, read_pdf_plan
from app.infra.models import InfraModel

router = APIRouter(prefix="/drawing", tags=["drawing"])
_WRITE = [Depends(require_role("contributor"))]
_SETTINGS = Annotated[Settings, Depends(get_settings)]


class PdfPlanResponse(PdfPlanResult):
    # Nháp hệ cục bộ theo trang cho ứng viên đã chọn; None khi chưa có tỉ lệ hoặc ứng viên.
    draft: InfraModel | None = None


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
    except PdfPlanError as exc:
        raise HTTPException(422, str(exc)) from exc
    draft = draft_infra(
        result, project, filename=PurePath(file.filename or "binh-do.pdf").name, candidate=candidate
    )
    return PdfPlanResponse(**result.model_dump(), draft=draft)
