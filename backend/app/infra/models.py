"""`InfraModel` v2 theo `docs/agents/ccr/CCR-001.md`.

Không có ngưỡng tiêu chuẩn nào ở đây. Các chuỗi kiểu (`role`, `girder_type`, `type`) là chuỗi
tự do, chưa khóa enum, vì danh mục loại kết cấu cần chuyên gia xác nhận.
"""

import re
from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from app.drawing.models import Alignment, LineString, Position, Project, RoadModel, Source, TypicalSection

SCHEMA_VERSION = "2.0"
# Khóa nguồn gốc là đường dẫn tới trường, ví dụ `alignments[A1].horizontal[2].radius`.
_PATH = re.compile(r"[A-Za-z_]\w*(\[[^\[\]]+\])?(\.[A-Za-z_]\w*(\[[^\[\]]+\])?)*")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_UNCONFIRMED_METHODS = {"pdf_vector_text", "ocr", "vision_model"}

# `PositiveFinite` của pydantic vẫn nhận vô cực, nên khai báo riêng.
type PositiveFinite = Annotated[float, Field(gt=0, allow_inf_nan=False)]
type Method = Literal["xml", "dxf_entity", "pdf_vector_text", "ocr", "vision_model", "manual", "derived"]


class InfraProject(Project):
    vertical_datum: str | None = None
    standard_profile: str | None = None


class AlignmentEntry(BaseModel):
    id: str = Field(min_length=1)
    role: str
    road_class: str | None = None
    design_speed_kmh: int | None = None
    alignment: Alignment


class CrossSectionEntry(BaseModel):
    alignment_id: str
    section: TypicalSection


class BoxShape(BaseModel):
    """Dầm hộp. Mọi kích thước tính bằng mét, chiều cao lấy từ `deck_depth`."""

    kind: Literal["box"] = "box"
    top_width: PositiveFinite  # giữa hai mặt ngoài sườn, tại đáy bản trên
    bottom_width: PositiveFinite
    top_slab: PositiveFinite
    edge_slab: PositiveFinite  # bề dày mép cánh hẫng
    bottom_slab: PositiveFinite
    web: PositiveFinite  # đo theo phương ngang
    cells: int = Field(default=1, ge=1, le=8)


class BeamShape(BaseModel):
    """Các dầm chữ I song song liên kết với bản mặt cầu."""

    kind: Literal["beams"] = "beams"
    count: int = Field(ge=1, le=40)
    spacing: PositiveFinite
    slab: PositiveFinite
    top_flange: PositiveFinite
    top_thick: PositiveFinite
    web: PositiveFinite
    bottom_flange: PositiveFinite
    bottom_thick: PositiveFinite


type GirderShape = Annotated[BoxShape | BeamShape, Field(discriminator="kind")]


class Span(BaseModel):
    length: PositiveFinite
    girder_type: str
    deck_depth: PositiveFinite | None = None
    shape: GirderShape | None = None  # thiếu thì coi là khối đặc


class PierCap(BaseModel):
    along: PositiveFinite
    across: PositiveFinite
    depth: PositiveFinite


class Piles(BaseModel):
    rows: int = Field(ge=1, le=20)  # dọc tuyến
    columns: int = Field(ge=1, le=20)  # ngang tuyến
    spacing: PositiveFinite
    diameter: PositiveFinite
    length: PositiveFinite


class Foundation(BaseModel):
    along: PositiveFinite
    across: PositiveFinite
    depth: PositiveFinite
    cover: Annotated[float, Field(ge=0, allow_inf_nan=False)]  # từ mặt đất tới đỉnh bệ
    piles: Piles | None = None


class Rail(BaseModel):
    """Lan can thép trên gờ bê tông."""

    height: PositiveFinite  # tâm ống trên cùng, tính từ đỉnh gờ
    diameter: PositiveFinite
    post_spacing: PositiveFinite


class Barrier(BaseModel):
    height: PositiveFinite
    width: PositiveFinite
    rail: Rail | None = None


class Pier(BaseModel):
    sta: FiniteFloat
    type: str
    # Kích thước một cột. Trụ tròn lấy đường kính bằng số thứ hai.
    footprint: tuple[PositiveFinite, PositiveFinite] | None = None
    columns: int = Field(default=1, ge=1, le=12)
    spacing: PositiveFinite | None = None
    round: bool = False
    cap: PierCap | None = None
    foundation: Foundation | None = None


class Abutment(BaseModel):
    sta: FiniteFloat
    type: str
    # Chiều dài dọc tuyến, tâm đặt tại `sta`. Thiếu thì bộ dựng cầu bỏ qua mố và báo cảnh báo.
    length: PositiveFinite | None = None
    foundation: Foundation | None = None


class Approach(BaseModel):
    sta_from: FiniteFloat
    sta_to: FiniteFloat
    type: str


class Bridge(BaseModel):
    kind: Literal["bridge"] = "bridge"
    id: str = Field(min_length=1)
    alignment_id: str
    sta_from: FiniteFloat
    sta_to: FiniteFloat
    spans: list[Span]
    piers: list[Pier] = []
    abutments: list[Abutment] = []
    approaches: list[Approach] = []
    barrier: Barrier | None = None  # hai mép cầu và cầu dẫn

    @model_validator(mode="after")
    def _within_range(self) -> Self:
        if self.sta_to < self.sta_from:
            raise ValueError("sta_to phải không nhỏ hơn sta_from.")
        stations = [p.sta for p in self.piers] + [a.sta for a in self.abutments]
        if any(not self.sta_from <= s <= self.sta_to for s in stations):
            raise ValueError("Trụ và mố phải nằm trong đoạn cầu theo lý trình.")
        if any(a.sta_to < a.sta_from for a in self.approaches):
            raise ValueError("Đoạn cầu dẫn có sta_to nhỏ hơn sta_from.")
        return self


type Structure = Annotated[Bridge, Field(discriminator="kind")]


class SiteRef(BaseModel):
    id: str
    as_of: date | None = None


class Polygon(BaseModel):
    type: Literal["Polygon"]
    coordinates: list[list[Position]]


class Constraint(BaseModel):
    kind: str
    geometry: LineString | Polygon | None = None
    source_rule: str | None = None
    source: str | None = None


class Provenance(BaseModel):
    file_sha256: str
    page: int | None = Field(default=None, ge=1)
    layer: str | None = None
    line: int | None = Field(default=None, ge=1)
    bbox: tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat] | None = None
    method: Method
    raw: str
    confidence: float = Field(ge=0, le=1)
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None

    @model_validator(mode="after")
    def _one_locator(self) -> Self:
        if not _SHA256.fullmatch(self.file_sha256):
            raise ValueError("file_sha256 phải là 64 ký tự hex thường.")
        if sum(v is not None for v in (self.page, self.layer, self.line)) != 1:
            raise ValueError("Cần đúng một trong page, layer, line.")
        if (self.confirmed_by is None) != (self.confirmed_at is None):
            raise ValueError("confirmed_by và confirmed_at phải đi cùng nhau.")
        return self

    @property
    def unconfirmed(self) -> bool:
        """Giá trị suy ra từ PDF, OCR hay mô hình thị giác chưa được người xác nhận thì không đủ căn cứ kết luận."""
        return self.method in _UNCONFIRMED_METHODS and self.confirmed_by is None


class InfraModel(BaseModel):
    schema_version: Literal["2.0"] = SCHEMA_VERSION
    project: InfraProject
    alignments: list[AlignmentEntry]
    cross_sections: list[CrossSectionEntry] = []
    structures: list[Structure] = []
    site_refs: list[SiteRef] = []
    constraints: list[Constraint] = []
    source: Source
    provenance: dict[str, Provenance] = {}

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        ids = [a.id for a in self.alignments]
        if len(set(ids)) != len(ids):
            raise ValueError("Mã tuyến bị trùng.")
        known = set(ids)
        for entry in self.cross_sections:
            if entry.alignment_id not in known:
                raise ValueError(f"Mặt cắt tham chiếu tuyến không có: {entry.alignment_id}.")
        structure_ids = [s.id for s in self.structures]
        if len(set(structure_ids)) != len(structure_ids):
            raise ValueError("Mã kết cấu bị trùng.")
        for structure in self.structures:
            if structure.alignment_id not in known:
                raise ValueError(f"Kết cấu {structure.id} tham chiếu tuyến không có: {structure.alignment_id}.")
        for path in self.provenance:
            if not _PATH.fullmatch(path):
                raise ValueError(f"Khóa nguồn gốc không phải đường dẫn trường hợp lệ: {path!r}.")
        return self

    def unconfirmed_paths(self) -> list[str]:
        """Các trường có giá trị chưa xác nhận. Luật dùng chúng phải ra `insufficient_data`."""
        return sorted(path for path, p in self.provenance.items() if p.unconfirmed)

    def road_view(self, alignment_id: str) -> RoadModel:
        """Cắt một tuyến ra dạng `RoadModel` cũ để các module hiện có dùng tiếp."""
        entry = next((a for a in self.alignments if a.id == alignment_id), None)
        if entry is None:
            raise KeyError(alignment_id)
        base = self.project.model_dump(include=set(Project.model_fields))
        if entry.road_class is not None:
            base["road_class"] = entry.road_class
        if entry.design_speed_kmh is not None:
            base["design_speed_kmh"] = entry.design_speed_kmh
        return RoadModel(
            project=Project(**base),
            alignment=entry.alignment,
            typical_sections=[c.section for c in self.cross_sections if c.alignment_id == alignment_id],
            source=self.source,
        )


def infra_from_road(road: RoadModel, *, alignment_id: str = "A1", role: str = "main") -> InfraModel:
    """Một `RoadModel` cũ thành `InfraModel` có đúng một tuyến và không có kết cấu."""
    return InfraModel(
        project=InfraProject(**road.project.model_dump()),
        alignments=[AlignmentEntry(id=alignment_id, role=role, alignment=road.alignment)],
        cross_sections=[CrossSectionEntry(alignment_id=alignment_id, section=s) for s in road.typical_sections],
        source=road.source,
    )
