from itertools import pairwise
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

# Các loại mặt đường của Bảng 5, QCVN 07-4:2023/BXD.
type Surface = Literal["be_tong", "be_tong_lap_ghep", "nhua_khac", "lat_da", "da_dam"]
SURFACES: dict[str, str] = {
    "be_tong": "bê tông nhựa, bê tông xi măng", "be_tong_lap_ghep": "bê tông xi măng lắp ghép",
    "nhua_khac": "nhựa loại khác", "lat_da": "lát đá tốt, phẳng", "da_dam": "đá dăm, cấp phối",
}

# Loại đường đô thị ở Bảng 3, QCVN 07-4:2023/BXD, trừ đường xe đạp và đường đi bộ.
type Street = Literal[
    "cao_toc_do_thi", "truc_chinh", "chinh_do_thi", "lien_khu_vuc", "chinh_khu_vuc", "khu_vuc", "phan_khu_vuc", "nhom_nha_o"
]
STREETS: dict[str, str] = {
    "cao_toc_do_thi": "đường cao tốc đô thị", "truc_chinh": "đường trục chính đô thị", "chinh_do_thi": "đường chính đô thị",
    "lien_khu_vuc": "đường liên khu vực", "chinh_khu_vuc": "đường chính khu vực", "khu_vuc": "đường khu vực",
    "phan_khu_vuc": "đường phân khu vực", "nhom_nha_o": "đường nhóm nhà ở, đường cụt",
}


class Project(BaseModel):
    name: str
    crs: str
    design_speed_kmh: int
    road_class: str
    terrain: str
    # Người dùng khai; None là chưa biết, không được tự đoán.
    surface: Surface | None = None
    street: Street | None = None


class ProjectSettings(BaseModel):
    """Phần khai báo sửa được sau khi tạo dự án. Tên và hệ tọa độ thì không: bản vẽ đã đọc theo hệ tọa độ đó."""

    model_config = ConfigDict(extra="forbid")

    design_speed_kmh: int = Field(ge=20, le=120)
    road_class: Literal["cao_toc", "do_thi"]
    terrain: Literal["dong_bang", "doi", "nui"]
    surface: Surface | None
    street: Street | None


def with_settings[P: Project](target: P, project: Project) -> P:
    """Chép phần khai báo hiện hành của dự án sang mô hình đã lưu từ trước."""
    return target.model_copy(update={name: getattr(project, name) for name in ProjectSettings.model_fields})


def same_settings(a: Project, b: Project) -> bool:
    return all(getattr(a, name) == getattr(b, name) for name in ProjectSettings.model_fields)


class HorizontalElement(BaseModel):
    sta_start: FiniteFloat
    length: FiniteFloat


class Line(HorizontalElement):
    type: Literal["line"]
    start: tuple[FiniteFloat, FiniteFloat]
    bearing_deg: FiniteFloat


class Spiral(HorizontalElement):
    type: Literal["spiral"]
    A: FiniteFloat


class Arc(HorizontalElement):
    type: Literal["arc"]
    radius: FiniteFloat
    dir: Literal["left", "right"]


type Horizontal = Annotated[Line | Spiral | Arc, Field(discriminator="type")]


class VerticalPoint(BaseModel):
    sta: FiniteFloat
    elev: FiniteFloat
    curve_length: FiniteFloat | None = None
    curve_type: str | None = None


class Superelevation(BaseModel):
    sta: FiniteFloat
    left_pct: FiniteFloat
    right_pct: FiniteFloat


class Alignment(BaseModel):
    start_station: FiniteFloat
    horizontal: list[Horizontal]
    vertical: list[VerticalPoint]
    superelevation: list[Superelevation]


class SectionElement(BaseModel):
    name: str
    side: Literal["left", "right", "both", "center"]
    count: int | None = None
    width: FiniteFloat
    # Bề rộng tại `sta_to` khi dải đổi đều dọc đoạn; None là không đổi.
    width_end: FiniteFloat | None = None
    slope_pct: FiniteFloat | None = None

    def narrowest(self) -> float:
        return self.width if self.width_end is None else min(self.width, self.width_end)

    def steps(self) -> list[float]:
        """Bề rộng từng dải của MỘT phía, từ trong ra. Làn nằm giữa tim thì làn trong cùng chỉ góp một nửa khi số làn lẻ."""
        count = self.count or 1
        if self.side != "center":
            return [self.width] * count
        return ([self.width / 2] if count % 2 else []) + [self.width] * (count // 2)


class TypicalSection(BaseModel):
    sta_from: FiniteFloat
    sta_to: FiniteFloat
    elements: list[SectionElement]
    cut_slope: str
    fill_slope: str

    def one_way(self) -> bool:
        """Mọi làn đi một chiều, chia đều hai bên tim đường."""
        lanes = [e for e in self.elements if e.name == "lan_xe"]
        return bool(lanes) and all(e.side == "center" for e in lanes)

    def lanes(self) -> int | None:
        """Tổng số làn cả hai chiều; None khi chưa khai làn xe hoặc số làn."""
        lanes = [e for e in self.elements if e.name == "lan_xe"]
        if not lanes or any(e.count is None for e in lanes):
            return None
        return sum((e.count or 0) * (2 if e.side == "both" else 1) for e in lanes)

    def tapered(self) -> bool:
        return any(e.width_end is not None for e in self.elements)

    def at(self, sta: float) -> "TypicalSection":
        """Mặt cắt với bề rộng đúng tại một lý trình."""
        if not self.tapered():
            return self
        t = min(1.0, max(0.0, (sta - self.sta_from) / (self.sta_to - self.sta_from)))
        elements = [
            e if e.width_end is None
            else e.model_copy(update={"width": e.width + (e.width_end - e.width) * t, "width_end": None})
            for e in self.elements
        ]
        return self.model_copy(update={"elements": elements})


def section_warnings(sections: list[TypicalSection]) -> list[str]:
    """Chỗ khai mặt cắt điển hình trong tệp có thể nhầm: hai mặt cắt cùng phủ một đoạn, dốc ngang ngược dấu."""
    found = []
    ordered = sorted(sections, key=lambda s: s.sta_from)
    for a, b in pairwise(ordered):
        if a.sta_to - b.sta_from > 0.01:
            found.append(
                f"Hai mặt cắt ngang cùng khai cho đoạn từ {b.sta_from:.0f} đến {min(a.sta_to, b.sta_to):.0f} m. Luật xét cả "
                "hai, còn hình 3D chỉ vẽ một. Hãy kiểm tra tệp."
            )
            break
    for s in ordered:
        rising = {e.side for e in s.elements if e.name == "lan_xe" and (e.slope_pct or 0) > 0}
        if "both" in rising or {"left", "right"} <= rising:
            found.append(
                f"Mặt cắt từ {s.sta_from:.0f} đến {s.sta_to:.0f} m ghi dốc ngang dương ở cả hai bên, tức mặt đường cao dần ra "
                "mép và nước đọng ở giữa. Luật dốc ngang chỉ so độ lớn nên không bắt được. Hãy kiểm tra dấu."
            )
            break
    return found


class Source(BaseModel):
    file: str
    format: str
    warnings: list[str]


class RoadModel(BaseModel):
    project: Project
    alignment: Alignment
    typical_sections: list[TypicalSection]
    source: Source


type Severity = Literal["high", "medium", "low", "info"]
type Position = tuple[FiniteFloat, FiniteFloat] | tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class Measurement(BaseModel):
    value: FiniteFloat
    unit: str


class Requirement(Measurement):
    op: str


class Citation(BaseModel):
    doc: str
    clause: str
    table: str


class LineString(BaseModel):
    type: Literal["LineString"]
    coordinates: list[Position]


class Violation(BaseModel):
    id: str
    rule_id: str
    title: str
    severity: Severity
    sta_from: FiniteFloat
    sta_to: FiniteFloat
    measured: Measurement
    required: Requirement
    citation: Citation
    geometry: LineString
    explanation: str
    confidence: Literal["rule", "needs_review"]


type RuleMode = Literal["demo", "verified"]
type RuleStatus = Literal["pass", "fail", "not_applicable", "insufficient_data", "error"]
type Conclusion = Literal["no_basis", "partial", "complete"]


class RuleOutcome(BaseModel):
    """Kết quả của một luật trong một lần chạy: đạt, không đạt, không áp dụng, thiếu dữ liệu hoặc lỗi."""

    rule_id: str
    status: RuleStatus
    reason: str = ""
    findings: int = 0


def conclude(outcomes: list[RuleOutcome]) -> Conclusion:
    """Chỉ trả "complete" khi có luật đã đánh giá và không còn luật thiếu dữ liệu hay lỗi."""
    if not any(o.status in ("pass", "fail") for o in outcomes):
        return "no_basis"
    return "partial" if any(o.status in ("insufficient_data", "error") for o in outcomes) else "complete"
