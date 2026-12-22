"""API đặt công trình: tính phép đặt từ hai điểm neo hoặc từ việc khớp vào tim đường hiện hữu.

Chỉ tính toán, không lưu gì. Giao diện dùng kết quả để đặt và xoay công trình, rồi gọi lại khi người dùng
chỉnh góc hoặc độ nâng.
"""

from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, FiniteFloat
from pyproj.exceptions import CRSError, ProjError

from app.auth.deps import require_role
from app.core.config import Settings, get_settings
from app.drawing import pipeline
from app.infra import placement as pl
from app.infra import store
from app.infra.bridge import BridgeBuildError, build_bridge
from app.infra.ifc import MEDIA_TYPE, IfcExportError, build_ifc
from app.infra.models import Bridge, InfraModel
from app.infra.site_check import ClearanceReport, ClearanceRequest, check_site
from app.site import LocalSiteProvider

router = APIRouter(prefix="/drawing", tags=["drawing"])
_VIEW = [Depends(require_role("viewer"))]
_WRITE = [Depends(require_role("contributor"))]
_SETTINGS = Annotated[Settings, Depends(get_settings)]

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


def _solve(request: PlacementRequest) -> tuple[pl.Placement, PlacementResult]:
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
        result = PlacementResult(
            crs=placement.crs,
            rotation_deg=placement.rotation_deg,
            translation=placement.translation,
            lift_m=placement.lift_m,
            residual_m=placement.residual_m,
            anchor_lonlat=placement.to_lonlat(anchor),
            snapped=snapped,
        )
        return placement, result
    except (pl.PlacementError, CRSError, ProjError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/placement", dependencies=_VIEW)
def solve_placement(request: PlacementRequest) -> PlacementResult:
    return _solve(request)[1]


class InfraSaved(BaseModel):
    revision: str
    alignments: int
    structures: int


def _store(settings: Settings, key: str) -> pipeline.LocalStorage:
    local = pipeline.LocalStorage(settings.data_dir / "drawing")
    try:
        pipeline.project_for(local, key)
    except FileNotFoundError:
        raise HTTPException(404, "Không tìm thấy dự án.") from None
    return local


def _infra(local: pipeline.LocalStorage, key: str, *, placed: bool = False) -> InfraModel:
    try:
        return store.load(local, key, placed=placed)
    except FileNotFoundError:
        raise HTTPException(409, "Dự án chưa có mô hình hạ tầng.") from None


@router.put("/projects/{id}/infra", dependencies=_WRITE)
def put_infra(id: str, infra: InfraModel, settings: _SETTINGS) -> InfraSaved:
    """Tải mô hình hạ tầng làm bản thiết kế mới. Phép đặt cũ không còn áp dụng cho bản mới."""
    local = _store(settings, id)
    revision = store.save_design(local, id, infra)
    return InfraSaved(revision=revision, alignments=len(infra.alignments), structures=len(infra.structures))


@router.get("/projects/{id}/infra", dependencies=_VIEW)
def get_infra(id: str, settings: _SETTINGS, placed: bool = False) -> InfraModel:
    local = _store(settings, id)
    if placed and not store.has_placement(local, id):
        raise HTTPException(409, "Dự án chưa được đặt lên bản đồ.")
    return _infra(local, id, placed=placed)


@router.post("/projects/{id}/infra/placement", dependencies=_WRITE)
def place_infra(id: str, request: PlacementRequest, settings: _SETTINGS) -> PlacementResult:
    """Đặt bản thiết kế hiện hành lên bản đồ. Luôn tính từ bản thiết kế nên gọi lại không cộng dồn."""
    local = _store(settings, id)
    design = _infra(local, id)
    placement, result = _solve(request)
    store.save_placement(local, id, result.model_dump_json().encode(), pl.apply_placement(design, placement))
    return result


@router.get(
    "/projects/{id}/structures/{structure_id}/bridge.glb",
    dependencies=_VIEW,
    response_class=Response,
    responses={
        200: {
            "description": "GLB cầu theo trục Đông, Bắc, cao độ, mét. Dùng bản đã đặt nếu có.",
            "content": {"model/gltf-binary": {"schema": {"type": "string", "format": "binary"}}},
            "headers": {
                "X-Origin-Lon": {"schema": {"type": "number"}, "description": "Kinh độ WGS84."},
                "X-Origin-Lat": {"schema": {"type": "number"}, "description": "Vĩ độ WGS84."},
                "X-Origin-Height": {"schema": {"type": "number"}, "description": "Cao độ thiết kế (m)."},
                "X-Build-Warnings": {"schema": {"type": "string"}, "description": "Cảnh báo, ngăn bằng ' | ', mã hóa phần trăm UTF-8."},
            },
        }
    },
)
def get_bridge_glb(id: str, structure_id: str, settings: _SETTINGS, ground_m: float | None = None) -> Response:
    """`ground_m`: cao độ đất nền phẳng (m). Không có thì chỉ dựng bản mặt cầu và ghi cảnh báo."""
    local = _store(settings, id)
    infra = _infra(local, id, placed=store.has_placement(local, id))
    if not any(isinstance(s, Bridge) and s.id == structure_id for s in infra.structures):
        raise HTTPException(404, "Không tìm thấy kết cấu cầu.")
    try:
        build = build_bridge(infra, structure_id, ground=ground_m)
    except BridgeBuildError as exc:
        raise HTTPException(422, str(exc)) from exc
    lon, lat, height = build.origin
    return Response(
        build.glb,
        media_type="model/gltf-binary",
        headers={
            "X-Origin-Lon": str(lon),
            "X-Origin-Lat": str(lat),
            "X-Origin-Height": str(height),
            "X-Build-Warnings": quote(" | ".join(build.warnings)),
            "Access-Control-Expose-Headers": "X-Origin-Lon, X-Origin-Lat, X-Origin-Height, X-Build-Warnings",
        },
    )


@router.get(
    "/projects/{id}/infra.ifc",
    dependencies=_VIEW,
    response_class=Response,
    responses={
        200: {
            "description": "Mô hình hạ tầng dạng IFC 4.3 (IFC4X3_ADD2, STEP ISO 10303-21). Bản sơ bộ, cần kỹ sư kiểm tra.",
            "content": {MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}},
            "headers": {
                "X-Build-Warnings": {"schema": {"type": "string"}, "description": "Cảnh báo, ngăn bằng ' | ', mã hóa phần trăm UTF-8."},
            },
        }
    },
)
def get_infra_ifc(id: str, settings: _SETTINGS, placed: bool = False, ground_m: float | None = None) -> Response:
    """`placed`: dùng bản đã đặt lên bản đồ. `ground_m`: cao độ đất nền phẳng (m) để dựng trụ, mố, cầu dẫn."""
    local = _store(settings, id)
    if placed and not store.has_placement(local, id):
        raise HTTPException(409, "Dự án chưa được đặt lên bản đồ.")
    infra = _infra(local, id, placed=placed)
    try:
        built = build_ifc(infra, ground=ground_m, project_key=id)
    except IfcExportError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(
        built.data,
        media_type=MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{quote(id, safe="")}.ifc"',
            "X-Build-Warnings": quote(" | ".join(built.warnings)),
            "Access-Control-Expose-Headers": "X-Build-Warnings",
        },
    )


@router.post("/projects/{id}/clearance", dependencies=_VIEW)
def check_clearance(id: str, request: ClearanceRequest, settings: _SETTINGS) -> ClearanceReport:
    """Đo giao cắt giữa cầu (bản đã đặt) và hiện trạng. Chỉ là số đo hình học, không lưu gì."""
    local = _store(settings, id)
    infra = _infra(local, id)
    if not any(isinstance(s, Bridge) for s in infra.structures):
        raise HTTPException(409, "Mô hình hạ tầng chưa có cầu.")
    if not store.has_placement(local, id):
        raise HTTPException(409, "Hãy đặt cầu lên bản đồ trước khi kiểm giao cắt.")
    manifest = settings.drawing_site_manifest
    try:
        site = LocalSiteProvider(manifest) if manifest and request.use_site else None
        return check_site(_infra(local, id, placed=True), request, site)
    except (BridgeBuildError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
