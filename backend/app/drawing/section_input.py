"""Mặt cắt ngang do người dùng khai: đối xứng, dùng cho cả tuyến."""

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from app.drawing.models import SectionElement, TypicalSection


class SectionInput(BaseModel):
    """Mặt cắt đối xứng, dùng cho cả tuyến. Số làn và bề rộng lề tính cho mỗi chiều."""

    model_config = ConfigDict(extra="forbid")

    lanes: int = Field(ge=1, le=10)
    lane_width: FiniteFloat = Field(gt=0, le=12)
    shoulder_width: FiniteFloat = Field(default=0, ge=0, le=10)
    median_width: FiniteFloat = Field(default=0, ge=0, le=50)
    crown_pct: FiniteFloat = Field(default=0, ge=0, le=10, description="Dốc ngang từ tim ra hai mép (%)")


def section_of(given: SectionInput, start: float, end: float) -> TypicalSection:
    """Mái đào 1:1 và đắp 1:1,5 là giả định minh họa. Dốc ngang tính liền từ tim, kể cả qua dải phân cách."""
    slope = -given.crown_pct if given.crown_pct else None
    elements = [SectionElement(name="lan_xe", side="both", count=given.lanes, width=given.lane_width, slope_pct=slope)]
    if given.shoulder_width:
        elements.append(
            SectionElement(name="lan_dung_khan_cap", side="both", width=given.shoulder_width, slope_pct=slope)
        )
    if given.median_width:
        elements.append(SectionElement(name="dai_phan_cach", side="center", width=given.median_width, slope_pct=slope))
    return TypicalSection(sta_from=start, sta_to=end, elements=elements, cut_slope="1:1", fill_slope="1:1.5")


def _num(value: float) -> str:
    return f"{value:g}".replace(".", ",")


def section_text(given: SectionInput) -> str:
    parts = [f"mỗi chiều {given.lanes} làn rộng {_num(given.lane_width)} m"]
    parts.append(f"lề {_num(given.shoulder_width)} m" if given.shoulder_width else "không khai lề")
    parts.append(f"dải phân cách {_num(given.median_width)} m" if given.median_width else "không khai dải phân cách")
    parts.append(f"dốc ngang {_num(given.crown_pct)} %" if given.crown_pct else "mặt đường phẳng")
    return ", ".join(parts)
