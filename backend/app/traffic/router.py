"""API ước tính giao thông trước/sau công trình (mô hình phân tích, không mô phỏng vi mô)."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.auth.deps import require_role
from app.traffic.estimate import estimate
from app.traffic.formulas import TrafficInputError
from app.traffic.options import find_options
from app.traffic.schemas import EstimateRequest, OptionsRequest

router = APIRouter(prefix="/traffic", tags=["traffic"])


@router.post("/estimate", dependencies=[Depends(require_role("viewer"))])
def post_estimate(body: EstimateRequest) -> dict[str, Any]:
    """Ước tính sơ bộ hiện trạng và có công trình; không lưu gì, chưa hiệu chỉnh với số đếm thực."""
    try:
        return estimate(body)
    except TrafficInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.post("/options", dependencies=[Depends(require_role("viewer"))])
def post_options(body: OptionsRequest) -> dict[str, Any]:
    """Thử cầu vượt ở từng hướng của nút và xếp theo độ trễ; không lưu gì, chưa hiệu chỉnh."""
    try:
        return find_options(body)
    except TrafficInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
