"""Nhận diện và chuẩn hoá số hiệu văn bản (TCVN, QCVN, Nghị định, Thông tư, Luật...)."""

import re
import unicodedata
from dataclasses import dataclass

DocType = str  # TCVN | QCVN | TCN | LUAT | NGHI_DINH | THONG_TU | QUYET_DINH | KHAC

_STD = re.compile(
    r"(?<![\w])(?P<kind>TCVN|QCVN|TCN|TCCS)\s*(?P<num>\d+(?:\s*-\s*\d+)*)"
    r"(?:\s*:\s*(?P<year>(?:19|20)\d{2}))?"
    r"(?:\s*/\s*(?P<agency>[A-ZĐ][A-ZĐ\-]{1,15}))?",
    re.IGNORECASE,
)
_LEGAL = re.compile(
    r"(?:(?P<prefix>Nghị\s+định|NĐ|ND|Thông\s+tư(?:\s+liên\s+tịch)?|TTLT|TT|Quyết\s+định|QĐ|QD|Luật)"
    r"(?:\s+số)?\s*)?"
    r"(?<![\w/])(?P<num>\d{1,4})\s*/\s*(?P<year>(?:19|20)\d{2})\s*/\s*"
    r"(?P<suffix>QH\d{1,2}|[A-ZĐ]{1,5}(?:\s*-\s*[A-ZĐ]{1,8}){1,3})(?![\w])",
    re.IGNORECASE,
)
# Văn bản hợp nhất của Văn phòng Quốc hội trước đây không ghi năm trong số hiệu: "49/VBHN-VPQH".
_MERGED = re.compile(r"(?<![\w/])(?P<num>\d{1,4})\s*/\s*(?P<suffix>VBHN\s*-\s*[A-ZĐ]{2,8})(?![\w])", re.IGNORECASE)
_LAW_NAME = re.compile(
    r"(?<![\w])Luật\s+(?P<name>(?:[A-ZĐÀ-Ỹ][\wÀ-ỹ]*)(?:\s+[\wÀ-ỹ]+){0,6}?)\s+(?:năm\s+)?(?P<year>(?:19|20)\d{2})(?!\d)"
)


@dataclass(frozen=True)
class RefMention:
    raw: str
    key: str
    doc_type: DocType
    start: int
    end: int
    ambiguous: bool = False


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _std_key(kind: str, num: str, year: str | None, agency: str | None) -> tuple[str, bool]:
    kind = kind.upper()
    parts = [p.strip() for p in num.split("-")]
    # "TCVN4054-2005": phần cuối là năm nếu không có dấu ':'
    if year is None and len(parts) > 1 and re.fullmatch(r"(19|20)\d{2}", parts[-1]):
        year = parts.pop()
    number = "-".join(parts)
    key = f"{kind} {number}"
    if year:
        key += f":{year}"
    if agency and kind == "QCVN":
        key += f"/{agency.upper().replace('Đ', 'Đ')}"
    return key, year is None


def _legal_suffix(suffix: str) -> str:
    s = re.sub(r"\s+", "", suffix).upper()
    s = re.sub(r"^ND(?=-)", "NĐ", s)
    s = re.sub(r"^QD(?=-)", "QĐ", s)
    return s


def _legal_type(suffix: str) -> DocType:
    if suffix.startswith("QH"):
        return "LUAT"
    if suffix.startswith("NĐ"):
        return "NGHI_DINH"
    if suffix.startswith(("TT", "TTLT")):
        return "THONG_TU"
    if suffix.startswith("QĐ"):
        return "QUYET_DINH"
    return "KHAC"


def law_alias_key(name: str, year: str) -> str:
    return _nfc(f"luật {' '.join(name.split())} {year}").casefold()


def normalize_ref(text: str) -> str:
    """Khoá chuẩn của một số hiệu; chuỗi không nhận diện được trả về dạng chuẩn hoá khoảng trắng."""
    mentions = extract_refs(text)
    if mentions:
        return mentions[0].key
    return " ".join(_nfc(text).split())


def doc_type_of(key: str) -> DocType:
    head = key.split(" ", 1)[0].upper()
    if head in ("TCVN", "QCVN", "TCN", "TCCS"):
        return head
    if "/" in key:
        return _legal_type(key.rsplit("/", 1)[-1])
    if key.startswith("luật "):
        return "LUAT"
    return "KHAC"


def extract_refs(text: str) -> list[RefMention]:
    text = _nfc(text)
    found: list[RefMention] = []
    for m in _STD.finditer(text):
        key, ambiguous = _std_key(m["kind"], m["num"], m["year"], m["agency"])
        found.append(RefMention(m.group(0), key, m["kind"].upper(), m.start(), m.end(), ambiguous))
    for m in _LEGAL.finditer(text):
        suffix = _legal_suffix(m["suffix"])
        key = f"{int(m['num'])}/{m['year']}/{suffix}"
        found.append(RefMention(m.group(0).strip(), key, _legal_type(suffix), m.start(), m.end()))
    for m in _MERGED.finditer(text):
        key = f"{int(m['num'])}/{_legal_suffix(m['suffix'])}"
        found.append(RefMention(m.group(0), key, "KHAC", m.start(), m.end()))
    for m in _LAW_NAME.finditer(text):
        found.append(RefMention(m.group(0), law_alias_key(m["name"], m["year"]), "LUAT", m.start(), m.end()))
    # Bỏ mention chồng lấn: giữ cái bắt đầu sớm hơn, dài hơn.
    found.sort(key=lambda r: (r.start, -(r.end - r.start)))
    result: list[RefMention] = []
    for ref in found:
        if result and ref.start < result[-1].end:
            continue
        result.append(ref)
    return result
