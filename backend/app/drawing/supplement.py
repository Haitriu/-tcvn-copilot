"""Số liệu người dùng khai thêm khi bản vẽ không ghi mặt cắt ngang hoặc trắc dọc (CCR-012).

Bản vẽ gốc không bị sửa. Số liệu khai được lưu cạnh phiên bản và áp lại mỗi lần đọc.
"""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from app.drawing.models import RoadModel
from app.drawing.section_input import MAX_CHANGES, SectionChange, SectionInput, section_text, sections_of
from app.drawing.sketch import ProfilePoint, vertical_points

Part = Literal["section", "profile"]
_STALE = {
    "section": ("Thiếu mặt cắt",),
    "profile": ("Thiếu dữ liệu trắc dọc",),
}
_PLAN_ONLY = "DXF chỉ có bình đồ"


class ProfileInput(BaseModel):
    """Trắc dọc. `sta` của đỉnh tính bằng mét từ đầu tuyến."""

    model_config = ConfigDict(extra="forbid")

    z_start: FiniteFloat = Field(ge=-100, le=5000)
    z_end: FiniteFloat = Field(ge=-100, le=5000)
    points: list[ProfilePoint] = Field(default=[], max_length=100)


class Supplement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section: SectionInput | None = None
    section_changes: list[SectionChange] = Field(default=[], max_length=MAX_CHANGES)
    profile: ProfileInput | None = None

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if self.section is None and self.profile is None:
            raise ValueError("Cần khai mặt cắt ngang hoặc trắc dọc.")
        if self.section_changes and self.section is None:
            raise ValueError("Cần khai mặt cắt đầu tuyến trước các chỗ đổi mặt cắt.")
        return self


def missing_parts(model: RoadModel) -> list[Part]:
    parts: list[Part] = []
    if not model.typical_sections:
        parts.append("section")
    if len(model.alignment.vertical) < 2:
        parts.append("profile")
    return parts


def _section_note(given: SectionInput, changes: list[SectionChange]) -> str:
    return (
        f"Mặt cắt do người dùng khai, bản vẽ không ghi: {section_text(given, changes)} "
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
        sections = sections_of(given.section, given.section_changes, start, end)
        warnings.append(_section_note(given.section, given.section_changes))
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
