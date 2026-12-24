"""Cấp công trình theo Thông tư 34/2026/TT-BXD: bảng tiêu chí và cấp của tuyến. Phần cầu ở `app/infra/grade.py`.

Tất định. Tiêu chí nằm ở `data/phap-ly/cap-cong-trinh.yaml`. Thiếu số liệu thì nói thiếu, không đoán.
Cấp là cấp cao nhất trong các tiêu chí, nên khi thiếu một tiêu chí thì cấp tìm được là mức thấp nhất có thể.
"""

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.drawing.models import RoadModel, TypicalSection

type Grade = Literal["db", "I", "II", "III", "IV"]
ORDER: tuple[Grade, ...] = ("db", "I", "II", "III", "IV")
NAMES: dict[Grade, str] = {"db": "cấp đặc biệt", "I": "cấp I", "II": "cấp II", "III": "cấp III", "IV": "cấp IV"}
#: Đường đô thị dài không quá mức này được hạ một cấp (cùng mục 1.4.1.2).
SHORT_URBAN_M = 1000
NOTE = ("Đây là gợi ý từ kích thước, chưa có kỹ sư duyệt. Dự án được quyết định đầu tư trước 01/7/2026 "
        "phân cấp theo quy định cũ.")
_PATH = Path(__file__).parents[3] / "data" / "phap-ly" / "cap-cong-trinh.yaml"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Row(_Strict):
    grade: Grade
    gt: float | None = None
    ge: float | None = None
    le: float | None = None
    equals: list[float] | None = Field(default=None, alias="is")

    def holds(self, value: float) -> bool:
        return (
            (self.gt is None or value > self.gt) and (self.ge is None or value >= self.ge)
            and (self.le is None or value <= self.le) and (self.equals is None or value in self.equals)
        )


class Criterion(_Strict):
    label: str
    unit: str
    at: str
    page: int = Field(gt=0)
    rows: list[Row] = Field(min_length=1)

    @model_validator(mode="after")
    def _descending(self) -> Self:
        ranks = [ORDER.index(r.grade) for r in self.rows]
        if ranks != sorted(set(ranks)):
            raise ValueError("Các dòng phải xếp từ cấp cao xuống, mỗi cấp một dòng.")
        return self

    def grade(self, value: float) -> Grade | None:
        return next((r.grade for r in self.rows if r.holds(value)), None)


class Table(_Strict):
    verified_by: str | None
    valid_from: date
    doc: str
    title: str
    url: str
    sha256: str
    criteria: dict[str, Criterion]


class StructureGrade(BaseModel):
    name: str
    grade: Grade | None
    grade_text: str
    complete: bool  # đủ mọi tiêu chí; ngược lại cấp thật có thể cao hơn
    reasons: list[str]
    notes: list[str]
    at: str
    pages: list[int]
    # Thuộc danh mục công trình ảnh hưởng lớn đến an toàn, lợi ích cộng đồng; None khi chưa đủ số liệu.
    major: bool | None


class GradeReport(BaseModel):
    doc: str
    title: str
    url: str
    items: list[StructureGrade]
    note: str = NOTE


@lru_cache
def table() -> Table:
    return Table.model_validate(yaml.safe_load(_PATH.read_text(encoding="utf-8")))


def assess(name: str, values: dict[str, float | None], notes: list[str], *, floor: Grade | None = None,
            lower: bool = False, all_grades: bool = False, complete: bool = True) -> StructureGrade:
    """`floor`: cấp thấp nhất được phép; `lower`: hạ một cấp; `all_grades`: mọi cấp đều thuộc danh mục.

    `complete`: False khi bên gọi biết số liệu đưa vào có thể thấp hơn thực tế.
    """
    criteria = table().criteria
    found: list[Grade] = []
    reasons, notes = [], list(notes)
    for key, value in values.items():
        rule = criteria[key]
        grade = rule.grade(value) if value is not None else None
        if grade is None:
            complete = False
            if value is not None:
                notes.append(f"Bảng phân cấp không có dòng cho {rule.label} {value:g} {rule.unit}.")
            continue
        found.append(grade)
        number = f"{round(value, 2):g}".replace(".", ",")
        reasons.append(f"{rule.label} {number} {rule.unit}: {NAMES[grade]}")
    best = min(found, key=ORDER.index) if found else None
    if best and lower:
        best = ORDER[min(ORDER.index(best) + 1, len(ORDER) - 1)]
    if best and floor and ORDER.index(best) > ORDER.index(floor):
        best = floor
        reasons.append(f"đường cao tốc không thấp hơn {NAMES[floor]}")
    high = best is not None and ORDER.index(best) <= ORDER.index("II")
    return StructureGrade(
        name=name, grade=best, complete=complete, reasons=reasons, notes=notes,
        grade_text=(NAMES[best] if complete else f"ít nhất {NAMES[best]}") if best else "chưa xác định được",
        at="; ".join(dict.fromkeys(criteria[k].at for k in values)), pages=sorted({criteria[k].page for k in values}),
        major=True if all_grades or high else (False if complete else None),
    )


def _lanes(sections: list[TypicalSection]) -> int | None:
    """Tổng số làn hai chiều ở mặt cắt rộng nhất; None khi có mặt cắt không khai số làn."""
    totals = []
    for section in sections:
        lanes = [e for e in section.elements if e.name == "lan_xe"]
        if not lanes or any(e.count is None for e in lanes):
            return None
        totals.append(sum((e.count or 0) * (2 if e.side == "both" else 1) for e in lanes))
    return max(totals, default=None)


def road_grade(road: RoadModel) -> StructureGrade | None:
    """None khi loại đường không có trong hai mục đang hỗ trợ."""
    speed = road.project.design_speed_kmh
    if road.project.road_class == "cao_toc":
        return assess("Đường cao tốc", {"highway_speed": speed}, [], floor="II", all_grades=True)
    if road.project.road_class != "do_thi":
        return None
    length = sum(e.length for e in road.alignment.horizontal)
    lanes = _lanes(road.typical_sections)
    notes = [] if lanes is not None else ["Chưa đọc được số làn xe, cấp có thể cao hơn."]
    short = length <= SHORT_URBAN_M
    if short:
        notes.append(f"Tuyến trong bản vẽ dài {length:.0f} m, không quá 1.000 m nên đã hạ một cấp. "
                     "Nếu đây chỉ là một đoạn của đường dài hơn thì không được hạ.")
    return assess("Đường đô thị", {"urban_speed": speed, "urban_lanes": lanes}, notes, lower=short)
