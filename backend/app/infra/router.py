"""API đặt công trình: tính phép đặt từ hai điểm neo hoặc từ việc khớp vào tim đường hiện hữu.

Chỉ tính toán, không lưu gì. Giao diện dùng kết quả để đặt và xoay công trình, rồi gọi lại khi người dùng
chỉnh góc hoặc độ nâng.
"""

import json
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, FiniteFloat
from pyproj.exceptions import CRSError, ProjError
from rasterio.errors import RasterioIOError
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user, has_role, require_role
from app.auth.models import User
from app.core.config import Settings, get_settings
from app.core.db import get_db, utcnow
from app.drawing import pipeline
from app.drawing.geo import DEFAULT_DEM, DEM, grid_convergence
from app.drawing.geometry import point_at
from app.drawing.models import RoadModel
from app.drawing.rules import ClearancePreset, SightLimit, load_clearances, load_sight
from app.drawing.sketch import require_metric_crs
from app.infra import brief as briefs
from app.infra import export, store
from app.infra import placement as pl
from app.infra.bridge import BridgeBuildError, bridge_meshes, build_bridge
from app.infra.declare import BridgeForm, BridgeRecord, centerline, declare, road_glb
from app.infra.ifc import MEDIA_TYPE, IfcExportError, build_ifc
from app.infra.long_section import LongSection, long_section, long_section_dxf
from app.infra.models import Bridge, InfraModel
from app.infra.section import CrossSection, cross_section, section_dxf
from app.infra.sight import SightRecord, SightReport, SightRequest, check_sight, inputs_sha256
from app.infra.site_check import ClearanceRecord, ClearanceReport, ClearanceRequest, check_site
from app.infra.span_options import SpanOptions, SpanOptionsRequest, find_layouts
from app.infra.strength import StrengthInput, StrengthResult, estimate
from app.infra.studio import StudioModel, studio_model
from app.infra.words import CommandError, CommandResult, ask_ai, read_command
from app.llm.base import FakeLLM, LLMError, LLMUnavailable
from app.llm.personal import provider_for
from app.site import LocalSiteProvider

router = APIRouter(prefix="/drawing", tags=["drawing"])
_VIEW = [Depends(require_role("viewer"))]
_WRITE = [Depends(require_role("contributor"))]
_SETTINGS = Annotated[Settings, Depends(get_settings)]
_GROUND = Annotated[FiniteFloat | None, Query()]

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
    try:
        require_metric_crs(infra.project)
    except (ValueError, CRSError) as exc:
        raise HTTPException(422, f"Hệ tọa độ của mô hình không hợp lệ: {exc}") from exc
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
    try:
        revision = store.current(local, id)
        design = store.load(local, id, revision=revision)
    except FileNotFoundError:
        raise HTTPException(409, "Dự án chưa có mô hình hạ tầng.") from None
    placement, result = _solve(request)
    store.save_placement(local, id, revision, result.model_dump_json().encode(), pl.apply_placement(design, placement))
    return result


class BridgeState(BaseModel):
    """Cầu hiện hành của dự án. Mọi trường rỗng khi dự án chưa có cầu."""

    bridges: list[str] = []
    placed: bool = False
    declaration: BridgeRecord | None = None  # None: cầu đến từ tệp JSON
    road_changed: bool = False  # tuyến đã có phiên bản khác với phiên bản lúc khai báo
    note: str | None = None


class BridgeDeclared(BridgeState):
    revision: str
    sta_from: float
    sta_to: float
    parts: dict[str, int]
    warnings: list[str]


def _road_revision(local: pipeline.LocalStorage, key: str) -> str | None:
    try:
        return pipeline.current(local, key)
    except FileNotFoundError:
        return None


def _state(local: pipeline.LocalStorage, key: str) -> BridgeState:
    try:
        infra = store.load(local, key)
    except FileNotFoundError:
        return BridgeState()
    record = store.declaration(local, key)
    changed = record is not None and record.road_revision != _road_revision(local, key)
    return BridgeState(
        bridges=[s.id for s in infra.structures if isinstance(s, Bridge)],
        placed=store.has_placement(local, key),
        declaration=record,
        road_changed=changed,
        note=(
            f"Tuyến đã đổi sau khi khai báo cầu. Cầu đang hiện thuộc phiên bản tuyến {record.road_revision[:8]} "
            f"({record.road_file}). Hãy kiểm tra số liệu và dựng lại cầu trên tuyến hiện hành."
            if changed
            else None
        ),
    )


def _stale(local: pipeline.LocalStorage, key: str) -> list[str]:
    """Lời báo tuyến đã đổi sau khi khai báo cầu; mọi kết quả dựng từ cầu cũ phải kèm theo."""
    note = _state(local, key).note
    return [note] if note else []


@router.get("/projects/{id}/infra/bridge", dependencies=_VIEW)
def get_bridge(id: str, settings: _SETTINGS) -> BridgeState:
    """Cầu đang có, số liệu đã khai báo và việc tuyến có đổi từ lúc khai báo hay không."""
    return _state(_store(settings, id), id)


@router.post("/projects/{id}/infra/bridge", dependencies=_WRITE)
def declare_bridge(
    id: str, form: BridgeForm, settings: _SETTINGS, user: Annotated[User, Depends(get_current_user)]
) -> BridgeDeclared:
    """Dựng cầu trên tuyến của kết quả hiện hành và đặt luôn đúng tọa độ của tuyến.

    Thay mô hình hạ tầng hiện hành của dự án; bản cũ vẫn còn trong kho. Không kích thước nào có giá trị
    mặc định. Thiếu `ground_m` thì chỉ dựng được bản mặt cầu.
    """
    local = _store(settings, id)
    try:
        road_revision = pipeline.current(local, id)
        road = pipeline.result_for(local, id).model
    except FileNotFoundError:
        raise HTTPException(409, "Chưa có kết quả xử lý bản vẽ. Hãy chạy kiểm tra tuyến trước.") from None
    record = BridgeRecord(
        form=form, declared_by=user.username, declared_at=utcnow(), road_revision=road_revision,
        road_file=road.source.file,
    )
    note = (
        f"do {user.username} khai báo bằng biểu mẫu lúc {record.declared_at:%Y-%m-%d %H:%M} UTC trên phiên bản tuyến "
        f"{road_revision} ({road.source.file}). {"Kích thước là số giả định. " if form.assumed else ""}Chưa tính kết cấu, chưa kiểm khả năng chịu lực."
    )
    try:
        infra, build = declare(road, form, note=note)
    except (BridgeBuildError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    bridge = infra.structures[0]
    placement = pl.Placement(infra.project.crs, 0.0, (0.0, 0.0))
    result = PlacementResult(
        crs=placement.crs, rotation_deg=0, translation=(0, 0), lift_m=0, residual_m=0,
        anchor_lonlat=placement.to_lonlat(point_at(road, bridge.sta_from)),
    )
    revision = store.save_design(
        local, id, infra, record=record,
        placement=(result.model_dump_json().encode(), pl.apply_placement(infra, placement)),
    )
    return BridgeDeclared(
        **_state(local, id).model_dump(), revision=revision, sta_from=bridge.sta_from, sta_to=bridge.sta_to,
        parts=build.parts, warnings=build.warnings,
    )


def _road(local: pipeline.LocalStorage, key: str) -> RoadModel:
    try:
        return pipeline.result_for(local, key).model
    except FileNotFoundError:
        raise HTTPException(409, "Chưa có kết quả xử lý bản vẽ. Hãy chạy kiểm tra tuyến trước.") from None


def _draft(settings: Settings, key: str, form: BridgeForm | None) -> tuple[InfraModel, Bridge, float | None, list[str]]:
    """Cầu nháp dựng từ biểu mẫu trên tuyến hiện hành, hoặc cầu đã lưu khi không gửi biểu mẫu. Không ghi gì."""
    local = _store(settings, key)
    if form is not None:
        try:
            infra, _ = declare(_road(local, key), form, note="bản nháp")
        except (BridgeBuildError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return infra, infra.structures[0], form.ground_m, []
    infra = _infra(local, key, placed=store.has_placement(local, key))
    bridge = next((s for s in infra.structures if isinstance(s, Bridge)), None)
    if bridge is None:
        raise HTTPException(409, "Dự án chưa có cầu.")
    record = store.declaration(local, key)
    return infra, bridge, record.form.ground_m if record else None, _stale(local, key)


class BridgeVersion(BaseModel):
    revision: str
    current: bool
    declared_by: str
    declared_at: datetime
    form: BridgeForm


@router.get("/projects/{id}/infra/bridge/versions", dependencies=_VIEW)
def bridge_versions(id: str, settings: _SETTINGS) -> list[BridgeVersion]:
    """Tối đa 30 lần lưu gần nhất của cầu khai báo bằng biểu mẫu, mới nhất trước."""
    return [
        BridgeVersion(revision=revision, current=now, **record.model_dump(include={"declared_by", "declared_at", "form"}))
        for revision, now, record in store.declarations(_store(settings, id), id)[:30]
    ]


@router.post("/projects/{id}/infra/bridge/preview", dependencies=_VIEW)
def preview_bridge(id: str, settings: _SETTINGS, form: BridgeForm | None = None) -> StudioModel:
    """Mô hình cho Xưởng 3D. Có biểu mẫu thì dựng nháp trên tuyến hiện hành và không lưu; không thì lấy cầu đã lưu."""
    infra, bridge, ground, notes = _draft(settings, id, form)
    try:
        return studio_model(infra, bridge.id, ground, notes)
    except (ValueError, ProjError) as exc:
        raise HTTPException(422, str(exc)) from exc


class StrengthRequest(BaseModel):
    form: BridgeForm | None = None
    given: StrengthInput


@router.post("/projects/{id}/infra/bridge/strength", dependencies=_VIEW)
def bridge_strength(id: str, request: StrengthRequest, settings: _SETTINGS) -> StrengthResult:
    """Ước tính sơ bộ võng và mô men của kết cấu nhịp. Không kết luận đạt hay không đạt."""
    infra, bridge, _, _ = _draft(settings, id, request.form)
    try:
        return estimate(infra, bridge, request.given)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/projects/{id}/infra/bridge/spans", dependencies=_VIEW)
def bridge_span_options(id: str, request: SpanOptionsRequest, settings: _SETTINGS) -> SpanOptions:
    """Khối lượng của nhiều cách chia nhịp, giữ hai đầu cầu và mặt đường. Không lưu, không kết luận đủ chịu lực."""
    local = _store(settings, id)
    try:
        return find_layouts(_road(local, id), request)
    except (BridgeBuildError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


class BriefText(BaseModel):
    text: str = Field(min_length=1, max_length=500)


@router.post("/brief", dependencies=_VIEW)
def brief(
    request: BriefText, settings: _SETTINGS, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(get_current_user)],
) -> briefs.Brief:
    """Đọc câu mô tả cầu vượt mới thành số liệu. Không tạo dự án. AI chỉ được gọi khi bộ đọc câu còn phần chưa hiểu."""
    try:
        first = briefs.read_brief(request.text)
    except CommandError as exc:
        raise HTTPException(422, str(exc)) from exc
    llm = provider_for(settings, user.id, db) if first.unread else None
    if llm is None or isinstance(llm, FakeLLM):
        return first
    try:
        return briefs.ask_ai(llm, request.text, first, model=settings.llm_model_judge)
    except LLMError:
        return first  # phần chưa hiểu vẫn được liệt kê cho người dùng


@router.post("/brief/plan", dependencies=_VIEW)
def brief_plan(request: briefs.BriefRequest) -> briefs.BriefPlan:
    """Trắc dọc và cầu nháp từ số liệu đã xem lại. Không lưu; chưa đủ hai điểm thì chỉ báo chiều dài cần có."""
    try:
        return briefs.make_plan(request)
    except (ValueError, CRSError, ProjError) as exc:
        raise HTTPException(422, str(exc)) from exc


class CommandRequest(BaseModel):
    form: BridgeForm
    text: str = Field(min_length=1, max_length=500)


@router.post("/projects/{id}/infra/bridge/command", dependencies=_VIEW)
def bridge_command(
    id: str, request: CommandRequest, settings: _SETTINGS, db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
) -> CommandResult:
    """Sửa bản nháp bằng câu tiếng Việt. Chỉ trả biểu mẫu mới, không lưu. AI chỉ được gọi khi bộ đọc câu không hiểu."""
    _store(settings, id)
    try:
        result = read_command(request.form, request.text)
    except CommandError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not result.unread:
        return result
    llm = provider_for(settings, user.id, db)
    if isinstance(llm, FakeLLM):
        return result
    try:
        return ask_ai(llm, request.form, request.text, model=settings.llm_model_judge)
    except LLMUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/projects/{id}/infra/bridge/export", dependencies=_VIEW, response_class=Response,
             responses={200: {"content": {t: {"schema": {"type": "string", "format": "binary"}} for t in (export.STL, export.THREEMF, export.STEP)}}})
def export_bridge(
    id: str, format: Literal["stl", "3mf", "step"], settings: _SETTINGS, form: BridgeForm | None = None,
    scale: Annotated[float, Query(ge=1, le=10_000, allow_inf_nan=False)] = 200,
) -> Response:
    """STL và 3MF thu nhỏ theo `1:scale`, tính bằng mm. STEP giữ kích thước thật, bỏ qua `scale`."""
    infra, bridge, ground, _ = _draft(settings, id, form)
    try:
        pieces = bridge_meshes(infra, bridge.id, ground=ground).pieces
    except (ValueError, ProjError) as exc:
        raise HTTPException(422, str(exc)) from exc
    if format == "step":
        if sum(len(p.mesh.faces) for p in pieces) > export.MAX_STEP_FACES:
            raise HTTPException(422, "Cầu có quá nhiều chi tiết nhỏ để xuất STEP. Hãy bỏ cột lan can hoặc bớt cọc, hoặc tải 3MF.")
        data, media = export.to_step(pieces, f"Cầu {bridge.id}"), export.STEP
    else:
        make, media = (export.to_stl, export.STL) if format == "stl" else (export.to_3mf, export.THREEMF)
        data = make(pieces, scale)
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="cau.{format}"'})


@router.get("/projects/{id}/infra/road.glb", dependencies=_VIEW, response_class=Response,
            responses={200: {"content": {"model/gltf-binary": {"schema": {"type": "string", "format": "binary"}}}}})
def get_road_beside_bridge(id: str, settings: _SETTINGS) -> Response:
    """Thân đường để xem cùng cầu đã khai báo, không có mái đất trong đoạn cầu. Cùng gốc với `bridge.glb`.

    Mặt đường được nâng 2 cm để không trùng mặt cầu khi hiển thị; đừng dùng tệp này để đo cao độ.
    """
    local = _store(settings, id)
    state = _state(local, id)
    if state.declaration is None or state.road_changed:
        raise HTTPException(409, "Dự án chưa có cầu khai báo trên tuyến hiện hành.")
    infra = _infra(local, id)
    bridge = infra.structures[0]
    road = infra.road_view(bridge.alignment_id)
    try:
        dem = DEM(settings.drawing_dem_path or DEFAULT_DEM)
    except (RasterioIOError, OSError, ValueError):
        dem = None
    step = max(5, sum(e.length for e in road.alignment.horizontal) / 50_000)
    return Response(road_glb(road, bridge, dem, step), media_type="model/gltf-binary")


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
                "X-Grid-Convergence": {"schema": {"type": "number"}, "description": "Phương vị thật của trục Bắc lưới chiếu (độ)."},
                "X-Bridge-Line": {"schema": {"type": "string"}, "description": "Tim cầu, JSON gồm các điểm [kinh độ, vĩ độ, cao độ]."},
                "X-Build-Warnings": {"schema": {"type": "string"}, "description": "Cảnh báo, ngăn bằng ' | ', mã hóa phần trăm UTF-8."},
            },
        }
    },
)
def get_bridge_glb(id: str, structure_id: str, settings: _SETTINGS, ground_m: _GROUND = None) -> Response:
    """`ground_m`: cao độ đất nền phẳng (m). Không có thì chỉ dựng bản mặt cầu và ghi cảnh báo."""
    local = _store(settings, id)
    infra = _infra(local, id, placed=store.has_placement(local, id))
    if not any(isinstance(s, Bridge) and s.id == structure_id for s in infra.structures):
        raise HTTPException(404, "Không tìm thấy kết cấu cầu.")
    try:
        build = build_bridge(infra, structure_id, ground=ground_m)
    except (ValueError, ProjError) as exc:
        raise HTTPException(422, str(exc)) from exc
    lon, lat, height = build.origin
    bridge = next(s for s in infra.structures if s.id == structure_id)
    return Response(
        build.glb,
        media_type="model/gltf-binary",
        headers={
            "X-Origin-Lon": str(lon),
            "X-Origin-Lat": str(lat),
            "X-Origin-Height": str(height),
            "X-Grid-Convergence": str(grid_convergence(infra.project.crs, (lon, lat))),
            "X-Bridge-Line": json.dumps(centerline(infra, bridge)),
            "X-Build-Warnings": quote(" | ".join(_stale(local, id) + build.warnings)),
            "Access-Control-Expose-Headers": "X-Origin-Lon, X-Origin-Lat, X-Origin-Height, X-Grid-Convergence, "
            "X-Bridge-Line, X-Build-Warnings",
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
def get_infra_ifc(id: str, settings: _SETTINGS, placed: bool = False, ground_m: _GROUND = None) -> Response:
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
            "X-Build-Warnings": quote(" | ".join(_stale(local, id) + built.warnings)),
            "Access-Control-Expose-Headers": "X-Build-Warnings",
        },
    )


def _placed_bridge(local: pipeline.LocalStorage, key: str, structure: str) -> tuple[RoadModel, Bridge, list[str]]:
    infra = _infra(local, key, placed=store.has_placement(local, key))
    bridge = next((s for s in infra.structures if isinstance(s, Bridge) and s.id == structure), None)
    if bridge is None:
        raise HTTPException(404, "Không tìm thấy kết cấu cầu.")
    return infra.road_view(bridge.alignment_id), bridge, _stale(local, key)


def _cross_section(settings: Settings, key: str, sta: float, structure: str | None, ground_m: float | None) -> CrossSection:
    local = _store(settings, key)
    notes: list[str] = []
    bridge = None
    if structure is None:
        try:
            road = pipeline.result_for(local, key).model
        except FileNotFoundError:
            raise HTTPException(409, "Chưa có kết quả xử lý bản vẽ. Hãy chạy kiểm tra tuyến trước.") from None
    else:
        road, bridge, notes = _placed_bridge(local, key, structure)
    try:
        section = cross_section(road, sta, bridge, ground_m)
    except (ValueError, ProjError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return section.model_copy(update={"warnings": notes + section.warnings})


@router.get("/projects/{id}/cross-section", dependencies=_VIEW)
def get_cross_section(
    id: str, sta: FiniteFloat, settings: _SETTINGS, structure: str | None = None, ground_m: _GROUND = None
) -> CrossSection:
    """Mặt cắt ngang tính từ mô hình. Có `structure` thì kèm bản mặt cầu, trụ, mố và cầu dẫn tại lý trình đó."""
    return _cross_section(settings, id, sta, structure, ground_m)


@router.get("/projects/{id}/cross-section.dxf", dependencies=_VIEW, response_class=Response,
            responses={200: {"content": {"image/vnd.dxf": {"schema": {"type": "string", "format": "binary"}}}}})
def get_cross_section_dxf(
    id: str, sta: FiniteFloat, settings: _SETTINGS, structure: str | None = None, ground_m: _GROUND = None
) -> Response:
    """Như trên, dạng DXF tỉ lệ 1:1 (mét)."""
    data = section_dxf(_cross_section(settings, id, sta, structure, ground_m))
    return Response(data, media_type="image/vnd.dxf",
                    headers={"Content-Disposition": f'attachment; filename="mat-cat-{sta:.2f}.dxf"'})


def _long_section(settings: Settings, key: str, structure: str, offset: float, ground_m: float | None) -> LongSection:
    road, bridge, notes = _placed_bridge(_store(settings, key), key, structure)
    try:
        section = long_section(road, bridge, ground_m, offset)
    except (ValueError, ProjError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return section.model_copy(update={"warnings": notes + section.warnings})


@router.get("/projects/{id}/bridge-section", dependencies=_VIEW)
def get_bridge_section(
    id: str, structure: str, settings: _SETTINGS, offset: FiniteFloat = 0, ground_m: _GROUND = None
) -> LongSection:
    """Mặt cắt dọc cầu trải phẳng theo lý trình, cách tim `offset` mét (dương bên phải)."""
    return _long_section(settings, id, structure, offset, ground_m)


@router.get("/projects/{id}/bridge-section.dxf", dependencies=_VIEW, response_class=Response,
            responses={200: {"content": {"image/vnd.dxf": {"schema": {"type": "string", "format": "binary"}}}}})
def get_bridge_section_dxf(
    id: str, structure: str, settings: _SETTINGS, offset: FiniteFloat = 0, ground_m: _GROUND = None
) -> Response:
    """Như trên, dạng DXF tỉ lệ 1:1 (mét)."""
    data = long_section_dxf(_long_section(settings, id, structure, offset, ground_m))
    return Response(data, media_type="image/vnd.dxf", headers={"Content-Disposition": 'attachment; filename="cat-doc-cau.dxf"'})


type _SightInputs = tuple[RoadModel, list[SightLimit], Bridge | None, list[str]]


def _sight_inputs(local: pipeline.LocalStorage, id: str) -> _SightInputs:
    """Tuyến, trị số, cầu và lời báo cầu cũ: mọi thứ phép đo tầm nhìn dùng ngoài số người dùng nhập."""
    road, bridge, notes = _road(local, id), None, []
    try:
        infra = store.load(local, id, placed=store.has_placement(local, id))
    except FileNotFoundError:
        infra = None  # chưa khai cầu
    if infra and (bridge := next((s for s in infra.structures if isinstance(s, Bridge)), None)):
        road, notes = infra.road_view(bridge.alignment_id), _stale(local, id)
    return road, load_sight(), bridge, notes


def _datum(local: pipeline.LocalStorage, id: str) -> str | None:
    """Mốc cao độ của thiết kế. Chỉ mô hình hạ tầng mới ghi; không có thì không so được với DEM."""
    try:
        return store.load(local, id, placed=store.has_placement(local, id)).project.vertical_datum
    except FileNotFoundError:
        return None


def last_sight(local: pipeline.LocalStorage, id: str) -> tuple[SightRecord, bool] | None:
    """Lần đo tầm nhìn gần nhất và việc nó còn khớp tuyến, cầu, trị số hiện tại hay không."""
    record = store.last_sight(local, id)
    return record and (record, record.inputs_sha256 == inputs_sha256(*_sight_inputs(local, id)))


@router.post("/projects/{id}/sight")
def measure_sight(
    id: str, request: SightRequest, settings: _SETTINGS, user: Annotated[User, Depends(require_role("viewer"))]
) -> SightReport:
    """Đo tầm nhìn dừng xe trên trắc dọc và bình đồ. Có cầu thì xét cả lan can cầu, có gói hiện trạng thì xét cả nhà.

    Lần đo của người có quyền sửa dự án được ghi lại để đưa vào báo cáo; người chỉ xem thì không ghi gì.
    """
    local = _store(settings, id)
    inputs = _sight_inputs(local, id)
    road, limits, bridge, notes = inputs
    try:
        manifest = settings.drawing_site_manifest
        report = check_sight(road, limits, request, bridge, LocalSiteProvider(manifest) if manifest else None, _datum(local, id))
    except (ValueError, ProjError) as exc:
        raise HTTPException(422, str(exc)) from exc
    report = report.model_copy(update={"notes": notes + report.notes, "saved": has_role(user, "contributor")})
    if report.saved:
        store.save_sight(local, id, SightRecord(
            measured_by=user.username, measured_at=utcnow(), inputs_sha256=inputs_sha256(*inputs), report=report,
        ))
    return report


@router.get("/clearance-presets", dependencies=_VIEW)
def clearance_presets() -> list[ClearancePreset]:
    """Tĩnh không tối thiểu trong quy chuẩn, chưa có kỹ sư duyệt. Người dùng chọn loại đường bên dưới."""
    return load_clearances()


@router.post("/projects/{id}/clearance")
def check_clearance(
    id: str, request: ClearanceRequest, settings: _SETTINGS, user: Annotated[User, Depends(require_role("viewer"))]
) -> ClearanceReport:
    """Đo giao cắt giữa cầu (bản đã đặt) và hiện trạng. Chỉ là số đo hình học.

    Lần kiểm của người có quyền sửa dự án được ghi lại để đưa vào báo cáo; người chỉ xem thì không ghi gì.
    """
    local = _store(settings, id)
    infra = _infra(local, id)
    if not any(isinstance(s, Bridge) for s in infra.structures):
        raise HTTPException(409, "Mô hình hạ tầng chưa có cầu.")
    try:
        revision, digest, placed = store.load_placed(local, id)
    except FileNotFoundError:
        raise HTTPException(409, "Hãy đặt cầu lên bản đồ trước khi kiểm giao cắt.") from None
    manifest = settings.drawing_site_manifest
    try:
        site = LocalSiteProvider(manifest) if manifest and request.use_site else None
        report = check_site(placed, request, site)
    except (ValueError, ProjError) as exc:
        raise HTTPException(422, str(exc)) from exc
    report.warnings[:0] = _stale(local, id)
    if has_role(user, "contributor"):
        report.saved = True
        store.save_clearance(local, id, revision, ClearanceRecord(
            checked_by=user.username, checked_at=utcnow(), placed_sha256=digest, request=request, report=report,
        ))
    return report
