"""Mặt cắt ngang do người dùng khai: hai bên giống hoặc khác nhau, đổi được theo từng đoạn tuyến."""

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from app.drawing.models import SectionElement, TypicalSection

MAX_CHANGES = 50
type Side = Literal["left", "right", "both"]


class SideWidths(BaseModel):
    """Một phía của mặt cắt, tính từ dải phân cách ra. Lề bằng 0 là chưa khai."""

    model_config = ConfigDict(extra="forbid")

    lanes: int = Field(ge=1, le=10)
    lane_width: FiniteFloat = Field(gt=0, le=12)
    shoulder_width: FiniteFloat = Field(default=0, ge=0, le=10)


class _Widths(SideWidths):
    """Số làn, bề rộng làn và lề của mỗi bên. Có `right` thì các số ở ngoài chỉ là của bên trái.

    Trái, phải nhìn theo chiều lý trình tăng. Dải phân cách nằm giữa, bằng 0 là chưa khai.
    """

    median_width: FiniteFloat = Field(default=0, ge=0, le=50)
    right: SideWidths | None = None

    def sides(self, split: bool) -> dict[Side, SideWidths]:
        return {"left": self, "right": self.right or self} if split else {"both": self}


class SectionInput(_Widths):
    """Mặt cắt từ đầu tuyến. Dốc ngang dùng chung cho cả tuyến."""

    crown_pct: FiniteFloat = Field(default=0, ge=0, le=10, description="Dốc ngang từ tim ra hai mép (%)")
    one_way: bool = Field(default=False, description="Mọi làn cùng đi theo chiều lý trình tăng, `lanes` là tổng số làn.")


class SectionChange(_Widths):
    """Mặt cắt dùng từ `sta` (mét từ đầu tuyến) tới chỗ đổi kế tiếp hoặc cuối tuyến.

    `taper` là chiều dài vuốt nối: bề rộng bắt đầu đổi tại `sta` và đạt đủ sau đó `taper` mét. Bằng 0 là đổi ngay.
    """

    sta: FiniteFloat = Field(gt=0)
    taper: FiniteFloat = Field(default=0, ge=0, le=1000)


def section_of(given: _Widths, crown_pct: float, start: float, end: float) -> TypicalSection:
    """Mái đào 1:1 và đắp 1:1,5 là giả định minh họa. Dốc ngang tính liền từ tim, kể cả qua dải phân cách."""
    return _between(given, given, crown_pct, start, end)


def _between(a: _Widths, b: _Widths, crown_pct: float, start: float, end: float) -> TypicalSection:
    """Mặt cắt đổi đều từ `a` sang `b`.

    Làn, lề hoặc dải phân cách chỉ có ở một đầu thì mang tên riêng, không tính là đã khai.
    """
    slope = -crown_pct if crown_pct else None
    elements: list[SectionElement] = []

    def add(name: str, side: Side, first: float, last: float, count: int | None = None) -> None:
        if first or last:
            width_end = last if last != first else None
            elements.append(
                SectionElement(name=name, side=side, count=count, width=first, width_end=width_end, slope_pct=slope)
            )

    split = a.right is not None or b.right is not None
    before, after = a.sides(split), b.sides(split)
    for side, x in before.items():
        y = after[side]
        add("lan_xe", side, x.lane_width, y.lane_width, min(x.lanes, y.lanes))
        if x.lanes != y.lanes:
            closing = x.lanes > y.lanes
            add("vuot_noi_lan", side, x.lane_width if closing else 0, 0 if closing else y.lane_width, abs(x.lanes - y.lanes))
        name = "lan_dung_khan_cap" if bool(x.shoulder_width) == bool(y.shoulder_width) else "vuot_noi_le"
        add(name, side, x.shoulder_width, y.shoulder_width)
    name = "dai_phan_cach" if bool(a.median_width) == bool(b.median_width) else "vuot_noi_phan_cach"
    add(name, "center", a.median_width, b.median_width)
    return TypicalSection(sta_from=start, sta_to=end, elements=elements, cut_slope="1:1", fill_slope="1:1.5")


def sections_of(
    given: SectionInput, changes: Sequence[SectionChange], start: float, end: float
) -> list[TypicalSection]:
    """Các mặt cắt nối tiếp nhau, phủ kín từ `start` đến `end`."""
    if given.one_way:
        if given.right or given.median_width or changes:
            raise ValueError("Đường một chiều chưa dùng được với dải phân cách, hai bên khác nhau hoặc mặt cắt đổi theo đoạn.")
        both = section_of(given, given.crown_pct, start, end)
        elements = [e.model_copy(update={"side": "center"}) if e.name == "lan_xe" else e for e in both.elements]
        return [both.model_copy(update={"elements": elements})]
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
            sections.append(_between(before, c, given.crown_pct, at, at + c.taper))
        before, since = c, at + c.taper
    return [*sections, section_of(before, given.crown_pct, since, end)]


def _num(value: float) -> str:
    return f"{value:.10g}".replace(".", ",")


def _side_text(given: SideWidths) -> str:
    shoulder = f"lề {_num(given.shoulder_width)} m" if given.shoulder_width else "không khai lề"
    return f"{given.lanes} làn rộng {_num(given.lane_width)} m, {shoulder}"


def _widths_text(given: _Widths) -> str:
    if given.right:
        lanes = f"bên trái {_side_text(given)}, bên phải {_side_text(given.right)}"
    else:
        lanes = f"mỗi chiều {_side_text(given)}"
    median = f"dải phân cách {_num(given.median_width)} m" if given.median_width else "không khai dải phân cách"
    return f"{lanes}, {median}"


def section_text(given: SectionInput, changes: Sequence[SectionChange]) -> str:
    crown = f"dốc ngang {_num(given.crown_pct)} %" if given.crown_pct else "mặt đường phẳng"
    if given.one_way:
        shoulder = f"lề mỗi bên {_num(given.shoulder_width)} m" if given.shoulder_width else "không khai lề"
        return f"đường một chiều {given.lanes} làn rộng {_num(given.lane_width)} m, {shoulder}, {crown}, dùng cho cả tuyến."
    if not changes:
        return f"{_widths_text(given)}, {crown}, dùng cho cả tuyến."
    parts = [f"từ đầu tuyến {_widths_text(given)}", *(
        f"từ {_num(c.sta)} m {_widths_text(c)}, {f'vuốt nối dài {_num(c.taper)} m' if c.taper else 'đổi ngay'}" for c in changes
    )]
    return f"{'; '.join(parts)}. Cả tuyến {crown}. Chiều dài vuốt nối do người dùng nhập, chưa kiểm theo tiêu chuẩn."
