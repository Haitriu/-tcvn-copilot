"""Nhận diện cấu trúc văn bản (Chương/Mục/Điều/Khoản/Điểm hoặc mục số TCVN) và chia thành chunk trích dẫn được."""

import re
import unicodedata
from dataclasses import dataclass, field

from app.ingest.extract import Line, RawDocument, Table
from app.validity.refs import doc_type_of, extract_refs

CHUONG = re.compile(r"^(?:Chương|CHƯƠNG)\s+([IVXLC]+|\d+)\b[.:]?\s*(.*)$")
MUC = re.compile(r"^(?:Mục|MỤC)\s+(\d+|[IVXLC]+)\b[.:]?\s*(.*)$")
DIEU = re.compile(r"^Điều\s+(\d+[a-zđ]?)\s*[.:]\s*(.*)$")
LETTERHEAD = re.compile(r"^(?:CỘNG H[OÒ][AÀ] XÃ HỘI|CÔNG BÁO|ĐỘC LẬP|VĂN PHÒNG|BỘ |CHÍNH PHỦ|QUỐC HỘI|NƠI NHẬN)", re.IGNORECASE)
BASIS = re.compile(r"^Căn cứ\b", re.IGNORECASE)
# "Số: 32/2026/TT-BXD", "Luật số: 35/2024/QH15". Dòng gãy "số 207/2026/NĐ-CP ngày ..." viết thường và không có dấu hai chấm.
OWN_NUMBER = re.compile(r"^(?:(?:Luật|LUẬT|Nghị quyết|NGHỊ QUYẾT)\s+)?(?:Số|SỐ|số(?=\s*:))\s*:?\s*")
KINDS = {"NGHỊ ĐỊNH": "NGHI_DINH", "THÔNG TƯ": "THONG_TU", "QUYẾT ĐỊNH": "QUYET_DINH", "LUẬT": "LUAT"}
KIND = re.compile(rf"^({'|'.join(KINDS)})\b")
ATTACHED = re.compile(r"^(?:QUY CHUẨN KỸ THUẬT QUỐC GIA|TIÊU CHUẨN QUỐC GIA)\b")
CONTENTS = re.compile(r"\.{5,}\s*\d+$")  # dòng mục lục có dấu chấm dẫn
NOTE = re.compile(r"^([1-9]\d{0,2})\s+\S")
KHOAN = re.compile(r"^(\d{1,2}[a-zđ]?)[.)]\s+(\S.*)$")  # luật sửa đổi chèn thêm khoản "2a", "14a"
KHOAN_NOTE = re.compile(r"^(\d{1,2}[a-zđ]?)\.\d{1,3}\s+([A-ZÀ-ỸĐ].*)$")  # "3.13 Trách nhiệm": khoản 3, chỉ số chú thích 13
DIEM = re.compile(r"^([a-zđ])\)\s+\S")
PHULUC = re.compile(r"^(?:PHỤ LỤC|Phụ lục)\s+([A-ZĐ0-9]+)\b[.:]?\s*(.*)$")
SECTION = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+([A-ZÀ-ỸĐ][^\n]{2,150})$")
# Mục có nội dung ngay trên dòng đánh số; có quy chuẩn không đặt dấu chấm sau số.
CLAUSE = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){1,3})\.?\s+([A-ZÀ-ỸĐ][^\n]{2,})$")
TABLE_TITLE = re.compile(r"^(?:Bảng|BẢNG)\s+([A-ZĐ]?\.?\d+[\w.]*)\s*[-–—:.]?\s*(.*)$")
# Dòng xuống hàng giữa câu: "Phụ lục I Nghị định này.", "Chương IV Nghị định này;".
CITED = re.compile(r"[a-zà-ỹđ]|(?:Nghị định|Thông tư|Luật|Quy chuẩn|Tiêu chuẩn|Quyết định)\s+(?:này|số)\b")
SENTENCE_END = (".", ";", ":", "!", "?")


@dataclass
class ChunkData:
    seq: int
    label: str
    path: list[str]
    kind: str
    text: str
    page_from: int
    page_to: int
    char_start: int
    char_end: int
    table_markdown: str | None = None
    part: int = 1


@dataclass
class ParsedDocument:
    doc_type: str
    doc_number: str | None
    title: str | None
    full_text: str
    chunks: list[ChunkData] = field(default_factory=list)


@dataclass
class _Unit:
    path: list[str]
    label: str
    parent: tuple
    kind: str = "text"
    lines: list[tuple[str, int, int]] = field(default_factory=list)  # (text, page, offset)
    heading_lines: int = 1
    table_md: str | None = None
    page_to: int = 0
    titles: list[str] = field(default_factory=list)  # tên các điều, mục cha chứa đoạn này

    @property
    def body(self) -> str:
        return "\n".join(t for t, _, _ in self.lines[self.heading_lines:]).strip()


def _join_wrapped(lines: list[Line]) -> list[Line]:
    """Nối dòng bị ngắt giữa câu: dòng trước không kết thúc câu và dòng sau bắt đầu chữ thường."""
    out: list[Line] = []
    for ln in lines:
        if out and out[-1].page <= ln.page and ln.text[:1].islower() and not out[-1].text.endswith(SENTENCE_END) \
                and not DIEM.match(ln.text):
            out[-1] = Line(out[-1].text + " " + ln.text, out[-1].page)
        else:
            out.append(ln)
    return out


def _notes(lines: list[Line]) -> list[Line]:
    """Ghép mỗi chú thích cuối trang thành một dòng."""
    out: list[Line] = []
    for ln in lines:
        if out and out[-1].page == ln.page and not NOTE.match(ln.text):
            out[-1] = Line(f"{out[-1].text} {ln.text}", ln.page, True)
        else:
            out.append(ln)
    return out


def _head(raw: RawDocument) -> list[str]:
    """Các dòng đầu văn bản. Khung quốc hiệu của tệp PDF thường bị nhận là bảng nên phải đọc cả ô bảng."""
    out: list[str] = []
    for e in raw.elements[:25]:
        if isinstance(e, Line):
            out.append(e.text)
        elif e.page == 1:
            out += [part for row in e.rows for cell in row for part in (cell or "").split("\n")]
    lines = [unicodedata.normalize("NFC", " ".join(t.split())) for t in out]
    stop = next((i for i, t in enumerate(lines) if BASIS.match(t)), len(lines))
    return [t for t in lines[:stop] if t]  # sau "Căn cứ" chỉ còn văn bản được viện dẫn


def own_number(raw: RawDocument) -> str | None:
    """Số hiệu của chính văn bản. Không thấy, hoặc thấy nhiều số khác nhau, thì trả None để người nạp tự ghi.

    Số hiệu chỉ được nhắc tới trong tên gọi ("quy định chi tiết Nghị định số ...") không phải số hiệu của văn bản này.
    """
    head = _head(raw)
    labelled = {refs[0].key for t in head if (m := OWN_NUMBER.match(t)) and (refs := extract_refs(t[m.end():])) and refs[0].start == 0}
    if labelled:
        return labelled.pop() if len(labelled) == 1 else None
    for t in head:
        refs = extract_refs(t)
        if refs and (refs[0].raw == t or refs[0].doc_type in ("TCVN", "QCVN", "TCN", "TCCS")
                     and (refs[0].start == 0 or t.startswith(("TIÊU CHUẨN", "QUY CHUẨN")) and t[:refs[0].start].isupper())):
            return refs[0].key
    return None


def detect_metadata(raw: RawDocument, overrides: dict | None) -> tuple[str, str | None, str | None]:
    overrides = overrides or {}
    number = overrides.get("doc_number") or own_number(raw)
    head = _head(raw)
    kind = next(((i, m.group(1)) for i, t in enumerate(head) if (m := KIND.match(t))), None)
    doc_type = overrides.get("doc_type") or (doc_type_of(number) if number else "KHAC")
    if doc_type == "KHAC" and kind and not overrides.get("doc_type"):
        doc_type = KINDS[kind[1]]
    title = overrides.get("title")
    if title is None:
        for e in raw.elements[:25]:
            if isinstance(e, Line) and len(e.text) > 12 and not LETTERHEAD.match(e.text) and sum(c.isupper() for c in e.text) / max(
                    sum(c.isalpha() for c in e.text), 1) > 0.6 and not extract_refs(e.text):
                title = e.text
                break
    if title is None and kind and head[kind[0]] == kind[1]:  # "THÔNG TƯ" đứng riêng, tên văn bản ở các dòng ngay sau
        title = " ".join(head[kind[0] + 1:kind[0] + 7])[:300] or None
    return doc_type, number, title


def parse(raw: RawDocument, overrides: dict | None = None, *, max_chars: int = 2000, min_chars: int = 200) -> ParsedDocument:
    doc_type, number, title = detect_metadata(raw, overrides)
    # Gom dòng liên tiếp rồi nối dòng gãy; giữ nguyên thứ tự với bảng.
    elements: list = []
    buffer: list[Line] = []
    notes = _notes([e for e in raw.elements if isinstance(e, Line) and e.note])
    for e in raw.elements:
        if isinstance(e, Line) and e.note:
            continue
        if isinstance(e, Line):
            buffer.append(e)
        else:
            elements += _join_wrapped(buffer) + [e]
            buffer = []
    elements += _join_wrapped(buffer)

    has_articles = any(isinstance(e, Line) and DIEU.match(e.text) for e in elements)
    prefix = number or title or "Văn bản"
    units: list[_Unit] = []
    full: list[str] = []
    offset = 0

    def emit(text: str) -> int:
        nonlocal offset
        start = offset
        full.append(text)
        offset += len(text) + 1
        return start

    attached = _attached_number(elements)
    capital_roots = False  # chương mục viết hoa thì "10. Đường đi bộ" là dòng trong bảng, không phải mục
    clause = 0  # khoản gần nhất của điều đang đọc
    state = {"chuong": None, "muc": None, "dieu": None, "phuluc": None}
    article_title = ""
    section_titles: dict[tuple[int, ...], str] = {}
    section_stack: list[tuple[tuple[int, ...], str]] = []
    last_child: dict[tuple[int, ...], int] = {}
    cur: _Unit | None = None
    pending_title: tuple[str, str] | None = None

    def base_path() -> list[str]:
        return [prefix] + [v for k in ("phuluc", "chuong", "muc") if (v := state[k])]

    def add_line(unit: _Unit, text: str, page: int) -> None:
        unit.lines.append((text, page, emit(text)))
        unit.page_to = max(unit.page_to, page)

    def parent_titles(own: tuple[int, ...] = ()) -> list[str]:
        if state["dieu"]:
            return [article_title] if article_title else []
        return [t for number, _ in section_stack if number != own and (t := section_titles.get(number))]

    def start(unit: _Unit, text: str, page: int) -> _Unit:
        units.append(unit)
        add_line(unit, text, page)
        return unit

    for e in elements:
        if isinstance(e, Table):
            title_text, tlabel = (pending_title or ("", f"Bảng (trang {e.page})"))
            pending_title = None
            parent = tuple(cur.path) if cur else (prefix,)
            unit = _Unit(path=(cur.path if cur else [prefix]) + [tlabel], label=tlabel, parent=parent, kind="table",
                         heading_lines=0, titles=parent_titles())
            md = e.markdown()
            unit.table_md = md
            start(unit, (title_text + "\n" if title_text else "") + md, e.page)
            unit.page_to = e.page_to or e.page
            continue
        text, page = e.text, e.page
        if (m := TABLE_TITLE.match(text)) and len(text) < 200:
            pending_title = (text, f"Bảng {m.group(1)}")
            if cur is not None:
                add_line(cur, text, page)
            continue
        pending_title = None
        if state["dieu"] and ATTACHED.match(text):
            # Quy chuẩn ban hành kèm thông tư: từ đây đánh số mục 1.1, 2.2.1 và trích theo số hiệu của quy chuẩn.
            has_articles = False
            state.update(phuluc=None, chuong=None, muc=None, dieu=None)
            prefix = attached or prefix
            section_stack, last_child, capital_roots = [], {}, False
            section_titles.clear()
            cur = start(_Unit([prefix], "Mở đầu quy chuẩn", (prefix, "")), text, page)
        elif cur is not None and CONTENTS.search(text):
            add_line(cur, text, page)
        elif (m := PHULUC.match(text)) and not CITED.match(m.group(2)):
            state.update(phuluc=f"Phụ lục {m.group(1)}", chuong=None, muc=None, dieu=None)
            cur = start(_Unit(base_path(), f"Phụ lục {m.group(1)}", tuple(base_path())), text, page)
            section_stack, last_child = [], {}
            section_titles.clear()
        elif (m := CHUONG.match(text)) and not CITED.match(m.group(2)):
            state.update(chuong=f"Chương {m.group(1)}", muc=None, dieu=None)
            cur = start(_Unit(base_path(), state["chuong"], tuple(base_path())), text, page)
        elif has_articles and (m := MUC.match(text)):
            state.update(muc=f"Mục {m.group(1)}", dieu=None)
            cur = start(_Unit(base_path(), state["muc"], tuple(base_path())), text, page)
        elif m := DIEU.match(text):
            state["dieu"], clause = f"Điều {m.group(1)}", 0
            repealed = "(được bãi bỏ)" in text  # điều đã bãi bỏ chỉ còn tiêu đề, vẫn phải tra được
            article_title = _title(m.group(2))
            cur = start(_Unit(base_path() + [state["dieu"]], state["dieu"], tuple(base_path() + [state["dieu"]]),
                              heading_lines=int(not repealed)), text, page)
        elif has_articles and state["dieu"] and (m := _clause(text, clause)):
            path = base_path() + [state["dieu"], f"Khoản {m.group(1)}"]
            cur = start(_Unit(path, f"{state['dieu']} Khoản {m.group(1)}", tuple(base_path() + [state["dieu"]]), heading_lines=0,
                              titles=parent_titles()), text, page)
            clause = _number(m.group(1))
        elif has_articles and cur is not None and state["dieu"] and (m := DIEM.match(text)):
            add_line(cur, text, page)
        elif not has_articles and (m := CLAUSE.match(text) or SECTION.match(text)) and _plausible(m.group(1), last_child, section_stack) \
                and not (capital_roots and "." not in m.group(1) and not m.group(2).isupper()):
            parts = tuple(int(p) for p in m.group(1).split("."))
            capital_roots = capital_roots or len(parts) == 1 and m.group(2).isupper()
            while section_stack and section_stack[-1][0] != parts[:-1][:len(section_stack[-1][0])]:
                section_stack.pop()
            if parts[:-1] and section_stack[-1][0] != parts[:-1]:  # mục cha bị in sai số
                section_stack.append((parts[:-1], f"Mục {'.'.join(map(str, parts[:-1]))}"))
            section_stack.append((parts, f"Mục {m.group(1)}"))
            last_child[parts[:-1]] = parts[-1]
            heading = len(m.group(2)) <= 150 and not m.group(2).endswith(SENTENCE_END)
            path = [prefix] + [f"{s[1]}" for s in section_stack[:-1]] + [
                f"Mục {m.group(1)} {m.group(2)}" if heading else f"Mục {m.group(1)}"]
            section_titles[parts] = _title(m.group(2)) if heading else ""
            cur = start(_Unit(path, f"Mục {m.group(1)}", tuple(path[:-1]), heading_lines=int(heading),
                              titles=parent_titles(parts)), text, page)
        elif cur is not None:
            add_line(cur, text, page)
        else:
            cur = start(_Unit([prefix], "Mở đầu", (prefix,)), text, page)

    label = "Chú thích"
    for note in notes:
        # Dòng không mở đầu bằng số là phần còn lại của chú thích ở trang trước.
        if m := NOTE.match(note.text):
            label = f"Chú thích {m.group(1)}"
        start(_Unit([prefix, label], label, (prefix, label), heading_lines=0), note.text, note.page)

    return ParsedDocument(doc_type, number, title, "\n".join(full), _finalize(units, max_chars, min_chars))


def _title(text: str) -> str:
    """Tên điều hoặc mục. Dòng dài hoặc kết thúc như một câu là nội dung, không phải tên."""
    text = text.strip()
    return "" if len(text) > 200 or text.endswith((".", ";", ":")) else text


def _clause(text: str, previous: int) -> re.Match[str] | None:
    if m := KHOAN.match(text):
        return m
    m = KHOAN_NOTE.match(text)
    # Khoản chèn thêm ("2a") đứng sau khoản cùng số.
    return m if m and _number(m.group(1)) == previous + m.group(1).isdigit() else None


def _number(clause: str) -> int:
    return int(clause if clause.isdigit() else clause[:-1])


def _attached_number(elements: list) -> str | None:
    """Số hiệu quy chuẩn hoặc tiêu chuẩn đầu tiên được nêu đủ năm, dùng khi văn bản ban hành kèm quy chuẩn."""
    for e in elements:
        for ref in extract_refs(e.text) if isinstance(e, Line) else ():
            if ref.doc_type in ("QCVN", "TCVN") and not ref.ambiguous:
                return ref.key
    return None


def _plausible(num: str, last_child: dict, stack: list) -> bool:
    parts = tuple(int(p) for p in num.split("."))
    parent = parts[:-1]
    if parent and not any(s[0] == parent for s in stack):
        # Mục cha bị in sai số ("2.2 Nút giao thông" rồi "2.3.1"): vẫn nhận mục con đầu tiên nếu cha đúng là số kế tiếp.
        if len(parts) < 3 or parts[-1] != 1 or parent[-1] != last_child.get(parent[:-1], 0) + 1 \
                or not any(s[0] == parent[:-1] for s in stack):
            return False
        last_child[parent[:-1]] = parent[-1]
    expected = last_child.get(parent, 0) + 1
    # Cấp 1 hay nhảy cóc (mục 1 → mục 5 vì các mục giữa là thuật ngữ/tài liệu viện dẫn); cấp sâu hơn chặt hơn.
    return expected <= parts[-1] <= expected + (10 if not parent else 2)


def _finalize(units: list[_Unit], max_chars: int, min_chars: int) -> list[ChunkData]:
    # Bỏ đơn vị chỉ có tiêu đề (đã nằm trong path của con); gộp đơn vị ngắn vào anh em kế tiếp cùng cha.
    kept = [u for u in units if u.kind == "table" or u.body or (u.heading_lines == 0 and u.lines)]
    merged: list[_Unit] = []
    for u in kept:
        if merged and merged[-1].kind == "text" and u.kind == "text" and merged[-1].parent == u.parent \
                and len(merged[-1].body) + len(merged[-1].lines[0][0]) < min_chars:
            prev = merged.pop()
            u.lines = prev.lines + u.lines
            u.heading_lines = 0
            u.label = f"{prev.label} – {u.label}" if prev.label != u.label else u.label
            u.path = prev.path
        merged.append(u)
    chunks: list[ChunkData] = []
    for u in merged:
        # Dòng thứ hai là tên các điều, mục cha: khoản thường không nhắc lại điều của nó nói về việc gì.
        header = "\n".join(filter(None, (" › ".join(u.path), " › ".join(u.titles))))
        pages = [p for _, p, _ in u.lines]
        text_all = "\n".join(t for t, _, _ in u.lines)
        pieces = [text_all] if len(text_all) <= max_chars or u.kind == "table" else _split(text_all, max_chars)
        char_start = u.lines[0][2]
        for i, piece in enumerate(pieces, start=1):
            chunks.append(ChunkData(
                seq=len(chunks), label=u.label + (f" (phần {i}/{len(pieces)})" if len(pieces) > 1 else ""),
                path=list(u.path), kind=u.kind, text=f"{header}\n{piece}", page_from=min(pages),
                page_to=max(pages + [u.page_to]), char_start=char_start + text_all.find(piece),
                char_end=char_start + text_all.find(piece) + len(piece), table_markdown=u.table_md, part=i,
            ))
    return chunks


def _split(text: str, max_chars: int) -> list[str]:
    parts, current = [], ""
    for para in re.split(r"(?<=[.;:])\s+|\n", text):
        if current and len(current) + len(para) + 1 > max_chars:
            parts.append(current)
            current = para
        else:
            current = f"{current} {para}".strip() if current else para
    if current:
        parts.append(current)
    return parts
