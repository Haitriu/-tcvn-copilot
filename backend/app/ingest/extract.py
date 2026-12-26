"""Trích văn bản thô từ PDF/DOCX theo thứ tự đọc: dòng chữ + bảng. Trang quét chỉ được đọc khi nơi gọi đưa `read_scans`."""

import re
import unicodedata
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from functools import cache
from itertools import groupby, islice
from pathlib import Path
from statistics import median
from typing import Any
from zipfile import BadZipFile, ZipFile

from app.drawing.viet_fonts import Encoding, decode, encoding_of, fix_chars
from app.ingest.ocr import NOTES, PageReader

MAX_DOCX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_DOCX_ENTRIES = 5_000
MAX_DOCX_COMPRESSION_RATIO = 200
MAX_PDF_PAGES = 2_000
# Chữ cái lẫn chữ số hoặc ký hiệu ngay giữa từ ("Lu~t", "t6c"): dấu hiệu lớp chữ nhận dạng sai của bản quét.
_BROKEN_WORD = re.compile(r"[^\W\d_][0-9~^\\@$|{}<>·•*]+[^\W\d_]")
_BROKEN_SHARE = 0.05
_NOTE_START = re.compile(r"^[1-9]\d{0,2}\s+\S")


@dataclass
class Line:
    text: str
    page: int
    note: bool = False  # chú thích cuối trang


@dataclass
class Table:
    rows: list[list[str]]
    page: int
    page_to: int = 0

    def markdown(self) -> str:
        if not self.rows:
            return ""
        width = max(len(r) for r in self.rows)
        rows = [[(c or "").replace("\n", " ").replace("|", "\\|").strip() for c in r] + [""] * (width - len(r))
                for r in self.rows]
        out = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
        out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return "\n".join(out)


Element = Line | Table


@dataclass
class RawDocument:
    elements: list[Element] = field(default_factory=list)
    page_count: int = 0
    ocr_pages: list[int] = field(default_factory=list)  # trang ảnh, hoặc lớp chữ hỏng nên đã bỏ chữ

    @property
    def needs_ocr(self) -> bool:
        return self.page_count > 0 and len(self.ocr_pages) / self.page_count > 0.5


def clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace(" ", " ").replace("\u200b", "")
    return re.sub(r"[ \t]+", " ", text).strip()


def extract(path: Path, content_type: str | None = None, read_scans: PageReader | None = None) -> RawDocument:
    suffix = path.suffix.lower()
    kind = (content_type or "").lower()
    if suffix == ".docx" or "wordprocessingml" in kind:
        return _extract_docx(path)
    if suffix == ".pdf" or "pdf" in kind:
        return _extract_pdf(path, read_scans)
    # Tệp lưu theo sha256 không có đuôi: nhận diện bằng chữ ký.
    with path.open("rb", buffering=0) as stream:
        head = stream.read(4)
    if head.startswith(b"%PDF"):
        return _extract_pdf(path, read_scans)
    if head.startswith(b"PK"):
        return _extract_docx(path)
    raise ValueError("Chỉ hỗ trợ tệp PDF hoặc DOCX")


def put_tables(raw: RawDocument, tables: list[dict[str, Any]]) -> None:
    """Thay chữ nhận dạng của bảng trong bản quét bằng bảng đã chép từ ảnh trang.

    `cut` ghi dòng đầu của phần cần bỏ và dòng đầu của phần giữ lại sau đó. Không thấy dòng đầu thì không bỏ gì, chỉ thêm
    bảng vào cuối trang, vì mỗi phiên bản Tesseract có thể đọc khác nhau. Không có `rows` thì chỉ bỏ chữ rác của hình vẽ và
    đặt dòng `title` vào chỗ đó.
    """
    for table in tables:
        at = None
        for cut in table["cut"]:
            on_page = [i for i, e in enumerate(raw.elements) if e.page == cut["page"]]
            if not on_page:
                continue
            start = next((i for i in on_page if isinstance(e := raw.elements[i], Line) and e.text.startswith(cut["from"])), None)
            if start is None:
                at = on_page[-1] + 1 if at is None else at
                continue
            stop = on_page[-1] + 1 if (keep := cut.get("to")) is None else next(
                (i for i in on_page if i > start and isinstance(e := raw.elements[i], Line) and e.text.startswith(keep)), start + 1)
            del raw.elements[start:stop]
            at = start if at is None else at
        if at is not None:
            pages = [cut["page"] for cut in table["cut"]]
            grid = [Table([list(r) for r in table["rows"]], pages[0], pages[-1])] if "rows" in table else []
            raw.elements[at:at] = [Line(table["title"], pages[0]), *grid]


def _inside(obj: dict, bboxes: list[tuple[float, float, float, float]]) -> bool:
    cx, cy = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
    return any(x0 <= cx <= x1 and top <= cy <= bottom for x0, top, x1, bottom in bboxes)


def _is_grid(rows: list[list[str | None]]) -> bool:
    """Bảng thật có ít nhất nửa số hàng từ hai ô trở lên. Đoạn văn đóng khung cũng bị nhận là bảng, nhưng mỗi hàng một ô."""
    filled = [sum(bool((c or "").strip()) for c in row) for row in rows]
    filled = [n for n in filled if n]
    return bool(filled) and 2 * sum(n >= 2 for n in filled) >= len(filled)


def _is_broken(lines: list[str]) -> bool:
    words = " ".join(lines).split()
    return len(words) >= 30 and sum(bool(_BROKEN_WORD.search(w)) for w in words) / len(words) > _BROKEN_SHARE


def _notes_from(lines: list[tuple[str, float]]) -> int:
    """Vị trí dòng đầu của khối chú thích cuối trang: mở đầu bằng số, và từ đó tới hết trang đều nhỏ hơn thân bài."""
    for i, (text, _) in enumerate(lines[1:], start=1):
        body = median(size for _, size in lines[:i])
        if _NOTE_START.match(text) and all(size < 0.93 * body or t.isdigit() for t, size in lines[i:]):
            return i
    return len(lines)


def _keep_old_u(manager: Any) -> None:
    """pdfminer đọc byte AD (chữ "ư" của phông TCVN3) thành dấu cách. Giữ nguyên byte đó cho các phông tiếng Việt cũ."""
    load = manager.get_font

    def get_font(*args: Any) -> Any:
        font = load(*args)
        codes = getattr(font, "cid2unicode", None)
        # Phông tự khai chữ khác ở ô này thì tin phông.
        if codes is not None and encoding_of(str(font.fontname)) and codes.get(0xAD, " ") in (" ", "-", "\xa0"):
            font.cid2unicode = {**codes, 0xAD: "\xad"}
        return font

    manager.get_font = get_font


def _extract_pdf(path: Path, read_scans: PageReader | None = None) -> RawDocument:
    import pdfplumber
    from pdfminer.pdfpage import PDFPage

    doc = RawDocument()
    pages: list[list[tuple[float, Element]]] = []
    body_size = 0.0  # cỡ chữ thân bài ở trang trước, chỉ giữ khi trang đó kết thúc bằng chú thích
    with path.open("rb") as stream, ExitStack() as stack:
        pdf = pdfplumber.open(stream)
        # Chỉ duyệt đến trang đầu tiên vượt giới hạn trước khi tạo danh sách pdf.pages.
        doc.page_count = sum(1 for _ in islice(PDFPage.create_pages(pdf.doc), MAX_PDF_PAGES + 1))
        if doc.page_count > MAX_PDF_PAGES:
            raise ValueError(f"Tệp PDF vượt quá giới hạn {MAX_PDF_PAGES} trang")
        stack.enter_context(pdf)
        _keep_old_u(pdf.rsrcmgr)
        for number, page in enumerate(pdf.pages, start=1):
            items: list[tuple[float, Element]] = []
            if page.chars:
                page.objects["char"] = fix_chars(page.chars)
            tables = [(t, rows) for t in page.find_tables() if _is_grid(rows := t.extract())]
            bboxes = [t.bbox for t, _ in tables]
            body = page.filter(lambda o, b=bboxes: not (o.get("object_type") == "char" and _inside(o, b)))
            lines = [(ln["top"], text, median(c["size"] for c in ln["chars"]))
                     for ln in body.extract_text_lines() if (text := clean(ln["text"]))]
            broken = _is_broken([text for _, text, _ in lines])
            if not broken:
                sized = [(text, size) for _, text, size in lines]
                # Chú thích dài chiếm trọn trang sau thì trang đó không có thân bài để so cỡ chữ.
                if body_size and sized and all(size < 0.93 * body_size or text.isdigit() for text, size in sized):
                    notes = 0
                else:
                    notes = _notes_from(sized)
                    body_size = median(size for _, size in sized[:notes]) if notes < len(sized) else 0.0
                items += [(top, Line(text, number, i >= notes)) for i, (top, text, _) in enumerate(lines)]
                for t, cells in tables:
                    rows = [[clean(c or "") for c in row] for row in cells if any((c or "").strip() for c in row)]
                    items.append((t.bbox[1], Table(rows, number, number)))
            if broken or (sum(c.isalpha() for _, text, _ in lines for c in text) < 20 and page.images):
                doc.ocr_pages.append(number)
            pages.append(sorted(items, key=lambda it: it[0]))
            # pdfplumber giữ mọi đối tượng của trang đã đọc tới khi đóng tệp: tài liệu vài trăm trang sẽ hết bộ nhớ.
            page.close()
    # Chỉ khi cả tệp là bản quét: lời nhắc đối chiếu bản gốc gắn theo tệp, không gắn theo trang.
    if read_scans and doc.needs_ocr:
        for number, lines in read_scans(path, doc.ocr_pages).items():
            start = lines.index(NOTES) if NOTES in lines else len(lines)
            pages[number - 1] = [(float(i), Line(text, number, i > start)) for i, line in enumerate(lines) if (text := clean(line))]
    doc.elements = _drop_running_headers(pages)
    return doc


def _signature(text: str) -> str:
    return re.sub(r"\d+", "#", text.casefold())


def _drop_running_headers(pages: list[list[tuple[float, Element]]]) -> list[Element]:
    """Bỏ dòng đầu/cuối trang lặp ở ≥60% số trang và số trang đứng riêng; nối bảng tràn trang."""
    n = len(pages)
    counts: dict[str, int] = {}
    for items in pages:
        lines = [e for _, e in items if isinstance(e, Line)]
        edges = {_signature(e.text) for e in lines[:2] + lines[-2:]}
        for sig in edges:
            counts[sig] = counts.get(sig, 0) + 1
    repeated = {s for s, c in counts.items() if n >= 2 and c / n >= 0.6}
    page_no = re.compile(r"^(trang\s*)?\d{1,4}(\s*/\s*\d{1,4})?$", re.IGNORECASE)
    out: list[Element] = []
    for items in pages:
        lines = [e for _, e in items if isinstance(e, Line)]
        edge_ids = {id(e) for e in lines[:2] + lines[-2:]}
        for _, e in items:
            if isinstance(e, Line) and id(e) in edge_ids and (_signature(e.text) in repeated or page_no.match(e.text)):
                continue
            if isinstance(e, Table) and out and isinstance(out[-1], Table) and out[-1].page_to == e.page - 1:
                prev = out[-1]
                if prev.rows and e.rows and len(prev.rows[0]) == len(e.rows[0]):
                    rows = e.rows[1:] if e.rows[0] == prev.rows[0] else e.rows  # bỏ hàng tiêu đề lặp
                    prev.rows += rows
                    prev.page_to = e.page
                    continue
            out.append(e)
    return out


def _check_docx_archive(path: Path) -> None:
    try:
        with ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_DOCX_ENTRIES:
                raise ValueError(f"Tệp DOCX vượt quá giới hạn số mục: {MAX_DOCX_ENTRIES}")
            if sum(entry.file_size for entry in entries) > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise ValueError(f"Tệp DOCX vượt quá giới hạn kích thước giải nén: {MAX_DOCX_UNCOMPRESSED_BYTES} byte")
            if any(entry.file_size > MAX_DOCX_COMPRESSION_RATIO * entry.compress_size for entry in entries):
                raise ValueError(f"Tệp DOCX có mục vượt quá giới hạn tỉ lệ nén: {MAX_DOCX_COMPRESSION_RATIO}")
    except BadZipFile as exc:
        raise ValueError("Tệp DOCX không phải là tệp ZIP hợp lệ") from exc


def _docx_text_reader(document: Any) -> Callable[[Any], str]:
    """Hàm lấy chữ của một đoạn. Tệp có dùng phông tiếng Việt cũ thì đổi sang Unicode theo phông của từng cụm chữ."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.text.run import Run

    def fonts(rpr: Any) -> tuple[bool, Encoding | None]:
        """(có khai phông hay không, bảng mã). Chữ có dấu kiểu cũ nằm trong khoảng ký tự dùng phông hAnsi."""
        node = rpr.find(qn("w:rFonts")) if rpr is not None else None
        if node is None:
            return False, None
        for kind in ("hAnsi", "ascii"):
            if node.get(qn(f"w:{kind}Theme")):
                return True, None  # phông theo chủ đề không bao giờ là phông cũ
            if name := node.get(qn(f"w:{kind}")):
                return True, encoding_of(name)
        return False, None

    body, styles = document.element.body, document.styles.element
    if not any(
        encoding_of(node.get(qn(f"w:{kind}")) or "")
        for root in (body, styles) for node in root.iter(qn("w:rFonts")) for kind in ("hAnsi", "ascii")
    ):
        return lambda paragraph: paragraph.text

    # Word ghi chữ "ư" kiểu cũ thành thẻ gạch nối mềm, mà python-docx bỏ qua thẻ này.
    for node in list(body.iter(qn("w:softHyphen"))):
        kept = OxmlElement("w:t")
        kept.text = "\xad"
        node.getparent().replace(node, kept)

    by_id = {s.get(qn("w:styleId")): s for s in styles.iter(qn("w:style"))}
    default = next((s.get(qn("w:styleId")) for s in by_id.values()
                    if s.get(qn("w:type")) == "paragraph" and s.get(qn("w:default")) in ("1", "true", "on")), None)
    base = fonts(styles.find(f"{qn('w:docDefaults')}/{qn('w:rPrDefault')}/{qn('w:rPr')}"))

    @cache
    def of_style(style_id: str | None) -> tuple[bool, Encoding | None]:
        seen = set()
        while style_id in by_id and style_id not in seen:
            seen.add(style_id)
            style = by_id[style_id]
            if (found := fonts(style.find(qn("w:rPr"))))[0]:
                return found
            parent = style.find(qn("w:basedOn"))
            style_id = parent.get(qn("w:val")) if parent is not None else None
        return False, None

    def named(props: Any, tag: str) -> str | None:
        node = props.find(qn(tag)) if props is not None else None
        return node.get(qn("w:val")) if node is not None else None

    def text_of(paragraph: Any) -> str:
        outer = of_style(named(paragraph._p.pPr, "w:pStyle") or default)
        runs = [r for item in paragraph.iter_inner_content() for r in ([item] if isinstance(item, Run) else item.runs)]

        def encoding(run: Any) -> Encoding | None:
            rpr = run._r.rPr
            levels = (fonts(rpr), of_style(named(rpr, "w:rStyle")), outer, base)
            return next((e for found, e in levels if found), None)

        # Ghép các cụm liền nhau cùng bảng mã trước khi đổi: Word hay cắt chữ VNI khỏi dấu của nó.
        return "".join(
            decode("".join(r.text for r in group), kind, lost_u=False) for kind, group in groupby(runs, key=encoding)
        )

    return text_of


def _extract_docx(path: Path) -> RawDocument:
    import docx
    from docx.table import Table as DocxTable
    from docx.text.paragraph import Paragraph

    _check_docx_archive(path)
    document = docx.Document(str(path))
    doc = RawDocument(page_count=1)
    text_of = _docx_text_reader(document)
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = clean(text_of(Paragraph(child, document)))
            if text:
                doc.elements.append(Line(text, 1))
        elif tag == "tbl":
            table = DocxTable(child, document)
            rows = []
            for row in table.rows:
                cells, seen = [], set()
                for cell in row.cells:  # ô gộp lặp cùng một đối tượng: lấy một lần
                    if id(cell._tc) not in seen:
                        seen.add(id(cell._tc))
                        cells.append(clean("\n".join(text_of(p) for p in cell.paragraphs)))
                if any(cells):
                    rows.append(cells)
            if rows:
                doc.elements.append(Table(rows, 1, 1))
    return doc
