"""API đặt công trình: tính phép đặt từ hai điểm neo hoặc từ việc khớp vào tim đường hiện hữu.

Chỉ tính toán, không lưu gì. Giao diện dùng kết quả để đặt và xoay công trình, rồi gọi lại khi người dùng
chỉnh góc hoặc độ nâng.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, FiniteFloat
from pyproj.exceptions import CRSError, ProjError

from app.auth.deps import require_role
from app.infra import placement as pl

router = APIRouter(prefix="/drawing", tags=["drawing"])

type Pair = tuple[FiniteFloat, FiniteFloat]


class TwoAnchors(BaseModel):
    kind: Literal["two_anchors"]
    crs: str
    local: tuple[Pair, Pair]  # tọa độ thiết kế (Đông, Bắc, mét)
    world: tuple[Pair, Pair]  # kinh độ, vĩ độ WGS84 tương ứng
    rotate_deg: FiniteFloat = 0
    lift_m: FiniteFloat = 0
    tolerance_m: FiniteFloat = Field(default=0.05, ge=0)


class SnapToRoad(BaseModel):
    kind: Literal["snap"]
    crs: str
    local_point: Pair
    local_bearing_deg: FiniteFloat
    road: list[Pair] = Field(min_length=2)  # tim đường hiện hữu, kinh độ, vĩ độ
    point: Pair  # điểm người dùng chọn
    orientation: pl.Orientation = "perpendicular"
    rotate_deg: FiniteFloat = 0
    lift_m: FiniteFloat = 0


type PlacementRequest = Annotated[TwoAnchors | SnapToRoad, Field(discriminator="kind")]


class SnapInfo(BaseModel):
    lonlat: Pair
    distance_m: float
    road_bearing_deg: float


class PlacementResult(BaseModel):
    crs: str
    rotation_deg: float
    translation: Pair
    lift_m: float
    residual_m: float
    anchor_lonlat: Pair  # ảnh của điểm neo chính của công trình
    snapped: SnapInfo | None = None


@router.post("/placement", dependencies=[Depends(require_role("viewer"))])
def solve_placement(request: PlacementRequest) -> PlacementResult:
    try:
        snapped = None
        if isinstance(request, TwoAnchors):
            placement = pl.from_two_anchors(
                request.crs,
                request.local,
                request.world,
                rotate_deg=request.rotate_deg,
                lift_m=request.lift_m,
                tolerance_m=request.tolerance_m,
            )
            anchor = request.local[0]
        else:
            snap = pl.snap_to_road(request.crs, request.road, request.point)
            placement = pl.from_snap(
                request.crs,
                request.local_point,
                request.local_bearing_deg,
                snap,
                request.orientation,
                rotate_deg=request.rotate_deg,
                lift_m=request.lift_m,
            )
            anchor = request.local_point
            snapped = SnapInfo(
                lonlat=snap.lonlat, distance_m=snap.distance_m, road_bearing_deg=snap.road_bearing_deg
            )
        return PlacementResult(
            crs=placement.crs,
            rotation_deg=placement.rotation_deg,
            translation=placement.translation,
            lift_m=placement.lift_m,
            residual_m=placement.residual_m,
            anchor_lonlat=placement.to_lonlat(anchor),
            snapped=snapped,
        )
    except (pl.PlacementError, CRSError, ProjError) as exc:
        raise HTTPException(422, str(exc)) from exc
