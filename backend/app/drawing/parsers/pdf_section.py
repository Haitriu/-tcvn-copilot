"""Đọc mặt cắt ngang điển hình từ dãy kích thước trong bản vẽ PDF.

Mỗi con số nằm giữa dải nó ghi, nên tâm các số phải tỉ lệ với bề rộng cộng dồn. Dãy số không thỏa điều này
không phải là dãy kích thước. Tên dải lấy từ chữ trên bản vẽ; dải không có tên thì để trống, không đoán.
"""

import re
from itertools import groupby, pairwise, takewhile
from typing import Literal

import numpy as np
import pymupdf
from app.drawing.parsers.pdf import (
    _TOO_HEAVY,
    SCANNED_PAGE,
    PdfPlanError,
    _guarded,
    _number,
    _plain,
    _reading_direction,
    _turned,
    no_text,
)
from app.drawing.viet_fonts import page_words
from pydantic import BaseModel

MAX_PAGES = 40
MAX_SECTIONS = 6
type Kind = Literal["lane", "shoulder", "soil", "median", "safety", "sidewalk", "other"]
_WIDTH = re.compile(r"\(?(?:B=)?(?:(\d{1,2})[X×*])?(\d{1,5}(?:[.,]\d{1,3})?)(?:\(?M\)?)?(?:=\d+(?:[.,]\d+)?M?)?\)?")
#: Thứ tự có nghĩa: "làn dừng khẩn cấp" và "lề đất" phải xét trước "làn xe" và "lề".
_KINDS: list[tuple[Kind, re.Pattern[str]]] = [
    ("shoulder", re.compile(r"DUNG (?:XE )?KHAN CAP|LE GIA CO|EMERGENCY|HARD SHOULDER")),
    ("soil", re.compile(r"\bLE DAT|\bLE DAP|\bLE KHONG GIA CO|\bLE TRONG CO|SOFT SHOULDER|VERGE")),
    ("safety", re.compile(r"\bAN TOAN\b|\bDAI MEP\b|EDGE STRIP")),
    ("median", re.compile(r"PHAN CACH|\b[DG]PC\b|MEDIAN")),
    ("sidewalk", re.compile(r"VIA HE|HE DUONG|\bHE PHO|SIDEWALK|FOOTWAY")),
    ("other", re.compile(r"THO SO|XE MAY|XE DAP|HON HOP|DAI CAY|DAI TRONG|RANH|TALUY|LAN CAN|GO CHAN|BO VIA")),
    ("lane", re.compile(r"\bLAN (?:XE|O ?TO|CO GIOI)|\bLAN \d|\bLAN$|XE CHAY|MAT DUONG|\bLANE|CARRIAGEWAY")),
    ("shoulder", re.compile(r"\bLE\b|SHOULDER")),
]  # fmt: skip
_ONE_WAY = re.compile(r"\bMOT CHIEU\b|\b1 CHIEU\b|\bNHANH\b|\bONE[ -]WAY\b|\bRAMP\b")
_NAMES: dict[Kind, str] = {
    "lane": "làn xe", "shoulder": "lề gia cố", "soil": "lề đất", "median": "dải phân cách", "safety": "dải an toàn",
    "sidewalk": "vỉa hè", "other": "dải khác",
}  # fmt: skip


class Strip(BaseModel):
    width: float  # m, cả dải
    count: int | None  # số làn khi bản vẽ ghi dạng 2x3.75
    kind: Kind | None
    label: str | None  # chữ trên bản vẽ; None khi loại dải suy từ bên đối xứng


class HalfSection(BaseModel):
    lanes: int
    lane_width: float
    shoulder_width: float


class ReadSection(BaseModel):
    page: int
    strips: list[Strip]  # trái sang phải
    total_width: float
    left: HalfSection | None  # None: chưa đủ căn cứ để điền
    right: HalfSection | None  # chỉ có khi khác bên trái
    median_width: float | None
    warnings: list[str]


class PdfSectionResult(BaseModel):
    sections: list[ReadSection]


class _Word:
    __slots__ = ("count", "size", "text", "value", "x", "y")

    def __init__(self, text: str, x: float, y: float, size: float) -> None:
        self.text, self.x, self.y, self.size = text, x, y, size
        found = _WIDTH.fullmatch(_plain(text).replace(" ", ""))
        self.count = int(found[1]) if found and found[1] else None
        self.value = _number(found[2]) * (self.count or 1) if found else None


def read_pdf_section(data: bytes, page: int | None = None) -> PdfSectionResult:
    """Các mặt cắt có dãy kích thước đọc được ở một trang, hoặc ở mọi trang khi bỏ trống `page`."""

    def read(data: bytes, page: int | None, scanned: bool = False) -> PdfSectionResult:
        return PdfSectionResult.model_validate_json(_guarded(data, {"section": True, "page": page, "scanned": scanned}))

    try:
        return read(data, page)
    except PdfPlanError as exc:
        if str(exc) == SCANNED_PAGE:
            from app.drawing.parsers.scan_text import with_scanned_text  # tránh nhập vòng

            return with_scanned_text(data, page, lambda text, number: read(text, number, scanned=True), upright=False)
        if str(exc) != _TOO_HEAVY:
            raise
        raise PdfPlanError("Tệp quá nặng để tìm mặt cắt một lần. Hãy nhập số trang có mặt cắt ngang.") from None


def _phrases(pg: pymupdf.Page) -> list[_Word]:
    """Từng cụm chữ. MuPDF hay nối các số nằm sát nhau thành một dòng, nên tách theo từ rồi mới ghép tên."""
    out: list[_Word] = []
    along = _reading_direction(pg, lambda text: sum(bool(_WIDTH.fullmatch(_plain(t))) for t in text.split()))

    def add(words: list) -> None:
        boxes = [_turned(w[:4], along) for w in words]
        x0, y0, x1, y1 = (pick(b[i] for b in boxes) for i, pick in enumerate((min, min, max, max)))
        out.append(_Word(" ".join(w[4] for w in words), (x0 + x1) / 2, (y0 + y1) / 2, y1 - y0))

    for _, line in groupby(page_words(pg), key=lambda w: (w[5], w[6])):
        words = list(line)
        joined = " ".join(w[4] for w in words)
        if _WIDTH.fullmatch(_plain(joined).replace(" ", "")) and re.search(r"[xX×*]", joined):
            add(words)  # "2 x 3.75"
        elif all(_WIDTH.fullmatch(_plain(w[4])) for w in words):
            for w in words:
                add([w])
        else:
            add(words)
    return out


def _chains(words: list[_Word]) -> list[list[_Word]]:
    """Các dãy số cùng hàng ngang mà vị trí khớp với bề rộng cộng dồn."""
    numbers = sorted((w for w in words if w.value), key=lambda w: w.y)
    rows: list[list[_Word]] = []
    for word in numbers:
        if rows and word.y - rows[-1][-1].y <= 0.4 * max(word.size, 6):
            rows[-1].append(word)
        else:
            rows.append([word])
    found = []
    for row in rows:
        row.sort(key=lambda w: w.x)
        start = 0
        while start <= len(row) - 3:
            end = next((e for e in range(min(len(row), start + 30), start + 2, -1) if _to_scale(row[start:e])), None)
            if end:
                found.append(row[start:end])
            start = end or start + 1
    return found


def _to_scale(chain: list[_Word]) -> bool:
    width = np.array([w.value for w in chain], dtype=float)
    middle = np.cumsum(width) - width / 2
    x = np.array([w.x for w in chain])
    basis = np.column_stack([np.ones_like(middle), middle])
    (_, scale), *_ = np.linalg.lstsq(basis, x, rcond=None)
    off = np.abs(basis @ np.linalg.lstsq(basis, x, rcond=None)[0] - x)
    # Ba số đều nhau, cách đều nhau thì hàng số nào cũng vừa: phải có ít nhất hai bề rộng khác nhau.
    return bool(scale > 0 and len(set(width)) > 1 and np.max(off) <= max(2.5, 0.012 * scale * width.sum()))


def _edges(chain: list[_Word]) -> np.ndarray:
    """Hoành độ các mép dải trên giấy."""
    width = np.array([w.value for w in chain], dtype=float)
    edge = np.concatenate([[0], np.cumsum(width)])
    scale, start = np.polyfit(edge[:-1] + width / 2, np.array([w.x for w in chain]), 1)
    return start + scale * edge


def _reach(edges: np.ndarray) -> float:
    return max(120.0, 0.5 * float(edges[-1] - edges[0]))


def _kind(word: _Word) -> Kind | None:
    if word.value is not None or len(word.text) > 50:
        return None
    plain = _plain(word.text)
    return next((k for k, pattern in _KINDS if pattern.search(plain)), None)


def _named(
    chain: list[_Word], words: list[_Word], chains: list[list[_Word]]
) -> list[tuple[Kind, str | None] | None]:
    """Tên của từng dải: chữ gần hàng số nhất nằm trong bề ngang của dải.

    Tên của một mặt cắt nằm cùng phía trên hoặc dưới hàng số; phía kia có thể là tên của mặt cắt bên cạnh.
    """
    edges, level = _edges(chain), chain[0].y
    width = [w.value for w in chain]
    reach = _reach(edges)
    # Hàng số của các mặt cắt khác nằm trên hoặc dưới mặt cắt này.
    levels = [c[0].y for c in chains if c is not chain and _edges(c)[0] < edges[-1] and _edges(c)[-1] > edges[0]]
    sides: dict[bool, list[tuple[float, Kind, str] | None]] = {}
    for above in (True, False):
        limit = min((abs(y - level) for y in levels if (y > level) == above and abs(y - level) > 1), default=reach)
        near = [(abs(w.y - level), kind, w) for w in words if (w.y > level) == above and abs(w.y - level) <= min(reach, limit) and (kind := _kind(w))]
        sides[above] = [
            min(((gap, kind, w.text.strip()) for gap, kind, w in near if a <= w.x <= b), default=None) for a, b in pairwise(edges)
        ]

    def rank(above: bool) -> tuple[int, bool, float]:
        gaps = [n[0] for n in sides[above] if n]
        # Phía có mặt cắt khác thì tên có thể là của mặt cắt đó, dù nằm gần hàng số này hơn.
        return -len(gaps), any((y > level) == above and abs(y - level) <= reach for y in levels), sum(gaps)

    first = min((True, False), key=rank)
    names: list[tuple[Kind, str | None] | None] = []
    for own, other in zip(sides[first], sides[not first], strict=True):
        # Tên ở phía kia chỉ dùng khi không gần hàng số của mặt cắt khác hơn.
        if other and any((y > level) != first and abs(y - level) < 2 * other[0] for y in levels):
            other = None
        found = own or other
        names.append(found and (found[1], found[2]))
    # Bản vẽ thường chỉ ghi tên một bên; bên kia đối xứng cùng bề rộng thì cùng loại.
    n = len(chain)
    if all(abs(width[i] - width[n - 1 - i]) < 1e-6 for i in range(n)):
        names = [name or ((other[0], None) if (other := names[n - 1 - i]) else None) for i, name in enumerate(names)]
    return names


def _cut_short(chain: list[_Word], names: list, words: list[_Word], chains: list[list[_Word]]) -> str | None:
    """Dấu hiệu còn dải nằm ngoài dãy số đọc được: số cùng hàng, số tổng lớn hơn, hoặc tên dải ở ngoài mép."""
    edges, level = _edges(chain), chain[0].y
    span = float(edges[-1] - edges[0])
    taken = {id(w) for c in chains for w in c}
    others = [(e[0], e[-1]) for c in chains if c is not chain for e in [_edges(c)]]
    total = sum(w.value for w in chain)
    for word in words:
        gap = abs(word.y - level)
        if id(word) in taken or gap > _reach(edges):
            continue
        past = max(edges[0] - word.x, word.x - edges[-1])
        beside = 0 < past <= max(30.0, 0.25 * span) and not any(a <= word.x <= b for a, b in others)
        if beside and gap <= 0.5 * max(word.size, 6) and re.search(r"\d", word.text):
            return f'số "{word.text.strip()}" cùng hàng nằm ngoài các dải đã đọc'
        middle = abs(word.x - (edges[0] + edges[-1]) / 2) <= 0.12 * span
        if word.value and not word.count and middle and total * 1.002 < word.value <= 2 * total:
            return f"bản vẽ ghi tổng {word.value:g} nhưng các dải đọc được cộng lại chỉ {total:g}"
        if beside and (kind := _kind(word)) and kind != "other":
            last = names[0] if word.x < edges[0] else names[-1]
            if last is None or last[0] != kind:
                return f'tên dải "{word.text.strip()}" nằm ngoài các dải đã đọc'
    return None


def _unit(total: float, lanes: list[float], text: str) -> float | None:
    """Mét trên một đơn vị ghi. Dựa vào chữ "đơn vị", rồi tổng bề rộng và bề rộng phần xe chạy có hợp lý không."""
    fits = [u for u in (1.0, 0.01, 0.001) if 3 <= total * u <= 90 and all(2 <= w * u <= 30 for w in lanes)]
    if m := re.search(r"(?:DON VI|KICH THUOC|UNIT)[^.;]{0,40}?\b(MM|CM|M(?:ET)?)\b", text):
        # Câu ghi chú có thể nói về cao độ, nên chỉ tin khi bề rộng tính ra hợp lý.
        noted = {"MM": 0.001, "CM": 0.01}.get(m[1], 1.0)
        if noted in fits:
            return noted
    return fits[0] if len(fits) == 1 else None


def _outside(strips: list[Strip]) -> list[Strip]:
    """Các dải nằm ngoài phần xe chạy. `strips` xếp từ mép đường vào tim."""
    return list(takewhile(lambda s: s.kind != "lane", strips))


def _half(strips: list[Strip]) -> tuple[HalfSection | None, str]:
    """`strips` xếp từ mép đường vào tim."""
    lanes = [s for s in strips if s.kind == "lane"]
    if not lanes:
        return None, "không thấy làn xe"
    each = []
    for s in lanes:
        if s.count is None and s.width > 5:
            return None, f"phần xe chạy rộng {s.width:g} m không ghi mấy làn"
        each += [round(s.width / (s.count or 1), 3)] * (s.count or 1)
    if len(set(each)) > 1:
        return None, "các làn rộng khác nhau"
    shoulder = round(sum(s.width for s in _outside(strips) if s.kind == "shoulder"), 3)
    return HalfSection(lanes=len(each), lane_width=each[0], shoulder_width=shoulder), ""


def _read_chain(
    page: int, chain: list[_Word], words: list[_Word], text: str, chains: list[list[_Word]]
) -> ReadSection | None:
    names = _named(chain, words, chains)
    if not any(names):
        return None  # dãy số khớp tỉ lệ nhưng không có tên dải: có thể là kích thước khác
    lanes = [w.value / (w.count or 1) for w, name in zip(chain, names, strict=True) if name and name[0] == "lane"]
    total = sum(w.value for w in chain)
    unit = _unit(total, lanes, text)
    if unit is None:
        return None
    strips = [
        Strip(width=round(w.value * unit, 3), count=w.count, kind=name and name[0], label=name and name[1])
        for w, name in zip(chain, names, strict=True)
    ]
    section = ReadSection(
        page=page, strips=strips, total_width=round(total * unit, 3), left=None, right=None, median_width=None, warnings=[]
    )
    unknown = [s for s in strips if s.kind is None]
    if unknown:
        widths = ", ".join(f"{s.width:g}" for s in unknown)
        section.warnings.append(f"Bản vẽ không ghi tên các dải rộng {widths} m, nên chưa tự điền. Hãy đối chiếu rồi nhập tay.")
        return section
    if why := _cut_short(chain, names, words, chains):
        section.warnings.append(f"Có thể còn thiếu dải ở mép ({why}), nên chưa tự điền. Hãy đối chiếu rồi nhập tay.")
        return section
    halves = _split(strips)
    if halves is None:
        section.warnings.append("Không xác định được tim đường để chia hai bên, có thể là đường một chiều. Hãy nhập tay.")
        return section
    left, median, right = halves
    right = right[::-1]
    sides = [_half(left), _half(right)]
    problems = [why for half, why in sides if half is None]
    if problems:
        section.warnings.append(f"Chưa tự điền được vì {problems[0]}. Hãy nhập tay.")
        return section
    if not any(s.kind == "median" for s in strips):
        if _ONE_WAY.search(text):
            half = sides[0][0]
            section.warnings.append(
                f"Trang này có ghi đường một chiều hoặc nhánh, nên chưa tự điền. Nếu đúng là một chiều, hãy đánh dấu "
                f"Đường một chiều rồi nhập tổng {2 * half.lanes} làn, mỗi làn {half.lane_width:g} m, lề {half.shoulder_width:g} m."
            )
            return section
        section.warnings.append("Bản vẽ không có dải phân cách nên hệ thống coi là đường hai chiều. Hãy kiểm tra lại.")
    section.left = sides[0][0]
    section.right = sides[1][0] if sides[1][0] != sides[0][0] else None
    section.median_width = median
    inner = [s for half in (left, right) for s in half[len(_outside(half)) :] if s.kind == "shoulder"]
    if inner:
        widths = " + ".join(f"{s.width:g}" for s in inner)
        section.warnings.append(f"Lề phía trong ({widths} m) không được cộng vào lề ngoài, vì mô hình chưa có chỗ cho dải này.")
    for kind in ("soil", "safety", "sidewalk", "other"):
        if some := [s for s in strips if s.kind == kind]:
            widths = " + ".join(f"{s.width:g}" for s in some)
            section.warnings.append(f"Mô hình chưa có chỗ cho {_NAMES[kind]} ({widths} m), nên bề rộng này không được đưa vào.")
    return section


def _split(strips: list[Strip]) -> tuple[list[Strip], float, list[Strip]] | None:
    medians = [i for i, s in enumerate(strips) if s.kind == "median"]
    if len(medians) == 1:
        i = medians[0]
        return strips[:i], strips[i].width, strips[i + 1 :]
    if medians:
        return None
    # Không có dải phân cách: chia ở giữa khi hai nửa là ảnh gương của nhau.
    half, odd = divmod(len(strips), 2)
    if [(s.kind, s.width, s.count) for s in strips] != [(s.kind, s.width, s.count) for s in reversed(strips)]:
        return None
    if not odd:
        return strips[:half], 0.0, strips[half:]
    middle = strips[half]
    if middle.kind != "lane" or not middle.count or middle.count % 2:
        return None
    side = Strip(width=middle.width / 2, count=middle.count // 2, kind="lane", label=middle.label)
    return [*strips[:half], side], 0.0, [side, *strips[half + 1 :]]


def read_section(doc: pymupdf.Document, page: int | None, scanned: bool = False) -> PdfSectionResult:
    """Chạy trong tiến trình con có giới hạn thời gian và bộ nhớ."""
    if page is None and doc.page_count > MAX_PAGES:
        raise PdfPlanError(f"Tệp có {doc.page_count} trang, hãy nhập số trang có mặt cắt ngang.")
    numbers = [page - 1] if page else range(doc.page_count)
    found: list[ReadSection] = []
    any_text = False
    totals: dict[int, set[float]] = {}  # mọi số đứng riêng trên trang, đổi ra mét theo từng đơn vị có thể
    for n in numbers:
        words = _phrases(doc[n])
        any_text = any_text or bool(words)
        totals[n + 1] = {round(w.value * u, 3) for w in words if w.value and not w.count for u in (1, 0.01, 0.001)}
        text = " . ".join(_plain(w.text) for w in words)
        chains = _chains(words)
        for chain in chains:
            section = _read_chain(n + 1, chain, words, text, chains)
            if section and all(section.strips != other.strips for other in found):
                found.append(section)
    if not found:
        no_text(doc, page, any_text)
        raise PdfPlanError(
            "Không tìm thấy mặt cắt ngang có dãy kích thước và tên từng dải (làn xe, lề, dải phân cách). "
            "Hãy chọn trang khác hoặc nhập tay."
        )
    if scanned:
        for section in found:
            if section.total_width not in totals[section.page]:
                section.left = section.right = section.median_width = None
                why = "Trên bản quét không đọc được số tổng bề rộng khớp với các dải, có thể thiếu dải hoặc đọc sai số"
                section.warnings = [f"{why}, nên chưa tự điền. Hãy đối chiếu rồi nhập tay."]
            section.warnings.insert(0, "Số đọc từ bản quét có thể sai. Hãy đối chiếu từng bề rộng với bản vẽ trước khi dùng.")
    found.sort(key=lambda s: (s.left is None, -len(s.strips)))
    return PdfSectionResult(sections=found[:MAX_SECTIONS])
