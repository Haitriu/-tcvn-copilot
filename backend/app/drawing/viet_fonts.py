"""Đổi chữ gõ bằng phông tiếng Việt cũ (TCVN3 dùng phông .Vn…, VNI) sang Unicode.

Chỉ đổi khi tên phông cho biết bảng mã. Không đoán theo nội dung, vì đoán sai sẽ làm hỏng số hiệu văn bản.
"""

import re
from itertools import groupby
from typing import Literal

import pymupdf

type Encoding = Literal["tcvn3", "tcvn3_caps", "vni"]

#: TCVN 5712:1993, byte A1..FE. Dấu chấm: ô không dùng cho chữ (dấu rời, khoảng trắng).
_TCVN3 = dict(
    zip(
        range(0xA1, 0xFF),
        "ĂÂÊÔƠƯĐăâêôơưđẰ.....àảãáạẲằẳẵắẴẮẦẨẪẤỀặầẩẫấậèỂẻẽéẹềểễếệìỉỄẾỒĩíịòỔỏõóọồổỗốộờởỡớợùỖủũúụừửữứựỳỷỹýỵ",
        strict=True,
    )
)
_TCVN3 = {code: char for code, char in _TCVN3.items() if char != "."}
# MuPDF trả byte AD (chữ ư) thành dấu gạch nối. Chỉ đổi lại khi hai bên ghép thành âm tiết tiếng Việt.
_LOST_U = re.compile(
    r"(?<![\w®§-])(?:(?P<head>(?i:ch|gi|kh|ngh?|nh|ph|th|tr|[bcdghklmnrstvx])|[®§])-(?=(?:a|u|i|ng?|ch?|t|m|[¬êëìíî]\w*)?(?!\w))"
    r"|-(?=(?:u|[¬êëìíî]\w*)(?!\w)))"
)

_VNI_ONE = dict(zip("ôöñæóòîÔÖÑÆÓÒÎ", "ơưđỉĩịỵƠƯĐỈĨỊỴ", strict=True))
_VNI_TWO = {
    base + mark: char
    for base, marks, chars in (
        *((b, "øùûõï", c) for b, c in zip("aeouyôö", ("àáảãạ", "èéẻẽẹ", "òóỏõọ", "ùúủũụ", "ỳýỷỹỵ", "ờớởỡợ", "ừứửữự"), strict=True)),
        *((b, "âàáåãä", c) for b, c in zip("aeo", ("âầấẩẫậ", "êềếểễệ", "ôồốổỗộ"), strict=True)),
        ("a", "êèéúüë", "ăằắẳẵặ"),
    )
    for mark, char in zip(marks, chars, strict=True)
}
_VNI_TWO |= {pair.upper(): char.upper() for pair, char in _VNI_TWO.items()}
_VNI = re.compile("|".join([*(re.escape(p) for p in _VNI_TWO), f"[{''.join(_VNI_ONE)}]"]))
_UNICODE = re.compile("[ăĂđĐơƠưƯ\u1ea0-\u1ef9]")


def encoding_of(font: str) -> Encoding | None:
    """Bảng mã theo tên phông trong PDF, DXF hoặc tên tệp phông. Phông chữ hoa (.VnArialH) có mã riêng."""
    name = re.sub(r"^[A-Z]{6}\+", "", font.replace("#2E", ".").strip())
    if re.match(r"VNI(?![a-z])", name, re.IGNORECASE):
        return "vni"
    if file := re.fullmatch(r"v([nh])\w*\.ttf", name, re.IGNORECASE):
        return "tcvn3_caps" if file[1] in "hH" else "tcvn3"
    if re.match(r"\.vn[a-z]", name, re.IGNORECASE) or re.match(r"Vn[A-Z]", name):
        family = re.split(r"[,\-]|(?i:bold|italic)", name)[0].strip()
        return "tcvn3_caps" if re.search(r"[a-z ]H$", family) else "tcvn3"
    return None


def decode(text: str, encoding: Encoding | None) -> str:
    if encoding is None or _UNICODE.search(text):
        return text  # đã là Unicode
    if encoding == "vni":
        return _VNI.sub(lambda m: _VNI_TWO.get(m[0]) or _VNI_ONE[m[0]], text)
    text = _LOST_U.sub(_restore_u, text).translate(_TCVN3)
    return text.upper() if encoding == "tcvn3_caps" else text


def _restore_u(match: re.Match[str]) -> str:
    head = match["head"] or ""
    # "c-c", "m-m" là tên mặt cắt, không phải chữ "cưc".
    if head and match.string[match.end() : match.end() + len(head)].lower() == head.lower():
        return match[0]
    return match[0][:-1] + "\xad"


def has_legacy_font(page: pymupdf.Page) -> bool:
    return any(encoding_of(font[3]) for font in page.get_fonts())


def page_text(page: pymupdf.Page) -> str:
    """Như `page.get_text()`, chữ phông cũ đã đổi sang Unicode."""
    if not has_legacy_font(page):
        return page.get_text()
    lines = (line for block in page.get_text("dict")["blocks"] for line in block.get("lines", []))
    return "\n".join("".join(decode(s["text"], encoding_of(s["font"])) for s in line["spans"]) for line in lines)


def page_words(page: pymupdf.Page) -> list[tuple]:
    """Như `page.get_text("words")`: (x0, y0, x1, y1, chữ, khối, dòng, từ), chữ phông cũ đã đổi sang Unicode."""
    if not has_legacy_font(page):
        return page.get_text("words")
    out: list[tuple] = []
    for b, block in enumerate(page.get_text("rawdict")["blocks"]):
        for n, line in enumerate(block.get("lines", [])):
            chars = [(c["c"], c["bbox"], encoding_of(s["font"])) for s in line["spans"] for c in s["chars"]]
            for blank, group in groupby(chars, key=lambda c: c[0].isspace()):
                if blank:
                    continue
                word = list(group)
                text = "".join(
                    decode("".join(c for c, _, _ in part), encoding)
                    for encoding, part in ((e, list(g)) for e, g in groupby(word, key=lambda c: c[2]))
                )
                boxes = [box for _, box, _ in word]
                x0, y0 = min(q[0] for q in boxes), min(q[1] for q in boxes)
                out.append((x0, y0, max(q[2] for q in boxes), max(q[3] for q in boxes), text, b, n, len(out)))
    return out
