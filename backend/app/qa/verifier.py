"""Verifier trích dẫn: câu trích phải xuất hiện NGUYÊN VĂN trong đoạn nguồn (sau chuẩn hoá khoảng trắng/Unicode)."""

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Passage:
    chunk_id: int
    text: str
    label: str = ""


@dataclass(frozen=True)
class Citation:
    chunk_id: int
    quote: str


MIN_QUOTE_CHARS = 12


def norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("\u00a0", " ")
    text = re.sub(r"[\u2010-\u2015]", "-", text).replace("“", '"').replace("”", '"').replace("’", "'")
    return re.sub(r"\s+", " ", text).strip().casefold()


def verify_quote(quote: str, passage: Passage | None) -> bool:
    nq = norm(quote)
    return passage is not None and len(nq) >= MIN_QUOTE_CHARS and nq in norm(passage.text)


def verify_citations(
    citations: list[Citation], passages: list[Passage]
) -> tuple[list[Citation], list[Citation]]:
    """Trả (hợp lệ, bị loại)."""
    by_id = {p.chunk_id: p for p in passages}
    valid: list[Citation] = []
    rejected: list[Citation] = []
    for c in citations:
        (valid if verify_quote(c.quote, by_id.get(c.chunk_id)) else rejected).append(c)
    return valid, rejected
