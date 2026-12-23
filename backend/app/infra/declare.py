"""Khai báo cầu bằng biểu mẫu trên tuyến đang có của dự án.

Tuyến đã nằm ở tọa độ thật nên phép đặt là đồng nhất. Không có kích thước mặc định: thiếu trường nào thì
liệt kê trường đó. Bản khai báo được lưu cạnh `InfraModel` cùng phiên bản tuyến đã dùng, để biết cầu còn
khớp với tuyến hiện hành hay không.
"""

from datetime import datetime
from itertools import accumulate

import numpy as np
import trimesh
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from app.drawing.corridor import _COLORS, corridor_meshes
from app.drawing.geo import HeightSource, to_wgs84
from app.drawing.geometry import elev_at, point_at
from app.drawing.models import RoadModel
from app.infra.bridge import BridgeBuild, BridgeBuildError, _half, _section_at, build_bridge
from app.infra.models import (
    Abutment,
    Approach,
    Barrier,
    Bridge,
    Foundation,
    GirderShape,
    InfraModel,
    Pier,
    PierCap,
    Span,
    infra_from_road,
)

ALIGNMENT = "A1"
#: Mặt đường và mặt cầu trùng nhau. Nâng mặt đường để trình xem không nhấp nháy, chỉ dùng khi hiển thị.
DISPLAY_LIFT = 0.02
_EPS = 1e-6


class _Form(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SpanForm(_Form):
    """Ba trường đầu bắt buộc; thiếu thì lỗi 422 liệt kê rõ. Không có `shape` thì nhịp là khối đặc."""

    length: FiniteFloat | None = Field(None, description="Chiều dài nhịp (m).")
    girder_type: str = Field("", max_length=100, description="Loại dầm.")
    deck_depth: FiniteFloat | None = Field(None, description="Chiều cao kết cấu nhịp, mặt cầu tới đáy dầm (m).")
    shape: GirderShape | None = None


class PierForm(_Form):
    type: str = Field("", max_length=100)
    along: FiniteFloat | None = Field(None, description="Kích thước chân trụ dọc tuyến (m).")
    across: FiniteFloat | None = Field(None, description="Kích thước một cột ngang tuyến, là đường kính nếu trụ tròn (m).")
    columns: int = Field(1, ge=1, le=12)
    spacing: FiniteFloat | None = Field(None, description="Khoảng cách tim các cột (m).")
    round: bool = False
    cap: PierCap | None = None
    foundation: Foundation | None = None


class EndForm(_Form):
    """Mố hoặc cầu dẫn: loại và chiều dài dọc tuyến."""

    type: str = Field("", max_length=100)
    length: FiniteFloat | None = Field(None, description="Chiều dài dọc tuyến (m).")


class AbutmentForm(EndForm):
    foundation: Foundation | None = None


class BridgeForm(_Form):
    id: str = Field("", max_length=60)
    sta_from: FiniteFloat | None = Field(None, description="Lý trình đầu cầu (m).")
    spans: list[SpanForm] = Field(default=[], max_length=200)
    pier: PierForm | None = Field(None, description="Dùng chung cho mọi vị trí giữa hai nhịp.")
    abutment: AbutmentForm | None = Field(None, description="Dùng chung cho hai đầu cầu.")
    approach_start: EndForm | None = None
    approach_end: EndForm | None = None
    barrier: Barrier | None = Field(None, description="Lan can hai mép cầu và cầu dẫn.")
    ground_m: FiniteFloat | None = Field(None, description="Cao độ nền phẳng giả định (m).")
    assumed: bool = Field(False, description="Kích thước còn là số giả định, chưa phải số liệu thiết kế.")


class BridgeRecord(BaseModel):
    """Bản khai báo kèm nguồn gốc, lưu cùng phiên bản mô hình hạ tầng."""

    form: BridgeForm
    declared_by: str
    declared_at: datetime
    road_revision: str
    road_file: str


def _problems(form: BridgeForm) -> list[str]:
    missing: list[str] = []

    def positive(value: float | None, name: str) -> None:
        if value is None:
            missing.append(f"thiếu {name}")
        elif value <= 0:
            missing.append(f"{name} phải lớn hơn 0")

    def text(value: str, name: str) -> None:
        if not value.strip():
            missing.append(f"thiếu {name}")

    text(form.id, "mã cầu")
    if form.sta_from is None:
        missing.append("thiếu lý trình đầu cầu")
    if not form.spans:
        missing.append("thiếu danh sách nhịp")
    for i, span in enumerate(form.spans, 1):
        positive(span.length, f"chiều dài nhịp {i}")
        text(span.girder_type, f"loại dầm nhịp {i}")
        positive(span.deck_depth, f"chiều cao kết cấu nhịp {i}")
    if form.pier:
        text(form.pier.type, "loại trụ")
        positive(form.pier.along, "kích thước trụ dọc tuyến")
        positive(form.pier.across, "kích thước trụ ngang tuyến")
        if form.pier.columns > 1:
            positive(form.pier.spacing, "khoảng cách cột trụ")
    for end, name in (
        (form.abutment, "mố"), (form.approach_start, "cầu dẫn đầu"), (form.approach_end, "cầu dẫn cuối"),
    ):
        if end:
            text(end.type, f"loại {name}")
            positive(end.length, f"chiều dài {name}")
    return missing


def _bridge(form: BridgeForm) -> Bridge:
    start = form.sta_from
    # Cộng dồn để vị trí trụ khớp đúng mép nhịp mà bộ dựng dùng.
    joints = list(accumulate((s.length for s in form.spans), initial=start))
    end = joints[-1]
    approaches = []
    if form.approach_start:
        approaches.append(
            Approach(sta_from=start - form.approach_start.length, sta_to=start, type=form.approach_start.type.strip())
        )
    if form.approach_end:
        approaches.append(
            Approach(sta_from=end, sta_to=end + form.approach_end.length, type=form.approach_end.type.strip())
        )
    pier, abutment = form.pier, form.abutment
    return Bridge(
        id=form.id.strip(),
        alignment_id=ALIGNMENT,
        sta_from=start,
        sta_to=end,
        spans=[
            Span(length=s.length, girder_type=s.girder_type.strip(), deck_depth=s.deck_depth, shape=s.shape)
            for s in form.spans
        ],
        piers=[
            Pier(sta=s, type=pier.type.strip(), footprint=(pier.along, pier.across), columns=pier.columns,
                 spacing=pier.spacing, round=pier.round, cap=pier.cap, foundation=pier.foundation)
            for s in joints[1:-1]
        ] if pier else [],
        abutments=[
            Abutment(sta=s, type=abutment.type.strip(), length=abutment.length, foundation=abutment.foundation)
            for s in (start, end)
        ] if abutment else [],
        approaches=approaches,
        barrier=form.barrier,
    )


def extent(bridge: Bridge) -> tuple[float, float]:
    """Đoạn lý trình gồm cầu và cầu dẫn hai đầu."""
    return (
        min([bridge.sta_from, *(a.sta_from for a in bridge.approaches)]),
        max([bridge.sta_to, *(a.sta_to for a in bridge.approaches)]),
    )


def _check_road(road: RoadModel, bridge: Bridge) -> None:
    vertical, horizontal = road.alignment.vertical, road.alignment.horizontal
    if len(vertical) < 2:
        raise BridgeBuildError("Tuyến chưa có trắc dọc nên không biết cao độ mặt cầu. Hãy bổ sung trắc dọc rồi chạy lại.")
    if not road.typical_sections:
        raise BridgeBuildError("Tuyến chưa có mặt cắt ngang nên không biết bề rộng cầu. Hãy bổ sung mặt cắt rồi chạy lại.")
    if not horizontal:
        raise BridgeBuildError("Tuyến chưa có bình đồ.")
    first = max(road.alignment.start_station, vertical[0].sta)
    last = min(horizontal[-1].sta_start + horizontal[-1].length, vertical[-1].sta)
    low, high = extent(bridge)
    if low < first - _EPS or high > last + _EPS:
        what = "Cầu và cầu dẫn" if bridge.approaches else "Cầu"
        raise BridgeBuildError(
            f"{what} chiếm lý trình {low:.2f} đến {high:.2f} m, vượt ra ngoài tuyến ({first:.2f} đến {last:.2f} m)."
        )
    for sta in (bridge.sta_from, bridge.sta_to):
        if sum(_half(road, _section_at(road, sta), sta, side)[0] for side in ("left", "right")) <= 0:
            raise BridgeBuildError(f"Mặt cắt ngang tại lý trình {sta:g} không có bề rộng mặt đường.")


def declare(road: RoadModel, form: BridgeForm, *, note: str) -> tuple[InfraModel, BridgeBuild]:
    """Mô hình hạ tầng có đúng một cầu trên tuyến, đã dựng thử. Lỗi dữ liệu là `BridgeBuildError`."""
    problems = _problems(form)
    if problems:
        text = "; ".join(problems)
        raise BridgeBuildError(f"Chưa đủ số liệu để dựng cầu: {text}.")
    bridge = _bridge(form)
    _check_road(road, bridge)
    infra = infra_from_road(road.model_copy(deep=True), alignment_id=ALIGNMENT)
    infra.structures = [bridge]
    infra.source.warnings.append(f"Cầu {bridge.id}: {note}")
    build = build_bridge(infra, bridge.id, ground=form.ground_m)
    if len(bridge.spans) > 1 and not bridge.piers:
        build.warnings.insert(0, "Chưa khai báo trụ, các nhịp không có gối đỡ trong mô hình.")
    if not bridge.abutments:
        build.warnings.append("Chưa khai báo mố, mô hình không có mố.")
    return infra, build


def centerline(infra: InfraModel, bridge: Bridge, count: int = 9) -> list[tuple[float, float, float]]:
    """Kinh, vĩ độ và cao độ mặt cầu dọc tim, để trình xem đưa khung nhìn tới đúng cầu."""
    road = infra.road_view(bridge.alignment_id)

    def at(sta: float) -> tuple[float, float, float]:
        lon, lat = to_wgs84(road.project.crs, point_at(road, sta))
        return round(lon, 8), round(lat, 8), round(elev_at(road, sta), 3)

    return [at(s) for s in np.linspace(bridge.sta_from, bridge.sta_to, count).tolist()]


def road_glb(road: RoadModel, bridge: Bridge, dem: HeightSource | None, step: float) -> bytes:
    """Thân đường để xem cùng cầu: bỏ mái đất trong đoạn cầu và cầu dẫn, giữ mặt đường chạy suốt."""
    built = corridor_meshes(road, dem, step, no_taluy=extent(bridge))
    scene = trimesh.Scene()
    for name, mesh in built.meshes.items():
        if name != "taluy":
            mesh.apply_translation((0, 0, DISPLAY_LIFT))
        mesh.visual.vertex_colors = _COLORS[name]
        scene.add_geometry(mesh, geom_name=name, node_name=name)
    return scene.export(file_type="glb")
