"""Số liệu người dùng khai thêm khi bản vẽ không ghi mặt cắt ngang hoặc trắc dọc (CCR-012).

Bản vẽ gốc không bị sửa. Số liệu khai được lưu cạnh phiên bản và áp lại mỗi lần đọc.
"""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from app.drawing.models import RoadModel, SectionElement, TypicalSection
from app.drawing.sketch import ProfilePoint, vertical_points

Part = Literal["section", "profile"]
_STALE = {
    "section": ("Thiếu mặt cắt",),
    "profile": ("Thiếu dữ liệu trắc dọc",),
}
_PLAN_ONLY = "DXF chỉ có bình đồ"


class SectionInput(BaseModel):
    """Mặt cắt đối xứng, dùng cho cả tuyến. Số làn và bề rộng lề tính cho mỗi chiều."""

    model_config = ConfigDict(extra="forbid")

    lanes: int = Field(ge=1, le=10)
    lane_width: FiniteFloat = Field(gt=0, le=12)
    shoulder_width: FiniteFloat = Field(default=0, ge=0, le=10)
    median_width: FiniteFloat = Field(default=0, ge=0, le=50)
    crown_pct: FiniteFloat = Field(default=0, ge=0, le=10, description="Dốc ngang từ tim ra hai mép (%)")


class ProfileInput(BaseModel):
    """Trắc dọc. `sta` của đỉnh tính bằng mét từ đầu tuyến."""

    model_config = ConfigDict(extra="forbid")

    z_start: FiniteFloat = Field(ge=-100, le=5000)
    z_end: FiniteFloat = Field(ge=-100, le=5000)
    points: list[ProfilePoint] = Field(default=[], max_length=100)


class Supplement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section: SectionInput | None = None
    profile: ProfileInput | None = None

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if self.section is None and self.profile is None:
            raise ValueError("Cần khai mặt cắt ngang hoặc trắc dọc.")
        return self


def missing_parts(model: RoadModel) -> list[Part]:
    parts: list[Part] = []
    if not model.typical_sections:
        parts.append("section")
    if len(model.alignment.vertical) < 2:
        parts.append("profile")
    return parts


def section_of(given: SectionInput, start: float, end: float) -> TypicalSection:
    slope = -given.crown_pct if given.crown_pct else None
    elements = [SectionElement(name="lan_xe", side="both", count=given.lanes, width=given.lane_width, slope_pct=slope)]
    if given.shoulder_width:
        elements.append(
            SectionElement(name="lan_dung_khan_cap", side="both", width=given.shoulder_width, slope_pct=slope)
        )
    if given.median_width:
        elements.append(SectionElement(name="dai_phan_cach", side="center", width=given.median_width))
    return TypicalSection(sta_from=start, sta_to=end, elements=elements, cut_slope="1:1", fill_slope="1:1.5")


def _num(value: float) -> str:
    return f"{value:g}".replace(".", ",")


def _section_note(given: SectionInput) -> str:
    parts = [f"mỗi chiều {given.lanes} làn rộng {_num(given.lane_width)} m"]
    parts.append(f"lề {_num(given.shoulder_width)} m" if given.shoulder_width else "không khai lề")
    parts.append(f"dải phân cách {_num(given.median_width)} m" if given.median_width else "không khai dải phân cách")
    parts.append(f"dốc ngang {_num(given.crown_pct)} %" if given.crown_pct else "mặt đường phẳng")
    return (
        f"Mặt cắt do người dùng khai, bản vẽ không ghi: {', '.join(parts)}, dùng cho cả tuyến. "
        "Mái đào 1:1 và đắp 1:1,5 là giả định."
    )


def apply_supplement(model: RoadModel, given: Supplement) -> RoadModel:
    """Chỉ điền phần bản vẽ còn thiếu, không ghi đè số liệu có trong bản vẽ."""
    missing = missing_parts(model)
    for part, name in (("section", "mặt cắt ngang"), ("profile", "trắc dọc")):
        if getattr(given, part) is not None and part not in missing:
            raise ValueError(f"Bản vẽ đã có {name}, không khai thêm được.")
    start = model.alignment.start_station
    last = model.alignment.horizontal[-1]
    end = last.sta_start + last.length
    warnings = list(model.source.warnings)
    alignment, sections = model.alignment, model.typical_sections
    if given.section is not None:
        sections = [section_of(given.section, start, end)]
        warnings.append(_section_note(given.section))
        if given.section.crown_pct and alignment.superelevation:
            warnings.append(
                "Tuyến có bảng siêu cao nên độ nghiêng lấy theo bảng đó trên cả tuyến, dốc ngang vừa khai không được dùng."
            )
    if given.profile is not None:
        p = given.profile
        points = vertical_points(p.z_start, p.z_end, p.points, end - start)
        alignment = alignment.model_copy(
            update={"vertical": [v.model_copy(update={"sta": v.sta + start}) for v in points]}
        )
        how = f"theo {len(p.points)} đỉnh" if p.points else "nối thẳng cao độ đầu và cuối"
        warnings.append(f"Trắc dọc do người dùng khai, bản vẽ không ghi: {how}.")
    stale = tuple(text for part in missing if getattr(given, part) is not None for text in _STALE[part])
    filled = all(getattr(given, part) is not None for part in missing)
    warnings = [w for w in warnings if not w.startswith(stale) and not (filled and w.startswith(_PLAN_ONLY))]
    return model.model_copy(
        update={
            "alignment": alignment,
            "typical_sections": sections,
            "source": model.source.model_copy(update={"warnings": warnings}),
        }
    )
