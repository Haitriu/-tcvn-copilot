"""Mặt cắt ngang do người dùng khai: đối xứng, đổi được theo từng đoạn tuyến."""

from collections.abc import Sequence
from itertools import pairwise

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from app.drawing.models import SectionElement, TypicalSection

MAX_CHANGES = 50


class _Widths(BaseModel):
    """Mặt cắt đối xứng. Số làn và bề rộng lề tính cho mỗi chiều; lề, dải phân cách bằng 0 là chưa khai."""

    model_config = ConfigDict(extra="forbid")

    lanes: int = Field(ge=1, le=10)
    lane_width: FiniteFloat = Field(gt=0, le=12)
    shoulder_width: FiniteFloat = Field(default=0, ge=0, le=10)
    median_width: FiniteFloat = Field(default=0, ge=0, le=50)


class SectionInput(_Widths):
    """Mặt cắt từ đầu tuyến. Dốc ngang dùng chung cho cả tuyến."""

    crown_pct: FiniteFloat = Field(default=0, ge=0, le=10, description="Dốc ngang từ tim ra hai mép (%)")


class SectionChange(_Widths):
    """Mặt cắt dùng từ `sta` (mét từ đầu tuyến) tới chỗ đổi kế tiếp hoặc cuối tuyến."""

    sta: FiniteFloat = Field(gt=0)


def section_of(given: _Widths, crown_pct: float, start: float, end: float) -> TypicalSection:
    """Mái đào 1:1 và đắp 1:1,5 là giả định minh họa. Dốc ngang tính liền từ tim, kể cả qua dải phân cách."""
    slope = -crown_pct if crown_pct else None
    elements = [SectionElement(name="lan_xe", side="both", count=given.lanes, width=given.lane_width, slope_pct=slope)]
    if given.shoulder_width:
        elements.append(
            SectionElement(name="lan_dung_khan_cap", side="both", width=given.shoulder_width, slope_pct=slope)
        )
    if given.median_width:
        elements.append(SectionElement(name="dai_phan_cach", side="center", width=given.median_width, slope_pct=slope))
    return TypicalSection(sta_from=start, sta_to=end, elements=elements, cut_slope="1:1", fill_slope="1:1.5")


def sections_of(
    given: SectionInput, changes: Sequence[SectionChange], start: float, end: float
) -> list[TypicalSection]:
    """Các mặt cắt nối tiếp nhau, phủ kín từ `start` đến `end`."""
    for i, (a, b) in enumerate(pairwise([0.0, *(c.sta for c in changes)]), 1):
        if b >= end - start:
            raise ValueError(
                f"Chỗ đổi mặt cắt {i} ở {_num(b)} m nằm ngoài tuyến dài {_num(round(end - start, 2))} m."
            )
        if b - a < 1:
            raise ValueError(f"Chỗ đổi mặt cắt {i} ở {_num(b)} m phải sau chỗ trước ({_num(a)} m) ít nhất 1 m.")
    marks = [start, *(start + c.sta for c in changes), end]
    return [
        section_of(part, given.crown_pct, a, b)
        for part, a, b in zip([given, *changes], marks[:-1], marks[1:], strict=True)
    ]


def _num(value: float) -> str:
    return f"{value:.10g}".replace(".", ",")


def _widths_text(given: _Widths) -> str:
    parts = [f"mỗi chiều {given.lanes} làn rộng {_num(given.lane_width)} m"]
    parts.append(f"lề {_num(given.shoulder_width)} m" if given.shoulder_width else "không khai lề")
    parts.append(f"dải phân cách {_num(given.median_width)} m" if given.median_width else "không khai dải phân cách")
    return ", ".join(parts)


def section_text(given: SectionInput, changes: Sequence[SectionChange]) -> str:
    crown = f"dốc ngang {_num(given.crown_pct)} %" if given.crown_pct else "mặt đường phẳng"
    if not changes:
        return f"{_widths_text(given)}, {crown}, dùng cho cả tuyến."
    parts = [f"từ đầu tuyến {_widths_text(given)}", *(f"từ {_num(c.sta)} m {_widths_text(c)}" for c in changes)]
    return (
        f"{'; '.join(parts)}. Cả tuyến {crown}. Bề rộng đổi ngay tại lý trình đã khai, chưa có đoạn vuốt nối."
    )
