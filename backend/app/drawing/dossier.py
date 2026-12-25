"""Danh mục giấy tờ và bước pháp lý theo khai báo của người dùng.

Tất định: lọc `data/phap-ly/ho-so.yaml` theo câu trả lời, kèm trích dẫn. Không đọc hồ sơ thật,
không kết luận dự án hợp pháp hay không.
"""

from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal, Self
from uuid import uuid4

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.core.db import utcnow
from app.drawing.grade import GradeReport

if TYPE_CHECKING:  # pipeline nạp report, report nạp tệp này
    from app.drawing.pipeline import Storage

UNKNOWN = "unknown"
_PATH = Path(__file__).parents[3] / "data" / "phap-ly" / "ho-so.yaml"

type Need = Literal["required", "check", "not_applicable"]
type Mark = Literal["have", "missing"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Condition(_Strict):
    need: list[str] = []
    check: list[str] = []
    until: date | None = None


class Cite(_Strict):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    doc: str
    at: str
    page: int = Field(gt=0)
    quote: str = Field(min_length=1)
    since: date | None = Field(default=None, alias="from")
    until: date | None = None


class Question(_Strict):
    id: str
    label: str
    basis: str
    options: dict[str, str]


class Item(_Strict):
    id: str
    stage: str
    title: str
    note: str | None = None
    when: list[dict[str, Condition]] = []
    cites: list[Cite] = Field(min_length=1)


class SourceDoc(_Strict):
    title: str
    url: str


class Catalog(_Strict):
    verified_by: str | None
    valid_from: date
    sources: dict[str, SourceDoc]
    questions: list[Question]
    items: list[Item]
    no_basis: list[str]

    @model_validator(mode="after")
    def _references_exist(self) -> Self:
        answers = {q.id: {*q.options, UNKNOWN} for q in self.questions}
        if len(answers) != len(self.questions) or len({i.id for i in self.items}) != len(self.items):
            raise ValueError("Mã câu hỏi hoặc mã mục bị trùng.")
        for item in self.items:
            if missing := {c.doc for c in item.cites} - self.sources.keys():
                raise ValueError(f"{item.id}: chưa khai nguồn {missing}.")
            for case in item.when:
                for key, condition in case.items():
                    if not {*condition.need, *condition.check} <= answers.get(key, set()):
                        raise ValueError(f"{item.id}: điều kiện {key} có câu trả lời lạ.")
        return self


class MarkEntry(_Strict):
    state: Mark | None = None
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""


class DossierInput(_Strict):
    answers: dict[str, str]
    marks: dict[str, MarkEntry]
    # Phiên bản mà người dùng đang sửa; None khi dự án chưa khai lần nào.
    based_on: str | None = None


class Saved(BaseModel):
    version: str
    answers: dict[str, str]
    marks: dict[str, MarkEntry]
    updated_at: datetime
    updated_by: str


class DossierCite(BaseModel):
    doc: str
    title: str
    url: str
    at: str
    page: int
    quote: str


class DossierItem(BaseModel):
    id: str
    stage: str
    title: str
    note: str | None
    need: Need
    cites: list[DossierCite]
    state: Mark | None
    user_note: str


class Dossier(BaseModel):
    at_date: date
    version: str | None
    updated_at: datetime | None
    updated_by: str | None
    questions: list[Question]
    answers: dict[str, str]
    items: list[DossierItem]
    grades: GradeReport | None
    # Câu trả lời suy ra được từ mô hình cho câu còn chưa rõ. Người dùng tự bấm nhận, hệ thống không tự điền.
    suggested: dict[str, str]
    message: str
    warnings: list[str]
    no_basis: list[str]


NEED_TEXT = {"required": "Cần có", "check": "Cần xác định", "not_applicable": "Không áp dụng"}
MARK_TEXT = {"have": "Đã có", "missing": "Chưa có", None: "Chưa đánh dấu"}


class DossierConflict(Exception):
    pass


@lru_cache
def catalog() -> Catalog:
    return Catalog.model_validate(yaml.safe_load(_PATH.read_text(encoding="utf-8")))


def need(item: Item, answers: dict[str, str], at: date) -> Need:
    if not item.when:
        return "required"
    best: Need = "not_applicable"
    for case in item.when:
        if any(c.until and at > c.until for c in case.values()):
            continue
        given = {key: answers.get(key, UNKNOWN) for key in case}
        if all(given[k] in c.need for k, c in case.items()):
            return "required"
        if all(given[k] in (*c.need, *c.check) for k, c in case.items()):
            best = "check"
    return best


def load(store: "Storage", key: str) -> Saved | None:
    try:
        return Saved.model_validate_json(store.read(f"{key}/legal-dossier.json"))
    except FileNotFoundError:
        return None


def save(store: "Storage", key: str, entry: DossierInput, user: str) -> Saved:
    """ValueError khi câu trả lời hay mã mục lạ; DossierConflict khi người khác vừa lưu."""
    c = catalog()
    options = {q.id: {*q.options, UNKNOWN} for q in c.questions}
    for question, answer in entry.answers.items():
        if answer not in options.get(question, ()):
            raise ValueError(f"Câu trả lời không hợp lệ: {question}.")
    if unknown := entry.marks.keys() - {i.id for i in c.items}:
        raise ValueError(f"Không có mục {', '.join(sorted(unknown))} trong danh mục.")
    current = load(store, key)
    if entry.based_on != (current.version if current else None):
        raise DossierConflict
    saved = Saved(
        version=uuid4().hex, answers=entry.answers, marks=entry.marks, updated_at=utcnow(), updated_by=user)
    store.write(f"{key}/legal-dossier.json", saved.model_dump_json().encode())
    return saved


def build(saved: Saved | None, at: date, grades: GradeReport | None = None) -> Dossier:
    c = catalog()
    answers = {q.id: (saved.answers.get(q.id, UNKNOWN) if saved else UNKNOWN) for q in c.questions}
    marks = saved.marks if saved else {}
    items = [
        DossierItem(
            id=i.id, stage=i.stage, title=i.title, note=i.note, need=need(i, answers, at),
            cites=[
                DossierCite(title=c.sources[x.doc].title, url=c.sources[x.doc].url, **x.model_dump(include={"doc", "at", "page", "quote"}))
                for x in i.cites if (x.since is None or x.since <= at) and (x.until is None or at <= x.until)
            ],
            state=marks[i.id].state if i.id in marks else None,
            user_note=marks[i.id].note if i.id in marks else "",
        )
        for i in c.items
    ]
    shown = [i for i in items if i.need != "not_applicable"]
    have = sum(i.state == "have" for i in shown)
    missing = sum(i.state == "missing" for i in shown)
    message = (
        f"{len(shown)} mục cần xem: {have} đã có, {missing} chưa có, {len(shown) - have - missing} chưa đánh dấu. "
        "Đây là danh mục nhắc việc, không phải kết luận hồ sơ hợp pháp."
    )
    warnings = []
    if c.verified_by is None:
        warnings.append("Danh mục do hệ thống soạn từ văn bản gốc, chưa có luật sư hay kỹ sư duyệt.")
    if at < c.valid_from:
        warnings.append(
            f"Danh mục viết theo Luật Xây dựng 135/2025/QH15, có hiệu lực từ {c.valid_from:%d/%m/%Y}. "
            f"Không dùng danh mục này cho ngày {at:%d/%m/%Y}.")
    if unanswered := sum(a == UNKNOWN for a in answers.values()):
        warnings.append(f"Còn {unanswered} câu chưa rõ. Mục phụ thuộc các câu đó ghi là cần xác định.")
    major = [i for i in grades.items if i.major] if grades else []
    if major and answers["major"] == "khong":
        warnings.append(
            f"Bạn khai không có công trình ảnh hưởng lớn, nhưng theo mô hình thì {major[0].name} là {major[0].grade_text}, "
            "thuộc danh mục ở Phụ lục IV Nghị định 217/2026/NĐ-CP. Hãy xem lại câu trả lời.")
    return Dossier(
        at_date=at, version=saved.version if saved else None, updated_at=saved.updated_at if saved else None,
        updated_by=saved.updated_by if saved else None, questions=c.questions, answers=answers, items=items,
        grades=grades, suggested={"major": "co"} if major and answers["major"] == UNKNOWN else {},
        message=message, warnings=warnings, no_basis=c.no_basis,
    )
