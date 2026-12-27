"""Đọc trắc dọc thiết kế từ bảng số dưới bản vẽ trắc dọc PDF.

Chỉ dùng chữ trong PDF, không đo nét vẽ và không đoán số. Vị trí cột trên giấy tỉ lệ với lý trình, nên
dùng để kiểm chéo lý trình đọc được. Kết quả là đề xuất, người dùng phải xem lại trước khi dùng.
"""

import re
from dataclasses import dataclass
from itertools import pairwise
from math import floor
from typing import Literal

import numpy as np
import pymupdf
from app.drawing.parsers.grade_fit import fit_grade, suspect_stake
from app.drawing.parsers.pdf import (
    _TOO_HEAVY,
    SCANNED_PAGE,
    BBox,
    PdfPlanError,
    _guarded,
    _number,
    _plain,
    _radius,
    _reading_direction,
    _texts,
    _turned,
    no_text,
)
from app.drawing.parsers.stake_hints import Rows, odd_levels, table_hints
from app.drawing.viet_fonts import page_text
from pydantic import BaseModel

MAX_PAGES = 40
_NUMBER = re.compile(r"[+-]?\d{1,5}(?:[.,]\d{1,4})?")
_CHAINAGE = re.compile(r"(?:KM\s*)?(\d{1,4})\s*\+\s*(\d{1,3}(?:[.,]\d+)?)")
_CURVE_RADIUS = re.compile(r"(?<![A-Z0-9])R\s*=\s*(\d{1,6}(?:[.,]\d+)?)")
UNREADABLE = "?"  # chỗ có số mà bộ đọc bản quét không đọc rõ
_LEAST_RADIUS = 100  # m, cong đứng nhỏ hơn mức này không có trên đường ô tô
_CROSS_TITLE = re.compile(r"\bTRAC\s+NGANG\b|\bMAT\s+CAT\s+NGANG\b|\bCROSS[\s-]+SECTION")
_PROFILE_TITLE = re.compile(r"\bTRAC\s+DOC\b|\bMAT\s+CAT\s+DOC\b|\bPROFILE\b")
type Row = Literal["design", "chainage", "total", "step", "other"]
#: Tên dòng sau khi bỏ dấu, viết hoa. Thứ tự có nghĩa: dòng cộng dồn cũng chứa chữ "khoảng cách".
_ROWS: list[tuple[Row, re.Pattern[str]]] = [
    ("design", re.compile(r"CAO DO (?:THIET KE|TK\b|DUONG DO|TIM DUONG(?!\s*(?:CU|HIEN|TU NHIEN)\b)|(?:MAT DUONG )?HOAN THIEN)|DESIGN (?:LEVEL|ELEVATION)|PROPOSED (?:LEVEL|ELEVATION)")),
    ("total", re.compile(r"(?:KHOANG CACH|CU LY|K/?C)[^A-Z]*(?:CONG DON|DON\b|TICH LUY)|CUMULATIVE")),
    ("step", re.compile(r"(?:KHOANG CACH|CU LY|K/?C)[^A-Z]*(?:LE\b|GIUA)|PARTIAL DISTANCE")),
    ("chainage", re.compile(r"LY TRINH|CHAINAGE|\bSTATION\b")),
    ("other", re.compile(r"CAO DO|TEN COC|^DOC\b|DO DOC|DOC DOC|DOAN THANG|DOAN CONG|DUONG CONG|SIEU CAO|KHOANG CACH|CU LY|LEVEL|GRADE|MUC SO SANH|CHENH CAO|DAO|DAP")),
]  # fmt: skip


#: Tên dòng cao độ hiện trạng; chữ loại trừ có thể nằm ở dòng chữ thứ hai.
_EXISTING = re.compile(r"TIM DUONG\s*(?:\(M\)\s*)?(?:CU|HIEN|TU NHIEN)\b")
_THOUSANDS = re.compile(r"\d{1,3}(?:\.\d{3})+")


class ProfileVertex(BaseModel):
    sta: float  # tính từ đầu trắc dọc (m)
    elev: float
    curve_length: float | None
    curve_uncertainty: float | None  # ± m, do cao độ trên bản vẽ đã làm tròn
    radius_m: float | None
    label_radius_m: float | None  # R ghi trên bản vẽ gần đỉnh này


class PdfProfileResult(BaseModel):
    pages: list[int]
    start_chainage: float | None  # lý trình đầu, nếu bản vẽ có ghi
    length_m: float
    points: list[ProfileVertex]
    stakes: list[tuple[float, float]]  # (lý trình tính từ đầu, cao độ thiết kế) đọc được
    max_deviation_m: float
    source: Literal["chainage", "total", "step", "typed"]  # typed: người dùng đã sửa hoặc tự nhập bảng
    warnings: list[str]


@dataclass(frozen=True)
class _Cell:
    x: float
    y: float
    text: str


@dataclass(frozen=True)
class _Sheet:
    page: int
    sta: np.ndarray
    elev: np.ndarray
    x: np.ndarray
    source: Literal["chainage", "total", "step"]
    decimals: int
    radii: list[tuple[float, float]]  # (x, R)
    notes: list[str]
    checked: bool | None  # hai dòng khoảng cách khớp nhau; None khi không đủ số để so


def read_pdf_profile(data: bytes, page: int | None = None) -> PdfProfileResult:
    """Đọc bảng trắc dọc ở một trang, hoặc ghép các trang có bảng khi bỏ trống `page`."""

    def read(data: bytes, page: int | None, scanned: bool = False) -> PdfProfileResult:
        return PdfProfileResult.model_validate_json(_guarded(data, {"profile": True, "page": page, "scanned": scanned}))

    try:
        return read(data, page)
    except PdfPlanError as exc:
        if str(exc) == SCANNED_PAGE:
            from app.drawing.parsers.scan_text import with_scanned_text  # tránh nhập vòng

            return with_scanned_text(data, page, lambda text, number: read(text, number, scanned=True), upright=True)
        if str(exc) != _TOO_HEAVY:
            raise
        raise PdfPlanError("Trắc dọc quá dài hoặc tệp quá nặng để đọc một lần. Hãy chọn từng trang, hoặc nhập tay.") from None


def profile_from_stakes(stakes: list[tuple[float, float]]) -> PdfProfileResult:
    """Khớp đường đỏ từ bảng cọc (lý trình, cao độ) người dùng đã sửa. Báo lỗi thay vì tự chữa số."""
    try:
        return PdfProfileResult.model_validate_json(_guarded(b"", {"stakes": stakes}))
    except PdfPlanError as exc:
        if str(exc) != _TOO_HEAVY:
            raise
        raise PdfPlanError("Trắc dọc quá dài để tính một lần. Hãy chia thành từng đoạn, hoặc nhập đỉnh đổi dốc bằng tay.") from None


def fit_stakes(stakes: list[tuple[float, float]]) -> PdfProfileResult:
    """Chạy trong tiến trình con có giới hạn thời gian và bộ nhớ."""
    sta, elev = np.array(stakes, dtype=float).T
    if np.any(np.diff(sta) <= 0):
        i = int(np.argmax(np.diff(sta) <= 0))
        raise PdfPlanError(f"Lý trình không tăng dần ở cọc thứ {i + 2} ({sta[i + 1]:.2f} m).")
    # Số gửi lên không giữ số 0 ở cuối (5.00 thành 5), nên thử như bản vẽ ghi hai số lẻ trước rồi mới nới.
    decimals = max(len(f"{z:.3f}".rstrip("0").split(".")[1]) for z in elev)
    note = "Bảng cọc đã được sửa bằng tay, hệ thống không đối chiếu được với bản vẽ. Hãy tự so lại các số đã sửa."
    try:
        return _result([], sta, elev, max(2, decimals), "typed", [note], strict=False)
    except PdfPlanError:
        if decimals != 1:
            raise
        return _result([], sta, elev, 1, "typed", [note], strict=False)


def _row_titles(lines: list[tuple[str, BBox]]) -> list[tuple[Row, BBox]]:
    """Tên các dòng của bảng. Tên có thể xuống dòng nên thử ghép với dòng chữ ngay dưới."""
    found: list[tuple[Row, BBox]] = []
    used: set[int] = set()
    joined, existing = [], set()
    named = [any(p.search(_plain(text)) for _, p in _ROWS) for text, _ in lines]
    for i, (text, box) in enumerate(lines):
        joined.append(((i,), _plain(text), box))
        for j, (below, lower) in enumerate(lines):
            tall = box[3] - box[1]
            # Dòng dưới tự nó đã là tên một dòng khác của bảng thì không phải phần xuống dòng.
            if i != j and not named[j] and 0 < box[1] - lower[1] < 2 * tall and min(box[2], lower[2]) > max(box[0], lower[0]):
                both = (min(box[0], lower[0]), lower[1], max(box[2], lower[2]), box[3])
                joined.append(((i, j), f"{_plain(text)} {_plain(below)}", both))
                if _EXISTING.search(joined[-1][1]):
                    existing.add(i)
    for kind, pattern in _ROWS:
        for ids, text, box in joined:
            text = re.sub(r"\s+", " ", text)
            if kind == "design" and existing & set(ids):
                continue
            if not used & set(ids) and len(text) < 60 and pattern.search(text):
                used.update(ids)
                found.append((kind, box))
    return found


def _sheet(pg: pymupdf.Page) -> _Sheet | None:
    dx, dy = _reading_direction(pg, lambda text: "CAO DO" in _plain(text) or "ELEVATION" in _plain(text))
    # `_texts` đã đổi sang trục y lên.
    lines = [(text.strip(), _turned(box, (dx, -dy))) for text, box, is_block in _texts(pg) if not is_block]
    titles = _row_titles(lines)
    designs = [box for kind, box in titles if kind == "design"]
    if not designs:
        return None
    if len(designs) > 1:
        raise PdfPlanError(f"Trang {pg.number + 1} có {len(designs)} dòng cao độ thiết kế, chưa biết chọn dòng nào.")
    head = designs[0]
    # Chỉ lấy tên dòng nằm cùng cột với tên "Cao độ thiết kế", để chữ ở khung tên không lẫn vào.
    rows = [(kind, (b[1] + b[3]) / 2, b[2]) for kind, b in titles if min(b[2], head[2]) > max(b[0], head[0])]
    levels = sorted(y for _, y, _ in rows)
    pitch = float(np.median(np.diff(levels))) if len(levels) > 1 else 4 * (head[3] - head[1])
    cells: dict[Row, list[_Cell]] = {}
    for text, (x0, y0, x1, y1) in lines:
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        kind, level, right = min(rows, key=lambda row: abs(row[1] - y))
        if abs(level - y) <= 0.75 * pitch and x0 >= right - 1:
            cells.setdefault(kind, []).append(_Cell(x, y, _tidy(text)))
    if "total" in cells:
        cells["total"] = _whole_metres(cells["total"])
    design = sorted((c for c in cells.get("design", []) if _NUMBER.fullmatch(c.text)), key=lambda c: c.x)
    try:
        sheet = _columns(pg.number + 1, lines, cells, design, max(levels))
        _check(sheet)
    except PdfPlanError as exc:
        raise PdfPlanError(str(exc), *_table(cells)) from None
    return sheet


def _tidy(text: str) -> str:
    """Dấu trừ kiểu chữ in thành dấu trừ thường; "1.505,00" thành "1505,00"."""
    text = re.sub(r"^[\u2212\u2013](?=\d)", "-", text)
    return text.replace(".", "") if re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+,\d+", text) else text


def _whole_metres(cells: list[_Cell]) -> list[_Cell]:
    """Dòng cộng dồn ghi "1.020" là 1020 m khi đọc như số lẻ thì cọc cách nhau chưa tới nửa mét hoặc lùi lại."""
    dotted = [c for c in cells if _THOUSANDS.fullmatch(c.text)]
    if not dotted:
        return cells
    fixed = [_Cell(c.x, c.y, c.text.replace(".", "")) if c in dotted else c for c in cells]

    def steps(row: list[_Cell]) -> list[float]:
        read = [v for c in sorted(row, key=lambda c: c.x) if (v := _chainage(c.text, "total")) is not None]
        return [b - a for a, b in pairwise(read)]

    as_written, as_thousands = steps(cells), steps(fixed)
    wrong = not as_written or min(as_written) <= 0 or float(np.median(as_written)) < 0.5
    return fixed if wrong and as_thousands and min(as_thousands) > 0 else cells


def _table(cells: dict[Row, list[_Cell]]) -> tuple[Rows | None, list[dict]]:
    """Các cột của bảng như đọc được, kể cả cột thiếu số, để người dùng sửa thay vì nhập lại từ đầu."""
    levels = [(c.x, _number(c.text) if c.text != UNREADABLE else None) for c in cells.get("design", []) if _NUMBER.fullmatch(c.text) or c.text == UNREADABLE]
    kind = max(("chainage", "total"), key=lambda k: sum(_chainage(c.text, k) is not None for c in cells.get(k, [])))
    places = [(c.x, _chainage(c.text, kind)) for c in cells.get(kind, []) if c.text == UNREADABLE or _chainage(c.text, kind) is not None]
    at = sorted(x for x, _ in levels)
    if len(at) < 3 or min(b - a for a, b in pairwise(at)) <= 0.5:
        return None, []
    near = 0.45 * min(b - a for a, b in pairwise(at))
    at = sorted([*at, *(x for x, _ in places if min(abs(x - other) for other in at) > near)])

    def value(read: list[tuple[float, float | None]], x: float) -> float | None:
        match = [v for other, v in read if abs(other - x) <= near]
        return match[0] if len(match) == 1 else None

    rows = [(value(places, x), value(levels, x)) for x in at]
    steps = sorted((c.x, _number(c.text)) for c in cells.get("step", []) if _NUMBER.fullmatch(c.text))
    if not places and len(steps) == len(at) - 1 and all(a < x < b for (x, _), a, b in zip(steps, at, at[1:], strict=False)):
        total = [0.0, *np.cumsum([v for _, v in steps]).round(3).tolist()]
        rows = [(s, z) for s, (_, z) in zip(total, rows, strict=True)]
    return rows, [h.model_dump() for h in table_hints(rows, at, steps)]


def _columns(page: int, lines: list[tuple[str, BBox]], cells: dict[Row, list[_Cell]], design: list[_Cell], top: float) -> _Sheet:
    if len(design) < 3:
        raise PdfPlanError(f"Trang {page}: dòng cao độ thiết kế chỉ đọc được {len(design)} số.")
    if unread := [c for c in cells.get("design", []) if c.text == UNREADABLE]:
        raise PdfPlanError(
            f"Trang {page}: có {len(unread)} số ở dòng cao độ thiết kế không đọc rõ trên bản quét. "
            "Hãy quét lại rõ hơn (từ 300 dpi), hoặc nhập trắc dọc bằng tay."
        )
    x = np.array([c.x for c in design])
    if np.min(np.diff(x)) <= 0.5:
        raise PdfPlanError(f"Trang {page}: các số ở dòng cao độ thiết kế chồng lên nhau, không tách được cột.")
    picked = _stations(page, cells, x)
    if picked is None:
        raise PdfPlanError(
            f"Trang {page}: có cao độ thiết kế nhưng không ghép được lý trình hay khoảng cách cho từng cọc."
        )
    sta, source, notes = picked
    # Dòng khác của bảng có số nằm ngoài các cột đã đọc nghĩa là còn cọc bị sót.
    spacing = float(np.median(np.diff(x)))
    numbers = [c.x for kind in ("total", "chainage", "step") for c in cells.get(kind, []) if _chainage(c.text, "total") is not None]
    if any(at < x[0] - 0.6 * spacing or at > x[-1] + 0.6 * spacing for at in numbers):
        raise PdfPlanError(f"Trang {page}: dòng cao độ thiết kế thiếu số ở đầu hoặc cuối so với các dòng khác.")
    notes += _blanks(page, cells.get(source, []), source, x, sta) if source != "step" else []
    if source == "step":
        checked = _agrees_with_totals(cells, x, sta)
    else:
        checked = _agrees_with_steps(page, cells.get("step", []), x, sta)
    decimals = max(len(re.split(r"[.,]", c.text)[1]) if re.search(r"[.,]", c.text) else 0 for c in design)
    radii = [
        ((b[0] + b[2]) / 2, r)
        for text, b in lines
        if (b[1] + b[3]) / 2 > top and (m := _CURVE_RADIUS.search(_plain(text)))
        if (r := _radius(m[1], _LEAST_RADIUS)) >= _LEAST_RADIUS
    ]
    return _Sheet(page, sta, np.array([_number(c.text) for c in design]), x, source, decimals, radii, notes, checked)


def _agrees_with_steps(page: int, cells: list[_Cell], x: np.ndarray, sta: np.ndarray) -> bool | None:
    """Dòng khoảng cách lẻ phải bằng hiệu hai lý trình. Khác nhau là một trong hai số đã ghi sai hoặc đọc sai."""
    checked = 0
    for c in cells:
        i = int(np.searchsorted(x, c.x))
        if not _NUMBER.fullmatch(c.text) or not 0 < i < len(x):
            continue
        checked += 1
        gap = float(sta[i] - sta[i - 1])
        if abs(gap - _number(c.text)) > 0.06:
            raise PdfPlanError(
                f"Trang {page}: giữa lý trình {sta[i - 1]:.2f} và {sta[i]:.2f} m, dòng khoảng cách lẻ ghi {c.text} "
                f"nhưng hai lý trình cách nhau {gap:.2f} m. Hãy kiểm tra bản vẽ, hoặc nhập trắc dọc bằng tay."
            )
    return checked >= len(x) - 1 or None


def _agrees_with_totals(cells: dict[Row, list[_Cell]], x: np.ndarray, sta: np.ndarray) -> bool | None:
    """Cộng khoảng cách lẻ rồi so với các số cộng dồn đọc được. Sai một khoảng lẻ thì mọi số sau nó đều lệch."""
    near = 0.45 * float(np.min(np.diff(x)))
    for kind in ("total", "chainage"):
        off = {}
        for c in cells.get(kind, []):
            i = int(np.argmin(np.abs(x - c.x)))
            if (value := _chainage(c.text, kind)) is not None and abs(x[i] - c.x) <= near:
                off[i] = value - float(sta[i])
        if len(off) < max(3, 0.7 * len(x)):
            continue
        middle = float(np.median(list(off.values())))
        # Khoảng lẻ làm tròn tới xăng-ti-mét nên cộng dồn được phép lệch dần một chút.
        good = [i for i, v in off.items() if abs(v - middle) <= 0.06 + 0.003 * len(x)]
        return len(good) >= 0.9 * len(off) and min(good) <= 1 and max(good) == len(x) - 1
    return None


def _blanks(page: int, cells: list[_Cell], kind: str, x: np.ndarray, sta: np.ndarray) -> list[str]:
    """Cọc có lý trình mà không có cao độ thiết kế. Trống nhiều cọc liền thì không biết đường lên xuống ra sao ở đó."""
    near = 0.45 * float(np.min(np.diff(x)))
    blank = [c.x for c in cells if _chainage(c.text, kind) is not None and np.min(np.abs(x - c.x)) > near]
    notes = []
    for i in sorted({int(np.searchsorted(x, at)) for at in blank}):
        if i in (0, len(x)):
            raise PdfPlanError(f"Trang {page}: dòng cao độ thiết kế thiếu số ở đầu hoặc cuối so với các dòng khác.")
        count = sum(int(np.searchsorted(x, at)) == i for at in blank)
        where = f"từ lý trình {sta[i - 1]:.2f} đến {sta[i]:.2f} m"
        if count > 1:
            raise PdfPlanError(
                f"Trang {page}: {count} cọc liền nhau {where} không ghi cao độ thiết kế, nên không biết trắc dọc ở đoạn này. Hãy nhập tay."
            )
        notes.append(f"Trang {page}: một cọc {where} không ghi cao độ thiết kế. Hãy kiểm tra trắc dọc ở đoạn này.")
    return notes


def _stations(
    page: int, cells: dict[Row, list[_Cell]], x: np.ndarray
) -> tuple[np.ndarray, Literal["chainage", "total", "step"], list[str]] | None:
    """Lý trình của từng cột: ưu tiên số ghi đủ, rồi tới cộng khoảng cách lẻ."""
    near = 0.45 * float(np.min(np.diff(x)))
    full: dict[Literal["chainage", "total"], np.ndarray] = {}
    for kind in ("chainage", "total"):
        values: list[float | None] = []
        read = [(c.x, v) for c in cells.get(kind, []) if (v := _chainage(c.text, kind)) is not None]
        for at in x:
            match = [v for cx, v in read if abs(cx - at) <= near]
            values.append(match[0] if len(match) == 1 else None)
        if all(v is not None for v in values):
            full[kind] = np.array(values, dtype=float)
    if len(full) == 2:
        return _compared(page, full["chainage"], full["total"])
    for kind, values in full.items():
        return values, kind, []
    steps = sorted((c.x, _number(c.text)) for c in cells.get("step", []) if _NUMBER.fullmatch(c.text))
    if len(steps) == len(x) - 1 and all(a < cx < b for (cx, _), a, b in zip(steps, x, x[1:], strict=False)):
        return np.concatenate([[0], np.cumsum([v for _, v in steps])]), "step", []
    return None


def _compared(
    page: int, chainage: np.ndarray, total: np.ndarray
) -> tuple[np.ndarray, Literal["chainage", "total"], list[str]]:
    """Hai dòng cùng đủ số thì phải khớp nhau. Lý trình chỉ là tên cọc, chiều dài thật nằm ở dòng cộng dồn."""
    off = (chainage - chainage[0]) - (total - total[0])
    if np.max(np.abs(off)) <= 0.06:
        return chainage, "chainage", []
    if np.all(chainage == np.round(chainage)) and np.max(np.abs(off)) <= 1.01:
        return chainage[0] + total - total[0], "chainage", []  # lý trình ghi tròn mét
    jumps = np.flatnonzero(np.abs(np.diff(off)) > 0.06)
    if len(jumps) == 1 and 0 < (k := int(jumps[0])) < len(off) - 2:
        note = (
            f"Trang {page}: lý trình nhảy {off[k + 1] - off[k]:+.2f} m giữa hai cọc {chainage[k]:.2f} và {chainage[k + 1]:.2f} "
            "so với dòng cộng dồn (lý trình không liên tục). Khoảng cách lấy theo dòng cộng dồn."
        )
        return total, "total", [note]
    i = int(jumps[0]) + 1 if len(jumps) else int(np.argmax(np.abs(off)))
    raise PdfPlanError(
        f"Trang {page}: từ cọc thứ {i + 1}, lý trình {chainage[i]:.2f} không khớp khoảng cách cộng dồn {total[i]:.2f} m. "
        "Hãy kiểm tra bản vẽ, hoặc nhập trắc dọc bằng tay."
    )


def _chainage(text: str, kind: str) -> float | None:
    plain = _plain(text)
    if m := _CHAINAGE.fullmatch(plain):
        return int(m[1]) * 1000 + _number(m[2])
    return _number(plain) if kind == "total" and _NUMBER.fullmatch(plain) else None


def _check(sheet: _Sheet) -> None:
    where = f"Trang {sheet.page}"
    if np.any(np.diff(sheet.sta) <= 0):
        i = int(np.argmax(np.diff(sheet.sta) <= 0))
        raise PdfPlanError(f"{where}: lý trình không tăng dần ở cọc thứ {i + 2} ({sheet.sta[i + 1]:.2f} m).")
    # Cột đặt theo tỉ lệ ngang của bản vẽ; số nào lệch hẳn khỏi đường thẳng là đọc sai hoặc ghi sai.
    slopes = np.diff(sheet.sta) / np.diff(sheet.x)
    scale = float(np.median(slopes))
    off = sheet.sta - scale * sheet.x
    off -= np.median(off)
    # Chữ có thể bị đẩy sang bên cho khỏi chồng nhau, nên cho phép lệch vài mm trên giấy.
    allowed = max(8.0, 0.6 * float(np.median(np.diff(sheet.x)))) * scale
    if np.max(np.abs(off)) > allowed:
        i = int(np.argmax(np.abs(off)))
        raise PdfPlanError(
            f"{where}: lý trình cọc thứ {i + 1} ({sheet.sta[i]:.2f} m) không khớp vị trí của nó trên bản vẽ. "
            "Có thể số đọc sai hoặc bản vẽ cắt đoạn, hãy nhập tay."
        )


def _join(sheets: list[_Sheet]) -> tuple[np.ndarray, np.ndarray]:
    sheets.sort(key=lambda s: s.sta[0])
    sta, elev = sheets[0].sta, sheets[0].elev
    for sheet in sheets[1:]:
        gap = float(sheet.sta[0] - sta[-1])
        usual = 3 * float(np.median(np.diff(sheet.sta)))
        if gap > usual:
            raise PdfPlanError(f"Giữa các trang thiếu đoạn {gap:.1f} m trước trang {sheet.page}. Hãy chọn một trang để đọc.")
        for s, z in zip(sheet.sta, sheet.elev, strict=True):
            same = np.abs(sta - s) < 0.005
            if same.any():
                if abs(elev[same][0] - z) > 0.011:
                    raise PdfPlanError(f"Hai trang ghi cao độ khác nhau tại lý trình {s:.2f} m. Hãy chọn một trang để đọc.")
            elif s < sta[-1]:
                raise PdfPlanError(f"Các trang có lý trình chồng lên nhau tại {s:.2f} m. Hãy chọn một trang để đọc.")
            else:
                sta, elev = np.append(sta, s), np.append(elev, z)
    return sta, elev


def _is_cross_section(pg: pymupdf.Page) -> bool:
    text = _plain(page_text(pg))
    return bool(_CROSS_TITLE.search(text)) and not _PROFILE_TITLE.search(text)


def read_profile(doc: pymupdf.Document, page: int | None, scanned: bool = False) -> PdfProfileResult:
    """Chạy trong tiến trình con có giới hạn thời gian và bộ nhớ."""
    if page is None and doc.page_count > MAX_PAGES:
        raise PdfPlanError(f"Tệp có {doc.page_count} trang, hãy nhập số trang có trắc dọc.")
    numbers = [page - 1] if page else range(doc.page_count)
    sheets: list[_Sheet] = []
    skipped: list[PdfPlanError] = []
    for n in numbers:
        if page is None and _is_cross_section(doc[n]):
            continue  # bảng trắc ngang cũng có dòng cao độ thiết kế
        try:
            if sheet := _sheet(doc[n]):
                sheets.append(sheet)
        except PdfPlanError as exc:
            if page:
                raise
            skipped.append(exc)
    if not sheets:
        if skipped:
            raise skipped[0]
        no_text(doc, page, any(doc[n].get_text().strip() for n in numbers))
        raise PdfPlanError('Không tìm thấy dòng "Cao độ thiết kế" trong bảng trắc dọc. Hãy chọn trang khác hoặc nhập tay.')
    if len(sheets) > 1 and any(s.source == "step" for s in sheets):
        raise PdfPlanError("Trắc dọc nằm trên nhiều trang mà chỉ ghi khoảng cách lẻ. Hãy chọn một trang để đọc.")
    sta, elev = _join(sheets)
    decimals = max(s.decimals for s in sheets)
    if scanned and any(s.checked is False for s in sheets):
        raise PdfPlanError(
            "Trên bản quét, dòng khoảng cách lẻ và dòng cộng dồn không khớp nhau, có số bị đọc sai. "
            "Hãy quét lại rõ hơn (từ 300 dpi), hoặc nhập trắc dọc bằng tay.",
            list(zip(sta.tolist(), elev.tolist(), strict=True)),
        )
    if scanned and not all(s.checked for s in sheets):
        skipped_check = "Số đọc từ bản quét có thể sai, và bảng không có dòng khoảng cách thứ hai để kiểm chéo lý trình. Hãy đối chiếu từng cọc với bản vẽ."
    else:
        skipped_check = "Số đọc từ bản quét có thể sai. Hãy đối chiếu với bản vẽ trước khi dùng."
    warnings = [f"Đã bỏ qua một trang vì không đọc được. {why}" for why in skipped]
    warnings += [note for s in sheets for note in s.notes]
    if scanned:
        warnings.insert(0, skipped_check)
    return _result(sheets, sta, elev, decimals, sheets[0].source, warnings, strict=scanned)


def _result(
    sheets: list[_Sheet],
    sta: np.ndarray,
    elev: np.ndarray,
    decimals: int,
    source: Literal["chainage", "total", "step", "typed"],
    warnings: list[str],
    strict: bool,
) -> PdfProfileResult:
    """Khớp bảng cọc thành đỉnh đổi dốc. `strict`: số chưa ai xem lại nên từ chối cả đoạn dốc quá ít cọc."""
    try:
        return _fitted(sheets, sta, elev, decimals, source, warnings, strict)
    except PdfPlanError as exc:
        rows: Rows = list(zip(sta.tolist(), elev.tolist(), strict=True))
        raise PdfPlanError(str(exc), rows, [h.model_dump() for h in odd_levels(rows)]) from None


def _fitted(
    sheets: list[_Sheet], sta: np.ndarray, elev: np.ndarray, decimals: int, source, warnings: list[str], strict: bool
) -> PdfProfileResult:
    start = float(sta[0])
    sta = sta - start
    if decimals < 2:
        warnings.append(f"Cao độ trên bản vẽ chỉ ghi {decimals} số lẻ, nên đỉnh đổi dốc và cong đứng chỉ gần đúng.")
    tolerance = max(0.012, 1.2 * 10.0**-decimals)
    if bad := suspect_stake(sta, elev, tolerance):
        i, expected = bad
        raise PdfPlanError(
            f"Cao độ thiết kế {elev[i]:.2f} m ở cọc thứ {i + 1} (cách đầu {sta[i]:.2f} m) lệch hẳn các cọc bên cạnh, "
            f"đáng lẽ khoảng {expected:.2f} m. Hãy kiểm tra bản vẽ, hoặc nhập trắc dọc bằng tay."
        )
    line = fit_grade(sta, elev, tolerance)
    if line is None:
        raise PdfPlanError(
            f"Đọc được cao độ của {len(sta)} cọc nhưng không khớp thành các dốc và cong đứng. "
            "Có thể một số bị đọc sai hoặc cọc quá thưa, hãy nhập tay."
        )
    if kink := _kink(sta, elev, [v.sta for v in line.vertices]):
        if strict:
            raise PdfPlanError(
                f"{kink}, có thể một cao độ trên bản quét bị đọc sai. "
                "Hãy quét lại rõ hơn (từ 300 dpi), hoặc nhập trắc dọc bằng tay."
            )
        if source == "typed":
            warnings.append(f"{kink}. Hãy đối chiếu lại các cao độ này với bản vẽ.")
    points = []
    for k, v in enumerate(line.vertices):
        radius = None
        if v.curve_length:
            before, after = line.vertices[k - 1], line.vertices[k + 1]
            change = (after.elev - v.elev) / (after.sta - v.sta) - (v.elev - before.elev) / (v.sta - before.sta)
            radius = v.curve_length / abs(change)
        label = _label_near(sheets, v.sta + start) if 0 < k < len(line.vertices) - 1 else None
        points.append(
            ProfileVertex(
                sta=round(v.sta, 2),
                elev=round(v.elev, 3),
                curve_length=v.curve_length and round(v.curve_length, 1),
                curve_uncertainty=v.curve_sigma and round(min(2 * v.curve_sigma, v.curve_length or 0), 1),
                radius_m=radius and round(radius, 0),
                label_radius_m=label,
            )
        )
        name = f"Đỉnh tại {v.sta:.0f} m"
        if v.curve_length and v.curve_sigma and 2 * v.curve_sigma > v.curve_length:
            warnings.append(f"{name}: các cọc không đủ để biết chắc chiều dài cong đứng. Hãy đối chiếu với bản vẽ.")
        elif v.curve_length and v.curve_sigma and 2 * v.curve_sigma > 0.1 * v.curve_length:
            warnings.append(f"{name}: chiều dài cong đứng chỉ chắc trong khoảng ± {2 * v.curve_sigma:.0f} m.")
        if label and radius and abs(radius - label) > max(0.05 * label, 2 * (v.curve_sigma or 0) / v.curve_length * radius):
            warnings.append(f"{name}: bán kính suy từ cao độ là {radius:.0f} m, bản vẽ ghi R={label:g}. Hãy kiểm tra lại.")
        elif label and not radius and 0 < k < len(line.vertices) - 1:
            warnings.append(f"{name}: bản vẽ ghi R={label:g} nhưng cọc quá thưa để thấy đường cong. Hãy tự nhập chiều dài.")
    _part(points)
    return PdfProfileResult(
        pages=sorted(s.page for s in sheets),
        start_chainage=start if source != "step" else None,
        length_m=round(float(sta[-1]), 3),
        points=points,
        stakes=[(round(float(s), 3), float(z)) for s, z in zip(sta, elev, strict=True)],
        max_deviation_m=round(line.deviation, 4),
        source=source,
        warnings=warnings,
    )


def _part(points: list[ProfileVertex]) -> None:
    """Hai cong đứng chạm nhau thì làm tròn có thể thành chồng nhau vài xăng-ti-mét, và bảng đỉnh sẽ bị từ chối."""
    for a, b in pairwise(points):
        over = ((a.curve_length or 0) + (b.curve_length or 0)) / 2 - (b.sta - a.sta) + 0.005
        if 0 < over <= 1:
            longer = max((a, b), key=lambda p: p.curve_length or 0)
            longer.curve_length = floor((longer.curve_length - 2 * over) * 10) / 10


def _kink(sta: np.ndarray, elev: np.ndarray, vertices: list[float]) -> str | None:
    """Một cao độ đọc sai vài đề-xi-mét tạo ra dốc ngắn chỉ có hai ba cọc. Bản quét thì không tin đoạn dốc như vậy."""
    for a, b in pairwise(vertices):
        inside = np.flatnonzero((sta >= a - 0.5) & (sta <= b + 0.5))
        if len(inside) < 4 and len(vertices) > 2:
            read = ", ".join(f"{elev[i]:g} m ở {sta[i]:.2f}" for i in inside)
            return f"Đoạn dốc từ {a:.0f} đến {b:.0f} m chỉ có {len(inside)} cọc ({read})"
    return None


def _label_near(sheets: list[_Sheet], sta: float) -> float | None:
    """R ghi phía trên bảng, gần đỉnh nhất trong khoảng một cọc rưỡi; có hai số ngang nhau thì bỏ."""
    for sheet in sheets:
        if not sheet.sta[0] <= sta <= sheet.sta[-1]:
            continue
        x = float(np.interp(sta, sheet.sta, sheet.x))
        reach = max(1.5 * float(np.median(np.diff(sheet.x))), 40)
        near = {r for at, r in sheet.radii if abs(at - x) <= reach}
        return near.pop() if len(near) == 1 else None
    return None
