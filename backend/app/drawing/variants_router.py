"""API đề xuất biến thể tuyến (G5). Tìm phương án không ghi gì; áp dụng thì tạo phiên bản mới."""

from collections.abc import Callable
from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user, require_role
from app.auth.models import User
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.drawing import pipeline
from app.drawing.buildings import (
    MAX_BUILDINGS,
    NOTE,
    Building,
    KnownBuildings,
    RouteBuildings,
    SearchArea,
    house_counter,
    pavement_m2,
    route_buildings,
    search_area,
    search_line,
    search_reach,
)
from app.drawing.earthwork import EARTHWORK_NOTE, Earthwork, earthwork
from app.drawing.geo import DEFAULT_DEM, DEM, alignment_geojson
from app.drawing.models import LineString, RoadModel, RuleMode
from app.drawing.optimize import Bounds, Proposal, search
from app.drawing.router import record_upload
from app.drawing.rules import load_rules, rules_path
from app.infra.hold import TOLERANCE, HeldBridge, held_bridges

router = APIRouter(prefix="/drawing", tags=["drawing"])
_SETTINGS = Annotated[Settings, Depends(get_settings)]
MAX_BUDGET = 1000


class Prices(BaseModel):
    """Đơn giá do người dùng nhập. Hệ thống không có đơn giá mặc định."""

    model_config = ConfigDict(extra="forbid")

    cut: FiniteFloat = Field(ge=0, le=1e9, description="Đào đất (đồng/m³).")
    fill: FiniteFloat = Field(ge=0, le=1e9, description="Đắp đất (đồng/m³).")
    surface: FiniteFloat = Field(0, ge=0, le=1e9, description="Mặt đường (đồng/m²).")

    @model_validator(mode="after")
    def _some(self) -> "Prices":
        if not (self.cut or self.fill):
            raise ValueError("Cần đơn giá đào hoặc đắp lớn hơn 0")
        return self


class VariantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    budget: int = Field(200, ge=1, le=MAX_BUDGET, description="Số lần chạy bộ luật tối đa.")
    bounds: Bounds = Field(default_factory=Bounds)
    mode: RuleMode = "demo"
    max_variants: int = Field(3, ge=1, le=10)
    houses: KnownBuildings | None = Field(None, description="Nhà quanh tuyến, để ưu tiên phương án chạm ít nhà.")
    prices: Prices | None = Field(None, description="Đơn giá, để ưu tiên phương án rẻ hơn khi số vi phạm như nhau.")


class VariantsResult(Proposal):
    project_id: str
    revision: str
    filename: str
    centerlines: list[LineString]  # tim tuyến WGS84 của từng phương án, cùng thứ tự với `variants`
    # Đào đắp sơ bộ của bản hiện tại và từng phương án; None khi thiếu địa hình hoặc mặt cắt.
    earthwork: Earthwork | None
    variant_earthworks: list[Earthwork | None]
    # Diện tích mặt đường (m²); None khi có đoạn thiếu mặt cắt.
    surface_m2: float | None
    variant_surfaces: list[float | None]
    # Để trình duyệt hỏi bản đồ nhà ở quanh: tim rút gọn của bản hiện tại rồi tới từng phương án, và bán kính (m).
    search_lines: list[LineString]
    search_reach_m: float
    bridge_revision: str | None = None  # phiên bản cầu lúc tìm; gửi lại khi áp dụng
    digest: str  # dấu của các phương án; gửi lại khi áp dụng
    variant_bridge_warnings: list[list[str]] = Field(default_factory=list)  # cầu bị xê dịch thế nào, theo từng phương án


class BuildingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: str = Field(description="Phiên bản đã dùng khi tìm phương án.")
    variants: list[RoadModel] = Field(default_factory=list, max_length=10)
    buildings: list[Building] = Field(max_length=MAX_BUILDINGS)


class BuildingsResult(BaseModel):
    current: RouteBuildings
    variants: list[RouteBuildings]  # cùng thứ tự với yêu cầu
    note: str = NOTE


class ApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: str = Field(description="Phiên bản đã dùng khi tìm phương án.")
    rank: int = Field(ge=1, le=10)
    request: VariantRequest = Field(default_factory=VariantRequest)
    bridge_revision: str | None = Field(None, description="Phiên bản cầu lúc tìm phương án.")
    digest: str | None = Field(None, description="Dấu của các phương án đã hiện. Có thì phải khớp mới áp dụng.")


class VariantApplied(BaseModel):
    project_id: str
    revision: str
    previous_revision: str
    filename: str


def _step(model: RoadModel) -> float:
    return max(5, sum(e.length for e in model.alignment.horizontal) / 50_000)


def _current(settings: Settings, key: str) -> tuple[pipeline.LocalStorage, str, RoadModel]:
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    try:
        pipeline.project_for(store, key)
    except FileNotFoundError:
        raise HTTPException(404, "Không tìm thấy dự án.") from None
    try:
        revision = pipeline.current(store, key)
    except FileNotFoundError:
        raise HTTPException(409, "Chưa tải lên bản vẽ.") from None
    if not pipeline.upload_info(store, key, revision).processable:
        raise HTTPException(422, "Tệp minh họa không chứa XML. Không tạo được biến thể.")
    try:
        return store, revision, pipeline.read_model(store, key, revision)
    except ValueError as exc:
        raise HTTPException(422, f"Không đọc được bản vẽ: {exc}") from exc


def _skip(model: RoadModel, bridges: list[HeldBridge]) -> list[tuple[float, float]]:
    return [b.stretch_on(model) for b in bridges]


def _cost(
    settings: Settings, model: RoadModel, prices: Prices, bridges: list[HeldBridge], *, fine: bool = False
) -> Callable[[RoadModel], float | None]:
    try:
        dem = DEM(settings.drawing_dem_path or DEFAULT_DEM)
    except (OSError, ValueError) as exc:
        raise ValueError("chưa có địa hình, nên chưa chọn được theo chi phí") from exc
    # Lúc tìm thì đo thưa cho nhanh; `fine` dùng đúng bước của bảng kết quả.
    step = 20 if fine else max(20, sum(e.length for e in model.alignment.horizontal) / 60)

    def cost(candidate: RoadModel) -> float | None:
        volume = earthwork(candidate, dem, step, _skip(candidate, bridges))
        area = pavement_m2(candidate) if prices.surface else 0
        if volume is None or area is None or volume.covered_m < 0.999 * volume.length_m:
            return None
        return volume.cut_m3 * prices.cut + volume.fill_m3 * prices.fill + area * prices.surface

    return cost


def _propose(
    settings: Settings, model: RoadModel, request: VariantRequest, bridge: str | None, bridges: list[HeldBridge]
) -> Proposal:
    bounds = request.bounds
    if request.prices and bridge:
        if not bridges:
            raise ValueError(
                "dự án có cầu nhưng cầu không khớp với tuyến đang xem, nên chưa biết phải giữ đoạn nào. "
                "Hãy dựng lại cầu bằng biểu mẫu trên tuyến này, hoặc bỏ chọn ưu tiên rẻ hơn"
            )
        # Hạ cầu thì đỡ đắp nhưng mất tĩnh không, mà bộ tìm không biết bên dưới có gì: giữ nguyên cầu.
        held = [s for b in bridges for s in b.stations()]
        bounds = bounds.model_copy(update={
            "fixed_stations": [*bounds.fixed_stations, *held],
            "fixed_tolerance_m": min(bounds.fixed_tolerance_m, TOLERANCE),
        })
    return search(
        model,
        load_rules(rules_path(model.project.road_class), allow_unverified=True),
        budget=request.budget,
        bounds=bounds,
        mode=request.mode,
        max_variants=request.max_variants,
        houses=house_counter(model, request.houses) if request.houses else None,
        cost=_cost(settings, model, request.prices, bridges) if request.prices else None,
        fine_cost=_cost(settings, model, request.prices, bridges, fine=True) if request.prices else None,
    )


def _digest(proposal: Proposal) -> str:
    """Dấu của đúng các phương án đã hiện, gồm cả thiết lập dự án nằm trong từng mô hình."""
    return sha256("\n".join(v.model.model_dump_json() for v in proposal.variants).encode()).hexdigest()


def _m(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def _bridge_notes(bridge: str | None, bridges: list[HeldBridge], held: bool) -> list[str]:
    if bridge and not bridges:
        return ["Cầu của dự án không khớp với tuyến đang xem, nên chưa kiểm được phương án có làm cầu xê dịch hay không."]
    notes = []
    for b in bridges:
        if held:
            notes.append(
                f"Giữ nguyên vị trí và cao độ của cầu {b.id} cùng cầu dẫn. Chi phí cầu không nằm trong phép so."
            )
        notes.append(f"Đào đắp không tính trong đoạn cầu {b.id} và cầu dẫn.")
    return notes


def _bridge_warnings(bridges: list[HeldBridge], model: RoadModel) -> list[str]:
    """Phương án đụng tới cầu thế nào. Cầu không tự đổi theo tuyến."""
    notes = []
    for b in bridges:
        plan, height = b.drift(model)
        if max(plan, height) > 2 * TOLERANCE:
            notes.append(
                f"Phương án này làm tim cầu {b.id} lệch tới {_m(plan)} m trên mặt bằng và {_m(height)} m về cao độ. "
                "Sau khi áp dụng, hãy dựng lại cầu rồi kiểm lại giao cắt và tĩnh không."
            )
        deck = b.station_on(model, b.deck)
        if abs(deck - b.deck) > TOLERANCE:
            notes.append(
                f"Lý trình đầu cầu {b.id} đổi từ {_m(b.deck)} thành {_m(deck)} m. Hãy nhập lý trình mới khi dựng lại cầu."
            )
    return notes


def _earthworks(
    settings: Settings, model: RoadModel, variants: list[RoadModel], bridges: list[HeldBridge]
) -> tuple[Earthwork | None, list[Earthwork | None]]:
    """Thiếu địa hình thì vẫn trả phương án, chỉ không có khối lượng."""
    if not variants:
        return None, []
    try:
        dem = DEM(settings.drawing_dem_path or DEFAULT_DEM)
        first, *rest = (earthwork(m, dem, skip=_skip(m, bridges)) for m in (model, *variants))
        return first, rest
    except (OSError, ValueError):
        return None, [None] * len(variants)


@router.post("/projects/{id}/variants", dependencies=[Depends(require_role("contributor"))])
def propose_variants(
    id: str,
    settings: _SETTINGS,
    request: Annotated[VariantRequest | None, Body()] = None,
) -> VariantsResult:
    """Tìm biến thể giảm vi phạm trên phiên bản bản vẽ mới nhất. Đề xuất để kỹ sư quyết định."""
    request = request or VariantRequest()
    store, revision, model = _current(settings, id)
    bridge, bridges = held_bridges(store, id, revision, model)
    try:
        proposal = _propose(settings, model, request, bridge, bridges)
    except ValueError as exc:
        raise HTTPException(422, f"Không tìm được phương án: {exc}") from exc
    lines = [alignment_geojson(v.model, _step(v.model))[0] for v in proposal.variants]
    before, after = _earthworks(settings, model, [v.model for v in proposal.variants], bridges)
    if before and not request.prices:
        proposal.notes.append(EARTHWORK_NOTE)
    proposal.notes.extend(_bridge_notes(bridge, bridges, bool(request.prices)))
    return VariantsResult(
        project_id=id,
        revision=revision,
        filename=model.source.file,
        centerlines=lines,
        earthwork=before,
        variant_earthworks=after,
        surface_m2=pavement_m2(model),
        variant_surfaces=[pavement_m2(v.model) for v in proposal.variants],
        search_lines=[search_line(m) for m in (model, *(v.model for v in proposal.variants))],
        search_reach_m=search_reach([model]),
        bridge_revision=bridge,
        digest=_digest(proposal),
        variant_bridge_warnings=[_bridge_warnings(bridges, v.model) for v in proposal.variants],
        **proposal.model_dump(),
    )


@router.get("/projects/{id}/variants/area", dependencies=[Depends(require_role("contributor"))])
def buildings_area(id: str, settings: _SETTINGS, shift: Annotated[float, Query(ge=0, le=500)] = 0) -> SearchArea:
    """Vùng cần hỏi bản đồ nhà trước khi tìm phương án dời đỉnh tới `shift` mét."""
    return search_area(_current(settings, id)[2], shift)


@router.post("/projects/{id}/variants/buildings", dependencies=[Depends(require_role("contributor"))])
def count_buildings(id: str, body: BuildingsRequest, settings: _SETTINGS) -> BuildingsResult:
    """Đếm nhà nằm trong hoặc sát mặt đường của bản hiện tại và từng phương án. Không ghi gì."""
    _, revision, model = _current(settings, id)
    if revision != body.revision:
        raise HTTPException(409, "Bản vẽ đã đổi sau khi tìm phương án. Hãy tìm lại phương án.")
    try:
        return BuildingsResult(
            current=route_buildings(model, body.buildings),
            variants=[route_buildings(v, body.buildings) for v in body.variants],
        )
    except ValueError as exc:
        raise HTTPException(422, f"Không đếm được nhà trên tuyến: {exc}") from exc


@router.post("/projects/{id}/variants/apply", status_code=201, dependencies=[Depends(require_role("contributor"))])
def apply_variant(
    id: str,
    body: ApplyRequest,
    settings: _SETTINGS,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
) -> VariantApplied:
    """Tạo phiên bản bản vẽ mới từ phương án người dùng chọn. Phiên bản cũ giữ nguyên, có thể quay lại.

    Máy chủ tính lại phương án từ bản gốc (tìm kiếm tất định) thay vì nhận hình học do trình duyệt gửi lên.
    """
    store, revision, model = _current(settings, id)
    if revision != body.revision:
        raise HTTPException(409, "Bản vẽ đã đổi sau khi tìm phương án. Hãy tìm lại phương án.")
    bridge, bridges = held_bridges(store, id, revision, model)
    if body.request.prices and bridge != body.bridge_revision:
        raise HTTPException(409, "Cầu đã đổi sau khi tìm phương án. Hãy tìm lại phương án.")
    try:
        proposal = _propose(settings, model, body.request, bridge, bridges)
    except ValueError as exc:
        raise HTTPException(422, f"Không tìm được phương án: {exc}") from exc
    if body.digest is not None and body.digest != _digest(proposal):
        raise HTTPException(409, "Thiết lập dự án đã đổi nên phương án không còn như lúc hiện. Hãy tìm lại phương án.")
    chosen = next((v for v in proposal.variants if v.rank == body.rank), None)
    if chosen is None:
        raise HTTPException(404, "Không có phương án với thứ hạng này.")
    name = f"phuong-an-{body.rank}.json"
    applied = chosen.model.model_copy(deep=True)
    applied.source.file = name
    applied.source.warnings.append(
        f"Phương án {body.rank} do hệ thống đề xuất từ {model.source.file}, {user.username} chọn áp dụng. "
        "Đề xuất dựa trên bộ luật demo chưa duyệt, cần kỹ sư kiểm tra."
    )
    data = applied.model_dump_json().encode()
    created = pipeline.upload(store, id, name, data, road_model=True)
    record_upload(db, store, id, created, name, data)
    return VariantApplied(project_id=id, revision=created, previous_revision=revision, filename=name)
