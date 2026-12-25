"""Mặt cắt ngang do người dùng khai: đối xứng, đổi được theo từng đoạn tuyến."""

from collections.abc import Sequence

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
    """Mặt cắt dùng từ `sta` (mét từ đầu tuyến) tới chỗ đổi kế tiếp hoặc cuối tuyến.

    `taper` là chiều dài vuốt nối: bề rộng bắt đầu đổi tại `sta` và đạt đủ sau đó `taper` mét. Bằng 0 là đổi ngay.
    """

    sta: FiniteFloat = Field(gt=0)
    taper: FiniteFloat = Field(default=0, ge=0, le=1000)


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


def _taper(a: _Widths, b: _Widths, crown_pct: float, start: float, end: float) -> TypicalSection:
    """Đoạn vuốt nối. Làn, lề hoặc dải phân cách chỉ có ở một đầu thì mang tên riêng, không tính là đã khai."""
    both = section_of(
        a.model_copy(update={
            "lanes": min(a.lanes, b.lanes),
            "shoulder_width": a.shoulder_width if b.shoulder_width else 0,
            "median_width": a.median_width if b.median_width else 0,
        }),
        crown_pct, start, end,
    )
    ends = {"lan_xe": b.lane_width, "lan_dung_khan_cap": b.shoulder_width, "dai_phan_cach": b.median_width}
    elements = [e.model_copy(update={"width_end": ends[e.name] if ends[e.name] != e.width else None}) for e in both.elements]
    slope = both.elements[0].slope_pct

    def fade(name: str, side: str, first: float, last: float, count: int | None = None) -> None:
        elements.append(SectionElement(name=name, side=side, count=count, width=first, width_end=last, slope_pct=slope))

    if a.lanes != b.lanes:
        wider = a.lanes > b.lanes
        fade("vuot_noi_lan", "both", a.lane_width if wider else 0, 0 if wider else b.lane_width, abs(a.lanes - b.lanes))
    if bool(a.shoulder_width) != bool(b.shoulder_width):
        fade("vuot_noi_le", "both", a.shoulder_width, b.shoulder_width)
    if bool(a.median_width) != bool(b.median_width):
        fade("vuot_noi_phan_cach", "center", a.median_width, b.median_width)
    order = ["lan_xe", "vuot_noi_lan", "lan_dung_khan_cap", "vuot_noi_le", "dai_phan_cach", "vuot_noi_phan_cach"]
    return both.model_copy(update={"elements": sorted(elements, key=lambda e: order.index(e.name))})


def sections_of(
    given: SectionInput, changes: Sequence[SectionChange], start: float, end: float
) -> list[TypicalSection]:
    """Các mặt cắt nối tiếp nhau, phủ kín từ `start` đến `end`."""
    done = [0.0, *(c.sta + c.taper for c in changes)]  # nơi mặt cắt trước đã đủ bề rộng
    for i, (a, b) in enumerate(zip(done[:-1], (c.sta for c in changes), strict=True), 1):
        if b >= end - start:
            raise ValueError(
                f"Chỗ đổi mặt cắt {i} ở {_num(b)} m nằm ngoài tuyến dài {_num(round(end - start, 2))} m."
            )
        if b - a < 1:
            raise ValueError(f"Chỗ đổi mặt cắt {i} ở {_num(b)} m phải sau chỗ trước ({_num(a)} m) ít nhất 1 m.")
    if done[-1] > end - start - 1 and changes:
        raise ValueError(
            f"Đoạn vuốt nối cuối tới {_num(done[-1])} m, phải xong trước cuối tuyến {_num(round(end - start, 2))} m ít nhất 1 m."
        )
    sections: list[TypicalSection] = []
    before: _Widths = given
    since = start
    for c in changes:
        at = start + c.sta
        sections.append(section_of(before, given.crown_pct, since, at))
        if c.taper:
            sections.append(_taper(before, c, given.crown_pct, at, at + c.taper))
        before, since = c, at + c.taper
    return [*sections, section_of(before, given.crown_pct, since, end)]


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
    parts = [f"từ đầu tuyến {_widths_text(given)}", *(
        f"từ {_num(c.sta)} m {_widths_text(c)}, {f'vuốt nối dài {_num(c.taper)} m' if c.taper else 'đổi ngay'}" for c in changes
    )]
    return f"{'; '.join(parts)}. Cả tuyến {crown}. Chiều dài vuốt nối do người dùng nhập, chưa kiểm theo tiêu chuẩn."
