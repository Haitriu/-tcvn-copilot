"""Đọc chữ trên trang quét bằng Tesseract. Không cài Tesseract thì bỏ qua, trang vẫn được đánh dấu cần OCR.

Chữ nhận dạng có thể sai dấu, sai số và mất kẻ bảng, nên nơi hiển thị phải kèm `SCAN_NOTE`.
"""

import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path
from typing import Any

SCAN_NOTE = "Chữ đọc tự động từ bản quét, có thể sai dấu hoặc sai số. Hãy đối chiếu bản gốc trước khi dùng."
DPI = 300
PAGE_TIMEOUT = 120
# Chữ I hoa trong số chương La Mã hay bị đọc thành T, l, | hoặc H.
_CHAPTER = re.compile(r"^[\W_]*(Chương|CHƯƠNG|Phụ lục|PHỤ LỤC)\s+([IVXTHLl|1ÏỊÍ]{1,6})$")
# Đầu khoản dính vết bẩn ("__ 6. Chủ đầu tư", "| 11. Tổ chức") hoặc dấu chấm đọc thành dấu phẩy.
_CLAUSE = re.compile(r"^[\s\-–—_.|“\"]*(\d{1,2})[.,]\s+(?=[A-ZÀ-ỸĐ])")
_KMH = re.compile(r"\bkm[ií]h\b")
_ROMAN = str.maketrans({"T": "I", "l": "I", "|": "I", "1": "I", "L": "I", "Ï": "I", "Ị": "I", "Í": "I", "H": "II"})
type PageReader = Callable[[Path, list[int]], dict[int, list[str]]]


@cache
def available() -> bool:
    if shutil.which("tesseract") is None:
        return False
    found = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=30, check=False)
    return "vie" in found.stdout.split()


def _images(path: Path, pages: Iterable[int]) -> Iterator[bytes]:
    import pymupdf

    with pymupdf.open(path) as pdf:
        for number in pages:
            page = pdf[number - 1]
            # Giới hạn điểm ảnh để trang khổ lớn không chiếm hết bộ nhớ.
            dpi = min(DPI, int(72 * 6000 / max(page.rect.width, page.rect.height)))
            yield page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY).tobytes("png")


def _read(image: bytes) -> list[str]:
    done = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "vie", "--psm", "4"], input=image, capture_output=True,
        timeout=PAGE_TIMEOUT, check=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    )
    return keep(done.stdout.decode("utf-8").splitlines())


def keep(lines: list[str]) -> list[str]:
    """Bỏ dòng rác từ con dấu, chữ ký: không có số và ít hơn hai chữ cái liền nhau, hoặc phần lớn là ký hiệu."""
    kept = []
    for line in lines:
        solid = [c for c in line if not c.isspace()]
        good = sum(c.isalnum() for c in solid)
        if solid and 2 * good >= len(solid) and (any(c.isdigit() for c in solid) or good >= 2):
            chapter = _CHAPTER.match(line.strip())
            kept.append(f"{chapter[1]} {chapter[2].translate(_ROMAN)}" if chapter else _KMH.sub("km/h", _CLAUSE.sub(r"\1. ", line)))
    return kept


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
        return {page: [respell(line) for line in lines] for page, lines in result.items()}

    return wrapper


def within(read: PageReader, first: int, last: int | None) -> PageReader:
    """Chỉ đọc một khoảng trang, khi tệp gồm nhiều quy chuẩn hoặc phần sau bị con dấu che nên sẽ gắn sai nhãn."""
    return lambda path, pages: read(path, [p for p in pages if first <= p and (last is None or p <= last)])


def read_pages(path: Path, pages: list[int]) -> dict[int, list[str]]:
    """Trả chữ theo từng trang. Chạy song song theo số lõi, mỗi lúc chỉ giữ ít ảnh trong bộ nhớ."""
    workers = max(1, os.cpu_count() or 1)
    result: dict[int, list[str]] = {}
    with ThreadPoolExecutor(workers) as pool:
        for i in range(0, len(pages), 4 * workers):
            batch = pages[i:i + 4 * workers]
            result.update(zip(batch, pool.map(_read, _images(path, batch)), strict=True))
    return result
