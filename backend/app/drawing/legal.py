"""Hiệu lực của tiêu chuẩn và văn bản mà bản vẽ viện dẫn, và mà bộ luật đang dựa vào (G3-07).

Hoàn toàn tất định: đọc chữ trong bản vẽ, nhận diện số hiệu, tra cơ sở dữ liệu hiệu lực.
Kết quả chỉ nói về hiệu lực của văn bản được ghi. Nó không kết luận hồ sơ đúng hay sai luật.
"""

from collections.abc import Iterator
from datetime import date
from io import BytesIO
from typing import Literal

import ezdxf
from ezdxf import recover
from lxml import etree
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.drawing.parsers.step import StepFile, Typed
from app.validity.refs import RefMention, extract_refs
from app.validity.service import Severity, Status, resolve

MAX_PLACES = 5
MAX_BLOCK_DEPTH = 10
_IFC_TEXT = (
    "IFCPROJECT",
    "IFCPROPERTYSINGLEVALUE",
    "IFCDOCUMENTINFORMATION",
    "IFCDOCUMENTREFERENCE",
    "IFCCLASSIFICATION",
    "IFCCLASSIFICATIONREFERENCE",
    "IFCTEXTLITERAL",
    "IFCTEXTLITERALWITHEXTENT",
)

type TextItem = tuple[str, str]  # (nội dung, vị trí để người đọc tìm lại)
type LegalConclusion = Literal["no_basis", "needs_review", "issues"]


class Reference(BaseModel):
    key: str
    raw: str
    places: list[str]
    place_count: int
    found: bool
    status: Status
    severity: Severity
    message: str
    current_key: str | None


class LegalCheck(BaseModel):
    at_date: date
    # Bản vẽ đã đọc chữ; để trống khi dự án chưa có tệp nào chứa chữ (tuyến tự vẽ).
    source: str | None
    text_items: int
    cited: list[Reference]
    rule_basis: list[Reference]
    conclusion: LegalConclusion
    message: str
    not_checked: list[str]


NOT_CHECKED = [
    "Hồ sơ có đủ và đúng hay không. Danh mục hồ sơ chỉ nhắc mục cần có, theo khai báo của người dùng.",
    "Quy hoạch, chỉ giới đường đỏ và quyền sử dụng đất. Hệ thống chỉ so với vùng mà người dùng tự khoanh.",
    "Nội dung điều khoản: chỉ kiểm văn bản còn hiệu lực hay không, không kiểm hồ sơ có làm đúng điều khoản.",
    "Chữ nằm trong ảnh quét, chữ đã nổ thành nét và phông tiếng Việt cũ (TCVN3, VNI).",
]


def _dxf_entities(doc: ezdxf.document.Drawing, layout, where: str, seen: set[str], depth: int = 0) -> Iterator[TextItem]:
    for entity in layout:
        kind = entity.dxftype()
        if kind in ("TEXT", "MTEXT", "ATTRIB"):
            yield entity.plain_text(), where
        elif kind == "INSERT":
            for attribute in entity.attribs:
                yield attribute.plain_text(), where
            name = entity.dxf.name
            # Khung tên thường là block. Mỗi block chỉ đọc một lần cho cả bản vẽ.
            if name not in seen and depth < MAX_BLOCK_DEPTH and name in doc.blocks:
                seen.add(name)
                yield from _dxf_entities(doc, doc.blocks.get(name), f"{where}, khối {name}", seen, depth + 1)


def dxf_text(data: bytes) -> Iterator[TextItem]:
    doc, _ = recover.read(BytesIO(data))
    seen: set[str] = set()
    for layout in doc.layouts:
        yield from _dxf_entities(doc, layout, f"trang vẽ {layout.name}", seen)


def xml_text(data: bytes) -> Iterator[TextItem]:
    root = etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
    for element in root.iter(etree.Element):
        where = f"thẻ {etree.QName(element).localname}, dòng {element.sourceline}"
        for value in (*element.attrib.values(), element.text, element.tail):
            if value and value.strip():
                yield value, where


def pdf_text(data: bytes) -> Iterator[TextItem]:
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for number, page in enumerate(doc, 1):
            yield page.get_text(), f"trang {number}"


def ifc_text(data: bytes) -> Iterator[TextItem]:
    """Chỉ đọc nơi hồ sơ IFC ghi chữ có nghĩa, bỏ qua tên và mã của hàng trăm nghìn đối tượng hình khối."""
    step = StepFile(data)
    for name in _IFC_TEXT:
        for number in step.ids.get(name, ()):
            for value in step.args(number):
                value = value.value if isinstance(value, Typed) else value
                if isinstance(value, str) and value.strip():
                    yield value, f"{name} #{number}"


READERS = {".dxf": dxf_text, ".xml": xml_text, ".pdf": pdf_text, ".ifc": ifc_text}


def _reference(db: Session, mention: RefMention, places: list[str], at: date) -> Reference:
    r = resolve(db, mention.key, at, ambiguous=mention.ambiguous)
    return Reference(
        key=r.mention_key,
        raw=" ".join(mention.raw.split()),
        places=places[:MAX_PLACES],
        place_count=len(places),
        found=r.found,
        status=r.status_at_date,
        severity=r.severity,
        message=r.message,
        current_key=r.current_doc_key,
    )


def references(db: Session, items: Iterator[TextItem] | list[TextItem], at: date) -> tuple[list[Reference], int]:
    """Gộp mọi lần nhắc cùng một văn bản, giữ vị trí để tìm lại trên bản vẽ."""
    found: dict[str, tuple[RefMention, list[str]]] = {}
    count = 0
    for text, where in items:
        count += 1
        for mention in extract_refs(text):
            _, places = found.setdefault(mention.key, (mention, []))
            if where not in places:
                places.append(where)
    return [_reference(db, mention, places, at) for mention, places in found.values()], count


def check_legal(
    db: Session, source: str | None, items: Iterator[TextItem] | list[TextItem], basis: dict[str, list[str]], at: date
) -> LegalCheck:
    """`basis`: văn bản mà bộ luật dựa vào → mã các luật dùng nó."""
    cited, count = references(db, items, at)
    rule_basis = references(db, [(doc, f"luật {rule}") for doc, rules in basis.items() for rule in rules], at)[0]
    everything = cited + rule_basis
    conclusion: LegalConclusion
    if bad := [r.key for r in everything if r.severity == "error"]:
        conclusion, message = "issues", f"Có {len(bad)} văn bản đã hết hiệu lực hoặc bị thay thế: {', '.join(bad)}."
    elif not everything or not any(r.found for r in everything):
        conclusion, message = "no_basis", "Chưa đủ căn cứ: không văn bản nào tra được trong cơ sở dữ liệu hiệu lực."
    elif pending := sum(r.severity != "ok" for r in everything):
        conclusion, message = "needs_review", f"Có {pending} văn bản cần người kiểm lại hiệu lực."
    else:
        conclusion = "needs_review"
        message = "Các văn bản tra được đều ghi còn hiệu lực. Cần người đối chiếu với nguồn chính thức."
    return LegalCheck(
        at_date=at,
        source=source,
        text_items=count,
        cited=cited,
        rule_basis=rule_basis,
        conclusion=conclusion,
        message=message,
        not_checked=NOT_CHECKED,
    )
