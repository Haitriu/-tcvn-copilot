"""Đọc chữ trên trang quét bằng Tesseract. Không cài Tesseract thì bỏ qua, trang vẫn được đánh dấu cần OCR.

Chữ nhận dạng có thể sai dấu, sai số và mất kẻ bảng, nên nơi hiển thị phải kèm `SCAN_NOTE`.
"""

import os
import re
import shutil
import subprocess
from collections.abc import Callable, Collection, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import cache, partial
from pathlib import Path
from typing import Any

SCAN_NOTE = "Chữ đọc tự động từ bản quét, có thể sai dấu hoặc sai số. Hãy đối chiếu bản gốc trước khi dùng."
DPI = 300
PAGE_TIMEOUT = 120
NOTES = "\f"  # dòng đánh dấu: từ đây tới hết trang là chú thích dưới vạch kẻ
# Chữ I hoa trong số chương La Mã hay bị đọc thành T, l, | hoặc H.
_CHAPTER = re.compile(r"^[\W_]*(Chương|CHƯƠNG|Phụ lục|PHỤ LỤC)\s+([IVXTHLl|1ÏỊÍ]{1,6})$")
# Đầu khoản dính vết bẩn ("__ 6. Chủ đầu tư", "| 11. Tổ chức") hoặc dấu chấm đọc thành dấu phẩy.
_CLAUSE = re.compile(r"^[\s\-–—_.|“\"]*(\d{1,2})[.,]\s+(?=[A-ZÀ-ỸĐ])")
# Chỉ số chú thích nhỏ sau số điều, số khoản, chữ điểm ("5.”8 Người", "c)#° (được bãi bỏ)") thường đọc sai nên bỏ hẳn.
_INDEX = re.compile(r"^[\s\-–—_|:]*(?:((?:Điều )?\d{1,3}[a-zđ]?)[.,]|([a-zđ]\)))\S{0,4}\s+(?=[A-ZÀ-ỸĐ(])")
# Số 1 đọc thành ngoặc hoặc chữ: "khoản ] Điều này", "ngày 3] tháng 12", "không quá l4 ngày".
_ONE = re.compile(r"(?<=[Kk]hoản )[\]Il|](?=[\s,;.]|$)|(?<=\s[0-3])\](?=\s)|(?<!\w)l(?=\d(?!\w))|(?<=\s[0-3])l(?= tháng)")
_EIGHT = re.compile(r"\b([Kk]hoản|Điều) §(?=[\s,;.]|$)")
_KMH = re.compile(r"\bkm[ií]h\b")
_ROMAN = str.maketrans({"T": "I", "l": "I", "|": "I", "1": "I", "L": "I", "Ï": "I", "Ị": "I", "Í": "I", "H": "II"})
# Chữ điểm đọc thành ký hiệu: "ø)" là g), "©)" là c), "đd)" là đ), "¡)" là i). Số 8 đứng riêng trước dấu chấm hay thành "§.".
_POINT = re.compile(r"^[\s\-–—_|:.]*([a-zđø©¡]|[cđ][dđ])\)\s+(?=[A-ZÀ-ỸĐ(])")
_POINTS = {"ø": "g", "©": "c", "¡": "i", "đd": "đ", "cđ": "đ", "dđ": "đ"}
_LETTERS = "abcdđeghiklmnopqrstuvxy"
_POINT_LINE = re.compile(rf"^([{_LETTERS}])\) ")
_NEW_CLAUSE = re.compile(r"^(?:Điều )?\d{1,3}[a-zđ]?\. ")
_EIGHTH = re.compile(r"^§\. (?=[A-ZÀ-ỸĐ])")
# Vết bẩn trước tên điều. Dấu ngoặc kép thì giữ, vì đó là điều của luật khác được trích lại.
_ARTICLE = re.compile(r"^[\s\-–—_|:.]+(?=Điều \d{1,3}[a-zđ]?\. [A-ZÀ-ỸĐ])")
type PageReader = Callable[[Path, list[int]], dict[int, list[str]]]


@cache
def available() -> bool:
    if shutil.which("tesseract") is None:
        return False
    found = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=30, check=False)
    return "vie" in found.stdout.split()


def rule_at(page: Any) -> float | None:
    """Vị trí vạch kẻ ngắn ngăn chú thích, theo tỷ lệ chiều cao trang. Văn bản hợp nhất kẻ vạch này sát lề trái."""
    import numpy as np
    import pymupdf

    pix = page.get_pixmap(dpi=100, colorspace=pymupdf.csGRAY)
    dark = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width] < 140
    for y in range(int(pix.height * 0.15), int(pix.height * 0.96)):
        row = np.diff(np.concatenate(([0], dark[y - 1:y + 2].any(axis=0).astype(int), [0])))
        starts, ends = np.flatnonzero(row == 1), np.flatnonzero(row == -1)
        if len(starts):
            i = int((ends - starts).argmax())
            if 0.18 < (ends[i] - starts[i]) / pix.width < 0.3 and starts[i] < 0.25 * pix.width:
                return y / pix.height
    return None


def _images(path: Path, pages: Iterable[int], notes: bool) -> Iterator[list[bytes]]:
    """Ảnh từng trang. Có vạch chú thích thì tách thành hai ảnh, để chú thích không lẫn vào điều khoản."""
    import pymupdf

    with pymupdf.open(path) as pdf:
        for number in pages:
            page = pdf[number - 1]
            # Giới hạn điểm ảnh để trang khổ lớn không chiếm hết bộ nhớ.
            dpi = min(DPI, int(72 * 6000 / max(page.rect.width, page.rect.height)))
            cut = rule_at(page) if notes else None
            r = page.rect
            parts = [r] if cut is None else [pymupdf.Rect(r.x0, r.y0, r.x1, r.y0 + (cut - 0.002) * r.height),
                                             pymupdf.Rect(r.x0, r.y0 + (cut + 0.004) * r.height, r.x1, r.y1)]
            yield [page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, clip=part).tobytes("png") for part in parts]


def _read(image: bytes, layout: str = "4") -> list[str]:
    done = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "vie", "--psm", layout], input=image, capture_output=True,
        timeout=PAGE_TIMEOUT, check=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    )
    return keep(done.stdout.decode("utf-8").splitlines())


def _read_page(images: list[bytes], whole: bool, has_notes: bool) -> list[str]:
    body, *notes = (_read(image, "6") if whole else _read(image) for image in images)
    if not has_notes:
        return body
    body = [_INDEX.sub(lambda m: f"{m[1]}. " if m[1] else f"{m[2]} ", line) for line in body]
    return [*body, NOTES, *notes[0]] if notes else body


def keep(lines: list[str]) -> list[str]:
    """Bỏ dòng rác từ con dấu, chữ ký: không có số và ít hơn hai chữ cái liền nhau, hoặc phần lớn là ký hiệu."""
    kept = []
    for line in lines:
        solid = [c for c in line if not c.isspace()]
        good = sum(c.isalnum() for c in solid)
        if solid and 2 * good >= len(solid) and (any(c.isdigit() for c in solid) or good >= 2):
            chapter = _CHAPTER.match(line.strip())
            kept.append(f"{chapter[1]} {chapter[2].translate(_ROMAN)}" if chapter else _KMH.sub("km/h", _EIGHT.sub(r"\1 8", _ONE.sub("1", _heading(line)))))
    return kept


def _heading(line: str) -> str:
    """Sửa phần đánh số ở đầu dòng; các lỗi này lặp lại ở mọi bản quét và chỉ có một cách hiểu."""
    line = _POINT.sub(lambda m: f"{_POINTS.get(m[1], m[1])}) ", _ARTICLE.sub("", line))
    return _CLAUSE.sub(r"\1. ", _EIGHTH.sub("8. ", line))


def points_in_order(pages: dict[int, list[str]]) -> None:
    """Sửa chữ điểm đọc lẫn (d và đ, c và e, g và q) khi điểm trước và điểm sau cùng cho thấy chữ đúng.

    Chỉ thiếu một phía thì để nguyên: có thể cả dòng của điểm ở giữa bị mất, không phải đọc sai chữ.
    """
    found: list[tuple[list[str], int, str]] = []  # (dòng của trang, vị trí, chữ điểm; "" là đầu khoản hoặc đầu điều)
    for number in sorted(pages):
        for i, line in enumerate(lines := pages[number]):
            if m := _POINT_LINE.match(line):
                found.append((lines, i, m[1]))
            elif _NEW_CLAUSE.match(line):
                found.append((lines, i, ""))
    previous = -1
    for n, (lines, i, letter) in enumerate(found):
        if not letter:
            previous = -1
            continue
        due = _LETTERS[previous + 1:previous + 2]
        after = found[n + 1][2] if n + 1 < len(found) else ""
        if letter != due and _alike(letter, due) and after and _alike(after, _LETTERS[previous + 2:previous + 3]):
            letter = due
            lines[i] = letter + lines[i][1:]
        previous = _LETTERS.index(letter)


def _alike(read: str, due: str) -> bool:
    return bool(due) and (read == due or any(read in pair and due in pair for pair in ("dđ", "ce", "gq")))


def _respell(words: dict[str, str]) -> Callable[[str], str]:
    """Thay nguyên từ hoặc cụm từ, giữ kiểu chữ hoa. Chỉ dùng cho lỗi mà cách đọc sai không thể là chữ đúng trong tệp đó."""
    if not words:
        return lambda line: line
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, sorted(words, key=len, reverse=True))) + r")\b", re.IGNORECASE)

    def fix(match: re.Match[str]) -> str:
        found, right = match[0], words[match[0].lower()]
        return right.upper() if found.isupper() else right[0].upper() + right[1:] if found[0].isupper() else right

    return lambda line: pattern.sub(fix, line)


def corrected(read: PageReader, misreads: list[dict[str, Any]], words: dict[str, str] | None = None) -> PageReader:
    """Sửa đầu dòng bị đọc sai, theo danh sách người đã đối chiếu với ảnh trang, rồi sửa các từ hay bị đọc sai."""
    respell = _respell(words or {})

    def wrapper(path: Path, pages: list[int]) -> dict[int, list[str]]:
        result = read(path, pages)
        for m in misreads:
            for i, line in enumerate(lines := result.get(m["page"], [])):
                if line.startswith(m["read"]):
                    lines[i] = m["printed"] + line.removeprefix(m["read"])
        points_in_order(result)
        return {page: [respell(line) for line in lines] for page, lines in result.items()}

    return wrapper


def within(read: PageReader, first: int, last: int | None) -> PageReader:
    """Chỉ đọc một khoảng trang, khi tệp gồm nhiều quy chuẩn hoặc phần sau bị con dấu che nên sẽ gắn sai nhãn."""
    return lambda path, pages: read(path, [p for p in pages if first <= p and (last is None or p <= last)])


def read_pages(path: Path, pages: list[int], notes: bool = False, whole: Collection[int] = ()) -> dict[int, list[str]]:
    """Trả chữ theo từng trang; `notes` thì tách chú thích dưới vạch kẻ. `whole` là các trang quét nghiêng: đọc cả trang
    như một khối, vì để máy tự chia cột thì dòng bị cắt đôi và xáo thứ tự. Chạy song song theo số lõi, mỗi lúc chỉ giữ ít ảnh trong bộ nhớ."""
    workers = max(1, os.cpu_count() or 1)
    result: dict[int, list[str]] = {}
    with ThreadPoolExecutor(workers) as pool:
        for i in range(0, len(pages), 4 * workers):
            batch = pages[i:i + 4 * workers]
            result.update(zip(batch, pool.map(partial(_read_page, has_notes=notes), _images(path, batch, notes), [p in whole for p in batch]), strict=True))
    return result
