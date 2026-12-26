"""Tách văn bản pháp luật thật và nạp kho chính thức. Không gọi mạng: máy chủ được thay bằng MockTransport."""

import hashlib
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
import yaml
from app.auth.models import User
from app.auth.security import hash_password
from app.core.config import get_settings
from app.documents.models import DatasetFile
from app.eval.runner import load_golden
from app.ingest import ocr, official
from app.ingest.chunker import parse
from app.ingest.extract import (
    Line,
    RawDocument,
    Table,
    _is_broken,
    _is_grid,
    _notes_from,
    extract,
    put_tables,
)
from app.ingest.models import Chunk, SourceDocument
from app.ingest.service import ingest_file
from app.qa.service import NO_MODEL, OFF_TOPIC, ask
from app.retrieval.embed import FakeEmbedder
from app.retrieval.index import build_index, promote_index
from app.validity.importer import import_docs_csv, import_relations_csv
from app.validity.models import LegalDoc, Relation
from app.validity.refs import extract_refs, normalize_ref
from app.validity.service import resolve
from sqlalchemy import func, select
from sqlalchemy.orm import Session


def _raw(*lines: str | Line) -> RawDocument:
    return RawDocument([ln if isinstance(ln, Line) else Line(ln, 1) for ln in lines], page_count=1)


def test_boxed_paragraph_is_not_a_table() -> None:
    boxed = [["", "a) Quốc lộ là đường nối liền Thủ đô"], ["đường nối liền các trung tâm", ""], ["phát triển kinh tế", ""]]
    assert not _is_grid(boxed)
    assert _is_grid([["Cấp", "120", "100"], ["Rmin", "650", "450"], ["Ghi chú dài", "", ""]])
    assert not _is_grid([["", None]])


def test_garbled_text_layer_detected() -> None:
    good = "Điều 86. Quy định chuyển tiếp đối với dự án đã phê duyệt theo Luật số 35/2024/QH15 và 3,75 m " * 3
    bad = "Di~u 86. Quy djnh chuy@n ti~p d6i v6i d\\r an da phe duy~t theo Lu~t s6 cu cua Qu6c h(>i " * 3
    assert not _is_broken([good]) and _is_broken([bad])
    assert not _is_broken(["Di~u 86"])  # quá ít chữ để kết luận


def test_footnotes_found_by_position_size_and_number() -> None:
    page = [("Điều 27. Tải trọng", 14.0), ("3.13 Trách nhiệm công bố", 14.0), ("13 Khoản này được sửa đổi", 10.0), ("01 tháng 7 năm 2026.", 10.0)]
    assert _notes_from(page) == 2
    assert _notes_from(page[:2] + [("13 Khoản này", 14.0)]) == 3  # cùng cỡ chữ thân bài
    assert _notes_from(page[:2] + [("Nơi nhận:", 10.0)]) == 3  # không đánh số


def test_page_filled_by_a_long_footnote_is_not_law_text(tmp_path: Path) -> None:
    """Chú thích trích điều của luật khác, tràn kín trang sau, không được thành điều của luật này."""
    import pymupdf

    pages = [[("Article 85. Effect", 14), ("1. This law takes effect in January.", 14), ("7 Article 85 of the Water Law says:", 11)],
             [("Article 86. Transition", 11), ("1. Drilling permits stay valid.", 11)],
             [("2. The former law ceases to have effect.", 14), ("3. Contracts signed earlier continue.", 14)],
             [("Annex set in small type", 11), ("1. First entry of the annex.", 11)]]
    pdf = pymupdf.open()
    for lines in pages:
        page = pdf.new_page()
        for i, (text, size) in enumerate(lines):
            page.insert_text((72, 72 + 24 * i), text, fontsize=size)
    path = tmp_path / "luat.pdf"
    pdf.save(path)
    found = [(e.page, e.note) for e in extract(path).elements if isinstance(e, Line)]
    assert found == [(1, False), (1, False), (1, True), (2, True), (2, True), (3, False), (3, False), (4, False), (4, False)]


def test_note_continued_on_the_next_page_keeps_its_number() -> None:
    parsed = parse(_raw("Điều 1. Hiệu lực", "1. Luật này có hiệu lực từ năm 2021.", Line("7 Điều 85 của Luật Tài nguyên nước quy định:", 1, True),
                        Line("Điều 86. Quy định chuyển tiếp", 2, True)), min_chars=0)
    assert [c.label for c in parsed.chunks] == ["Điều 1 Khoản 1", "Chú thích 7", "Chú thích 7"]


def test_consolidated_law_keeps_clause_numbers_and_notes_apart() -> None:
    parsed = parse(_raw(
        "Điều 27. Tải trọng, khổ giới hạn của đường bộ",
        "1. Tải trọng của đường bộ là khả năng chịu tải khai thác của đường bộ.",
        "2. Khổ giới hạn của đường bộ là khoảng trống có kích thước giới hạn.",
        "3.13 Trách nhiệm công bố tải trọng được quy định như sau:",
        Line("13 Khoản này được sửa đổi theo khoản 4 Điều 8", 1, True),
        Line("của Luật số 118/2025/QH15.", 1, True),
        "a) Cơ quan quản lý đường bộ thuộc Bộ Xây dựng công bố;",
        "Điều 83.40 (được bãi bỏ)",
    ), {"doc_number": "49/VBHN-VPQH"}, min_chars=0)
    chunks = {c.label: c.text for c in parsed.chunks}
    assert "a) Cơ quan quản lý" in chunks["Điều 27 Khoản 3"] and "118/2025" not in chunks["Điều 27 Khoản 3"]
    assert chunks["Chú thích 13"].endswith("Điều 8 của Luật số 118/2025/QH15.")
    assert "(được bãi bỏ)" in chunks["Điều 83"]


def test_number_inside_clause_is_not_a_clause_with_note() -> None:
    parsed = parse(_raw("Điều 1. Kích thước", "1. Chiều rộng tối thiểu là", "3.50 Mét đối với đường cấp 80"), min_chars=0)
    assert [c.label for c in parsed.chunks] == ["Điều 1 Khoản 1"]


def test_regulation_attached_to_circular_gets_its_own_sections() -> None:
    parsed = parse(_raw(
        "THÔNG TƯ", "Số: 57/2024/TT-BGTVT",
        "Điều 1. Ban hành kèm theo Thông tư này Quy chuẩn.", "Số hiệu: QCVN 117:2024/BGTVT.",
        "Điều 2. Hiệu lực thi hành", "1. Thông tư này có hiệu lực từ ngày 01 tháng 01 năm 2025.",
        "QUY CHUẨN KỸ THUẬT QUỐC GIA VỀ ĐƯỜNG BỘ CAO TỐC",
        "1. QUY ĐỊNH CHUNG ............................ 3", "2. QUY ĐỊNH KỸ THUẬT ......................... 5",
        "1. QUY ĐỊNH CHUNG", "1.1. Phạm vi điều chỉnh", "Quy chuẩn này quy định các yêu cầu kỹ thuật.",
        "2. QUY ĐỊNH KỸ THUẬT", "2.1. Yêu cầu chung",
        "2.1.1. Kết cấu công trình phải bảo đảm ổn định, bền vững, phù hợp với điều kiện tự nhiên.",
    ), min_chars=0)
    assert parsed.doc_number == "57/2024/TT-BGTVT"
    by_label = {c.label: c for c in parsed.chunks}
    assert by_label["Mục 1.1"].path[0] == "QCVN 117:2024/BGTVT" and by_label["Điều 1"].path[0] == "57/2024/TT-BGTVT"
    assert "bền vững" in by_label["Mục 2.1.1"].text and by_label["Mục 2.1.1"].path[-1] == "Mục 2.1.1"
    assert "Mục 3" not in by_label


def test_clauses_carry_the_names_of_their_article_and_parent_sections() -> None:
    law = parse(_raw(
        "Chương IV", "Điều 44. Điều kiện cấp giấy phép xây dựng", "1. Phù hợp với quy hoạch.", "2. Bảo đảm an toàn.",
        "Điều 45. Thông tư này thay thế Thông tư số 06/2021/TT-BXD.", "1. Bộ trưởng tổ chức thực hiện.",
    ), {"doc_number": "135/2025/QH15"}, min_chars=0)
    text = {c.label: c.text for c in law.chunks}
    assert text["Điều 44 Khoản 2"] == (
        "135/2025/QH15 › Chương IV › Điều 44 › Khoản 2\nĐiều kiện cấp giấy phép xây dựng\n2. Bảo đảm an toàn.")
    # Điều không có tên thì không lấy câu nội dung làm tên, cũng không mang tên của điều trước.
    assert text["Điều 45 Khoản 1"].split("\n")[1:] == ["1. Bộ trưởng tổ chức thực hiện."]

    code = parse(_raw(
        "2. QUY ĐỊNH KỸ THUẬT", "2.1. Đường phố", "2.1.1. Mặt đường phải bảo đảm độ nhám.", "2.2. Cầu đô thị",
        "2.2.1. Lan can", "Lan can phải đủ chiều cao.",
    ), {"doc_number": "QCVN 07-4:2023/BXD"}, min_chars=0)
    text = {c.label: c.text.split("\n") for c in code.chunks}
    assert text["Mục 2.1.1"][1] == "QUY ĐỊNH KỸ THUẬT › Đường phố"
    assert text["Mục 2.2.1"][1] == "QUY ĐỊNH KỸ THUẬT › Cầu đô thị" and text["Mục 2.2.1"][0].endswith("Mục 2.2.1 Lan can")


def test_consolidated_number_without_year() -> None:
    assert [(r.key, r.doc_type) for r in extract_refs("Theo 49/VBHN-VPQH và 146/2026/VBHN-LQ-VPQH")] == [
        ("49/VBHN-VPQH", "KHAC"), ("146/2026/VBHN-LQ-VPQH", "KHAC")]
    assert normalize_ref("số 049 / vbhn - vpqh") == "49/VBHN-VPQH"


def test_shipped_files_agree(db: Session) -> None:
    for name, load in (("hieu-luc.csv", import_docs_csv), ("quan-he.csv", import_relations_csv)):
        with (official.DATA / name).open("rb") as stream:
            assert load(db, stream).errors == []
    sources = json.loads((official.DATA / "nguon.json").read_text(encoding="utf-8"))
    cases = load_golden((official.DATA / "cau-hoi.jsonl").read_text(encoding="utf-8"))
    assert len(cases) == 178 and {d for c in cases for d, _ in c.expected} == {s["doc_number"] for s in sources}
    assert all(resolve(db, s["doc_number"], date(2026, 12, 22)).found for s in sources)

    def status(ref: str, at: date) -> str:
        return resolve(db, ref, at).status_at_date

    assert status("35/2024/QH15", date(2026, 2, 28)) == "in_force"
    assert status("35/2024/QH15", date(2026, 3, 1)) == "partially_amended"
    assert status("QCVN 07:2023/BXD", date(2026, 1, 23)) == "partially_amended"
    assert status("QCVN 07-4:2023/BXD", date(2026, 12, 23)) == "in_force"
    assert status("QCVN 07-11:2026/BXD", date(2026, 12, 23)) == "not_yet_effective"
    assert status("135/2025/QH15", date(2026, 6, 30)) == "not_yet_effective"
    assert status("50/2014/QH13", date(2026, 7, 1)) == "expired"
    assert status("135/2025/QH15", date(2026, 12, 31)) == "in_force"
    assert status("135/2025/QH15", date(2027, 1, 1)) == "partially_amended"
    assert status("105/2025/NĐ-CP", date(2026, 9, 14)) == "in_force"
    assert status("105/2025/NĐ-CP", date(2026, 9, 15)) == "partially_amended"
    assert status("181/2026/VBHN-LQ-VPQH", date(2027, 2, 28)) == "not_yet_effective"
    for old, new in (("175/2024/NĐ-CP", "217/2026/NĐ-CP"), ("06/2021/NĐ-CP", "207/2026/NĐ-CP"), ("06/2021/TT-BXD", "34/2026/TT-BXD")):
        assert status(old, date(2026, 7, 1)) == "expired" and status(new, date(2026, 7, 1)) == "in_force"
        assert resolve(db, old, date(2026, 12, 24)).current_doc_key == new
    assert status("91/2026/VBHN-NĐ-BXD", date(2026, 12, 24)) == "in_force"
    # Bản hợp nhất Luật Đất đai chưa gồm Nghị quyết 254 (thời hạn báo trước khi thu hồi đất), nên phải có lời nhắc.
    land = resolve(db, "133/VBHN-VPQH", date(2026, 12, 26))
    assert land.severity == "warning" and "254/2025/QH15" in land.message
    assert resolve(db, "QCVN 115:2024/BGTVT", date(2025, 1, 1)).current_doc_key == "QCVN 117:2024/BGTVT"


@pytest.fixture
def shop(db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Kho nguồn nhỏ với một PDF hai điều và máy chủ giả đếm số lần tải."""
    import pymupdf

    monkeypatch.setattr(get_settings(), "upload_dir", tmp_path / "uploads")
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), ["Article heading", "Lane width shall be at least 3.75 metres for class 120 roads.",
                                          "Shoulders shall be paved and kept clear of obstacles."])
    data = pdf.tobytes()
    folder = tmp_path / "phap-ly"
    folder.mkdir()
    item = {"doc_number": "35/2024/QH15", "doc_type": "LUAT", "title": "Luật thử", "url": official.HOST + "a/b.pdf",
            "sha256": hashlib.sha256(data).hexdigest(), "license": "thử"}
    (folder / "nguon.json").write_text(json.dumps([item]))
    for name in ("hieu-luc.csv", "quan-he.csv"):
        (folder / name).write_bytes((official.DATA / name).read_bytes())
    user = User(username="chu", password_hash=hash_password("mat-khau-an-toan-123"), role="admin")
    db.add(user)
    db.flush()
    calls: list[str] = []
    body = [data]

    def serve(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=body[0])

    return folder, user, httpx.Client(transport=httpx.MockTransport(serve)), calls, body


def test_load_once_then_answers_warn_about_amended_law(db: Session, shop, tmp_path: Path) -> None:
    folder, user, client, calls, _ = shop
    added = official.load(db, client, user, folder)
    assert [(d.doc_number, d.title) for d in added] == [("35/2024/QH15", "Luật thử")]
    link = db.scalar(select(DatasetFile))
    assert link.source.startswith(official.HOST) and link.license == "thử" and not link.confidential
    assert official.load(db, client, user, folder) == [] and len(calls) == 1

    promote_index(db, build_index(db, FakeEmbedder(), root=tmp_path / "index").id)
    answer, sources = ask(db, get_settings(), "lane width class 120", date(2026, 12, 22))
    assert answer.answer == NO_MODEL and not answer.grounded
    # Câu ngoài phạm vi vẫn thấy đoạn gần nhất, nhưng phải được báo là có thể không liên quan.
    answer, near = ask(db, get_settings(), "Which class won the football championship last year?")
    assert answer.answer == OFF_TOPIC and near
    # Không trùng từ nào thì không đưa ra đoạn vô can.
    assert ask(db, get_settings(), "Ai vô địch giải bóng đá?")[1] == []
    assert sources[0]["doc_number"] == "35/2024/QH15" and "118/2025/QH15" in sources[0]["note"]
    _, sources = ask(db, get_settings(), "lane width class 120", date(2026, 2, 28))
    assert sources[0]["note"] is None
    # Luật mới đã ban hành nhưng chưa tới ngày: vẫn trả lời theo luật cũ, kèm lời nhắc.
    old = db.scalar(select(LegalDoc).where(LegalDoc.key == "35/2024/QH15"))
    db.add(new := LegalDoc(key="99/2027/QH16", doc_type="LUAT", status="unknown", effective_date=date(2027, 3, 1)))
    db.flush()
    db.add(Relation(from_doc_id=new.id, relation="replaces", to_doc_id=old.id, effective_date=date(2027, 3, 1)))
    db.commit()
    _, sources = ask(db, get_settings(), "lane width class 120", date(2026, 2, 28))
    assert sources[0]["note"].startswith("Từ ngày 01/03/2027, 35/2024/QH15 được thay bằng 99/2027/QH16.")


def test_changed_file_or_foreign_host_is_refused(db: Session, shop) -> None:
    folder, user, client, calls, body = shop
    body[0] = body[0] + b"%doi"
    with pytest.raises(ValueError, match="đã khác"):
        official.load(db, client, user, folder)
    assert db.scalar(select(SourceDocument)) is None
    with pytest.raises(ValueError, match="ngoài kho"):
        official.download(client, "https://datafiles.chinhphu.vn.example.com/a.pdf", "0" * 64)
    assert len(calls) == 1


SCAN_LINES = ["^ˆ <*", "Chương TV", "Điều 20. Yêu cầu đối với thiết kế xây dựng",
              "7. Tuân thủ quy chuẩn xây dựng, tiêu chuẩn áp dụng và yêu cầu về công năng sử dụng."]


def _scan(path: Path, pages: int = 1) -> bytes:
    """PDF chỉ có ảnh, như bản quét."""
    import pymupdf

    pdf = pymupdf.open()
    dot = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 40, 40), False)
    dot.clear_with(200)
    for _ in range(pages):
        pdf.new_page().insert_image((50, 50, 300, 300), pixmap=dot)
    path.write_bytes(data := pdf.tobytes())
    return data


def test_noise_dropped_and_chapter_numerals_repaired() -> None:
    assert ocr.keep(["^ˆ <*", "", "—", "13", "a", "Chương TV", "Chương Ï", "Chương VH", "Chương trình"]) == [
        "13", "Chương IV", "Chương I", "Chương VII", "Chương trình"]


def test_smudged_clause_starts_are_repaired_but_text_is_not() -> None:
    assert ocr.keep(["- 6. Tổ chức", "__ 6, Chủ sở hữu", "| 11. Tổ chức", "-_1, Thẩm quyền", "_ Phụ lục HI", '" Chương II']) == [
        "6. Tổ chức", "6. Chủ sở hữu", "11. Tổ chức", "1. Thẩm quyền", "Phụ lục III", "Chương II"]
    same = ["- 6 tháng", "3,75 m", "12, 13 và 14", "- 5.000 đồng", "1.5. Mục", "Phụ lục I Nghị định này", "a) Chủ đầu tư"]
    assert ocr.keep(same) == same
    assert ocr.keep(["không quá 25 kmih;", "nhỏ hơn 15 kmíh"]) == ["không quá 25 km/h;", "nhỏ hơn 15 km/h"]


def test_scan_reads_only_the_pages_asked_for() -> None:
    asked: list[int] = []
    read = lambda _, pages: asked.extend(pages) or {}
    ocr.within(read, 1, 3)(Path("x"), [1, 3, 4, 9])
    ocr.within(read, 4, None)(Path("x"), [1, 3, 4, 9])
    assert asked == [1, 3, 4, 9]
    asked.clear()
    ocr.within(read, 3, 4)(Path("x"), [1, 3, 4, 9])
    assert asked == [3, 4]


def test_numbered_table_rows_are_not_sections_and_misprinted_parent_is_bridged() -> None:
    parsed = parse(_raw(
        "1 QUY ĐỊNH CHUNG", "1.1 Phạm vi điều chỉnh", "Quy chuẩn này quy định các yêu cầu.", "2 QUY ĐỊNH KỸ THUẬT",
        "2.1 Mặt cắt ngang", "2.1.1 Kích thước lấy theo bảng.", "9. Đường xe đạp 2 1,50", "10. Đường đi bộ 2 0,75",
        "2.1.2 Đường xe đạp phải bảo đảm mỹ quan.", "2.1 Nút giao thông", "2.2.1 Tổ chức nút giao", "Theo Bảng 8.",
        "2.2.2 Góc giao tối thiểu là 60 độ.", "2.4.1 Mục nhảy cóc không được nhận.",
        "2.3 Đường chuyên dụng phục vụ việc vận chuyển cho khu công nghiệp, nhà máy, kho tàng, bến cảng, thành phần xe chạy trên đường "
        "chủ yếu là các xe tải nặng, xe tải kéo moóc, được quy định như sau:",
    ), {"doc_number": "QCVN 07-4:2023/BXD"}, min_chars=0)
    chunks = {c.label: c for c in parsed.chunks}
    assert list(chunks) == ["Mục 1.1", "Mục 2.1.1", "Mục 2.1.2", "Mục 2.2.1", "Mục 2.2.2", "Mục 2.3"]
    assert "10. Đường đi bộ" in chunks["Mục 2.1.1"].text and "2.4.1" in chunks["Mục 2.2.2"].text
    assert chunks["Mục 2.2.2"].path[1:3] == ["Mục 2", "Mục 2.2"] and chunks["Mục 2.3"].path[1:-1] == ["Mục 2"]


def test_copied_table_replaces_the_scanned_one() -> None:
    def scan() -> RawDocument:
        return RawDocument([Line(t, p) for t, p in (
            ("2.1.1 Theo Bảng 1.", 1), ("Bảng 1 — Tầm nhìn", 1), ("60 7S", 1), ("Bảng 1 (kết thúc)", 2), ("40 4O", 2), ("Ghi chú.", 2))])

    table = {"title": "Bảng 1 — Tầm nhìn", "rows": [["Tốc độ", "Tầm nhìn"], ["60", "75"]],
             "cut": [{"page": 1, "from": "Bảng 1"}, {"page": 2, "from": "Bảng 1", "to": "Ghi chú"}]}
    put_tables(raw := scan(), [table])
    assert [e.text if isinstance(e, Line) else (e.rows, e.page, e.page_to) for e in raw.elements] == [
        "2.1.1 Theo Bảng 1.", "Bảng 1 — Tầm nhìn", (table["rows"], 1, 2), "Ghi chú."]
    # Máy khác đọc tiêu đề khác đi: không bỏ chữ nào, bảng đúng vẫn có mặt.
    put_tables(raw := scan(), [table | {"cut": [{"page": 1, "from": "Bang I"}]}])
    assert len(raw.elements) == 8 and [isinstance(e, Table) for e in raw.elements].index(True) == 4
    # Không thấy dòng kết thúc thì chỉ bỏ dòng tiêu đề, giữ phần còn lại.
    put_tables(raw := scan(), [table | {"cut": [{"page": 2, "from": "Bảng 1", "to": "Không có"}]}])
    assert [e.text for e in raw.elements if isinstance(e, Line) and e.page == 2] == ["Bảng 1 — Tầm nhìn", "40 4O", "Ghi chú."]


def test_copied_tables_match_the_urban_rules() -> None:
    """Hai lần chép độc lập từ cùng bảng in: bảng trong kho tra cứu và trị số trong bộ luật."""
    copied = {}
    for item in json.loads((official.DATA / "nguon.json").read_text(encoding="utf-8")):
        if "tables" not in item:
            continue
        found = json.loads((official.DATA / item["tables"]).read_text(encoding="utf-8"))
        assert all(item["first_page"] <= cut["page"] <= item["last_page"] for t in found for cut in t["cut"])
        copied[item["doc_number"]] = grids = {t["title"].split(" —")[0]: t for t in found if "rows" in t}
        for t in grids.values():
            assert len({len(row) for row in t["rows"]}) == 1 and all(cell.strip() for row in t["rows"] for cell in row)
    assert {k: list(v) for k, v in copied.items()} == {
        f"QCVN 07-{part}:2023/BXD": [f"Bảng {n}" for n in range(1, last + 1)] for part, last in ((4, 9), (2, 1), (7, 12))}
    tables = copied["QCVN 07-4:2023/BXD"]
    rules = {r["id"]: r["thresholds"] for r in yaml.safe_load((official.DATA.parents[1] / "rules/do_thi_v1.yaml").read_text("utf-8"))}
    head, *rows = tables["Bảng 1"]["rows"]

    def row(start: str) -> dict[int, float]:
        cells = next(r for r in rows if r[0].startswith(start))[1:]
        return {int(v): float(c.split(" (")[0].replace(" ", "")) for v, c in zip(head[1:], cells, strict=True)}

    def limits(rule: str) -> dict[int, float]:
        return {int(v): float(t["min"] if isinstance(t, dict) else t) for v, t in rules[rule].items()}

    for rule, start in (("H-RMIN-DT", "1. Bán kính đường cong nằm 1), m: tối thiểu giới hạn"), ("V-GMAX-DT", "4."), ("V-GLEN-DT", "6."),
                        ("V-CLEN-DT", "8."), ("V-RCREST-DT", "7. Bán kính đường cong đứng tối thiểu 7), m, lồi, giới hạn"),
                        ("V-RSAG-DT", "7. Bán kính đường cong đứng tối thiểu 7), m, lõm, giới hạn")):
        assert limits(rule) == row(start), rule
    lanes = {(int(v), float(r[4].replace(",", "."))) for r in tables["Bảng 3"]["rows"][1:] for v in r[2].split(", ") if v != "–"}
    assert lanes == set(limits("X-LANE-DT").items())


def test_wrapped_line_naming_an_annex_is_not_a_heading() -> None:
    parsed = parse(_raw("Chương II", "THI CÔNG", "Điều 3. Phân loại", "1. Công trình được quy định chi tiết tại", "Phụ lục I Nghị định này.",
                        "2. Sự cố được quy định tại", "Chương IV Nghị định này; và", "Phụ lục II ban hành kèm theo Nghị định này.",
                        "Phụ lục III", "MẪU ĐƠN", "Nội dung mẫu đơn đề nghị."), {"doc_number": "207/2026/NĐ-CP"}, min_chars=0)
    assert [(c.label, c.path[1]) for c in parsed.chunks if c.label.startswith("Điều")] == [
        ("Điều 3 Khoản 1", "Chương II"), ("Điều 3 Khoản 2", "Chương II")]
    assert {c.path[1] for c in parsed.chunks if "mẫu đơn" in c.text} == {"Phụ lục III"}


def test_only_listed_misreads_are_corrected() -> None:
    fixes = [{"page": 2, "read": "53. Người", "printed": "5. Người"}, {"page": 9, "read": "a", "printed": "b"}]
    pages = {1: ["53. Người"], 2: ["53. Người quyết định", "53. Dự án", "khoản 53. Người"]}
    assert ocr.corrected(lambda *_: pages, fixes)(Path("x"), [1, 2]) == {
        1: ["53. Người"], 2: ["5. Người quyết định", "53. Dự án", "khoản 53. Người"]}


def test_only_full_scans_are_read(tmp_path: Path) -> None:
    import pymupdf

    path = tmp_path / "quet.pdf"
    _scan(path, 2)
    raw = extract(path, None, lambda _, pages: {n: [["Trang đầu tiên", "Trang tiếp theo"][n - 1]] for n in pages})
    assert [(e.text, e.page) for e in raw.elements] == [("Trang đầu tiên", 1), ("Trang tiếp theo", 2)] and raw.needs_ocr
    assert extract(path).elements == []
    # Tệp có lớp chữ kèm một trang ảnh: không trộn chữ nhận dạng vào mà không báo.
    with pymupdf.open(path) as pdf:
        pdf.new_page().insert_text((72, 72), "Lane width shall be at least 3.75 metres.")
        pdf.new_page().insert_text((72, 72), "Shoulders shall be paved and kept clear.")
        pdf.save(tmp_path / "lan.pdf")
    assert all(e.page > 2 for e in extract(tmp_path / "lan.pdf", None, lambda *_: pytest.fail("không được đọc ảnh")).elements)


def test_scanned_law_waits_for_ocr_then_warns(db: Session, shop, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder, user, client, calls, body = shop
    body[0] = _scan(tmp_path / "quet.pdf")
    item = json.loads((folder / "nguon.json").read_text())[0] | {
        "doc_number": "135/2025/QH15", "sha256": hashlib.sha256(body[0]).hexdigest(), "scan": True,
        "misreads": [{"page": 1, "read": "7. Tuân thủ", "printed": "1. Tuân thủ"}], "first_page": 1, "last_page": 1,
        "tables": "bang.json"}
    (folder / "bang.json").write_text(json.dumps([{"title": "Bảng 1 — Mức phạt", "cut": [{"page": 1, "from": "Bảng 1"}],
                                                   "rows": [["Cấp", "Mức"], ["II", "7,5"]]}]))
    (folder / "nguon.json").write_text(json.dumps([item]))
    monkeypatch.setattr(ocr, "available", lambda: False)
    assert official.load(db, client, user, folder) == [] and calls == []

    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "_read", lambda _: ocr.keep(SCAN_LINES))
    law = official.load(db, client, user, folder)[0]
    chunk = db.scalar(select(Chunk).where(Chunk.source_document_id == law.id))
    assert chunk.path == ["135/2025/QH15", "Chương IV", "Điều 20", "Khoản 1"] and law.needs_ocr
    table = db.scalar(select(Chunk).where(Chunk.source_document_id == law.id, Chunk.kind == "table"))
    assert table.label == "Bảng 1" and "| II | 7,5 |" in table.table_markdown
    promote_index(db, build_index(db, FakeEmbedder(), root=tmp_path / "index").id)
    _, sources = ask(db, get_settings(), "quy chuẩn thiết kế xây dựng", date(2026, 12, 22))
    assert ocr.SCAN_NOTE in sources[0]["note"] and sources[0]["note"].endswith("Trang 1.")

    # Hồ sơ rà soát dạng quét không được lấy số liệu từ chữ nhận dạng.
    from app.documents.models import StoredFile
    draft = ingest_file(db, db.get(StoredFile, law.stored_file_id), None)
    assert draft.needs_ocr and db.scalar(select(Chunk.id).where(Chunk.source_document_id == draft.id)) is None


@pytest.mark.skipif(not ocr.available(), reason="máy không có Tesseract tiếng Việt")
def test_real_tesseract_reads_an_image_page(tmp_path: Path) -> None:
    import pymupdf

    text = pymupdf.open()
    text.new_page().insert_text((60, 100), "Khoan 1 rong 3.75 met", fontsize=22)
    scan = pymupdf.open()
    scan.new_page().insert_image((0, 0, 595, 842), pixmap=text[0].get_pixmap(dpi=200))
    scan.save(tmp_path / "anh.pdf")
    assert "3.75" in " ".join(ocr.read_pages(tmp_path / "anh.pdf", [1])[1])


def test_scan_notes_are_split_at_the_printed_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Vạch kẻ ngắn sát lề trái ngăn chú thích; vạch dưới quốc hiệu, viền bảng và gạch chân thì không."""
    import pymupdf

    pdf = pymupdf.open()
    rules = [(110, 640, 250, 640), (300, 60, 460, 60), (60, 400, 540, 400), (250, 500, 390, 500)]
    for x0, y0, x1, y1 in rules:
        pdf.new_page().draw_line((x0, y0), (x1, y1), width=1)
    path = tmp_path / "hop-nhat.pdf"
    pdf.save(path)
    found = [ocr.rule_at(page) for page in pdf]
    assert found[0] == pytest.approx(640 / 842, abs=0.005) and found[1:] == [None, None, None]

    heights = []

    def read(image: bytes) -> list[str]:
        heights.append(pymupdf.Pixmap(image).height)
        return ["Điều 9. Tiêu chí", "5.”8 Người đứng đầu", "c)#° (được bãi bỏ)", "14a.* Dự án", "1.600 tỷ đồng"] if len(heights) % 2 else ["78 Khoản này"]

    monkeypatch.setattr(ocr, "_read", read)
    lines = ocr.read_pages(path, [1], notes=True)[1]
    assert lines == ["Điều 9. Tiêu chí", "5. Người đứng đầu", "c) (được bãi bỏ)", "14a. Dự án", "1.600 tỷ đồng", ocr.NOTES, "78 Khoản này"]
    assert sum(heights) == pytest.approx(842 / 72 * ocr.DPI, rel=0.01)
    heights.clear()
    assert ocr.NOTES not in ocr.read_pages(path, [1])[1] and len(heights) == 1
    # Trang không có chú thích trong cùng văn bản vẫn được sửa đầu dòng.
    heights.clear()
    assert ocr.read_pages(path, [2], notes=True)[2] == lines[:5]

    _scan(path, 1)
    raw = extract(path, None, lambda *_: {1: lines})
    assert [(e.text, e.note) for e in raw.elements][-2:] == [("1.600 tỷ đồng", False), ("78 Khoản này", True)]


def test_loader_splits_notes_only_for_sources_that_ask(db: Session, shop, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder, user, client, _, body = shop
    body[0] = _scan(tmp_path / "hop-nhat.pdf")
    item = json.loads((folder / "nguon.json").read_text())[0] | {"scan": True, "sha256": hashlib.sha256(body[0]).hexdigest()}
    monkeypatch.setattr(ocr, "available", lambda: True)
    asked = []
    monkeypatch.setattr(ocr, "read_pages", lambda _, pages, notes=False, whole=(): asked.append((notes, whole)) or {
        p: ["Điều 9. Tiêu chí phân loại", "1. Dự án từ 4.600 tỷ đồng trở lên.", ocr.NOTES, "Điều 86. Của luật khác"] for p in pages})
    for number, extra in (("1/VBHN-VPQH", {"footnotes": True}), ("2/VBHN-VPQH", {"misreads": []}), ("3/VBHN-VPQH", {"whole_pages": [1]})):
        (folder / "nguon.json").write_text(json.dumps([item | extra | {"doc_number": number}]))
        official.load(db, client, user, folder)
    assert asked == [(True, ()), (False, ()), (False, [1])]
    assert not db.scalars(select(Chunk.label).where(Chunk.label.startswith("Điều 86"))).all()


def test_misread_digits_in_references() -> None:
    assert ocr.keep(["khoản ] Điều này, khoản I Điều 9 và khoản § Điều § của Luật", "Trước ngày 3] tháng 12", "xem [3] và khoản Is"]) == [
        "khoản 1 Điều này, khoản 1 Điều 9 và khoản 8 Điều 8 của Luật", "Trước ngày 31 tháng 12", "xem [3] và khoản Is"]


def test_misread_point_letters_and_smudged_articles() -> None:
    assert ocr.keep(["ø) Có tên trong danh sách", "__ đ) Không hoàn trả", "©) Theo yêu cầu", "¡) Tổ chức", "§. Sử dụng nhà thầu phụ",
                     ": Điều 66. Cấp Giấy", "không quá l4 ngày"]) == [
        "g) Có tên trong danh sách", "đ) Không hoàn trả", "c) Theo yêu cầu", "i) Tổ chức", "8. Sử dụng nhà thầu phụ",
        "Điều 66. Cấp Giấy", "không quá 14 ngày"]
    # Điều của luật khác được trích trong ngoặc kép không phải điều của luật này; mục "8)" trong ghi chú bảng giữ nguyên.
    # "I1" có khi là số 1, có khi là số 11, nên phải soi ảnh.
    kept = ["Mục I1", "“Điều 3. Giao dịch phải công chứng", "8) Đối với đường có xe đạp", "Điều 13 của Luật này", "- Điều 8 và Điều 9 của Luật này"]
    assert ocr.keep(kept) == kept


def test_point_letters_follow_their_neighbours_or_stay() -> None:
    def fixed(*letters: str) -> str:
        pages = {n: [f"{c}) Nội dung" if c.isalpha() else f"{c}. Khoản mới"] for n, c in enumerate(letters)}
        ocr.points_in_order(pages)
        return "".join(line[0] for lines in pages.values() for line in lines)

    assert fixed("a", "b", "c", "đ", "đ", "e") == "abcdđe"
    assert fixed("a", "b", "e", "đ", "đ", "c", "g") == "abcdđeg"
    # Điểm d có thể đã mất cả dòng, nên điểm đ cuối cùng hoặc trước điểm e không bị đổi.
    assert fixed("a", "b", "c", "đ") == "abcđ" and fixed("a", "b", "c", "đ", "e") == "abcđe"
    assert fixed("a", "b", "2", "e", "d") == "ab2ed"


def test_skewed_pages_are_read_as_one_block(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path, layouts = _scan(tmp_path / "nghieng.pdf", 2), []
    monkeypatch.setattr(ocr, "_read", lambda _, layout="4": layouts.append(layout) or ["Điều 1. Phạm vi"])
    monkeypatch.setattr(ocr.os, "cpu_count", lambda: 1)
    assert list(ocr.read_pages(tmp_path / "nghieng.pdf", [1, 2], whole=[2])) == [1, 2] and path
    assert layouts == ["4", "6"]


def test_inserted_clauses_have_their_own_label() -> None:
    parsed = parse(_raw("Điều 69. Sử dụng vốn nhà nước", "1. Vốn nhà nước được dùng để hỗ trợ xây dựng công trình.",
                        "2.105 Tỷ lệ vốn nhà nước không quá 50% tổng mức đầu tư.", "2a.106 Tỷ lệ cao hơn nhưng không quá 70% tổng mức đầu tư.",
                        "3. Chính phủ quy định chi tiết."), min_chars=0)
    assert [c.label for c in parsed.chunks if "Khoản" in c.label] == [f"Điều 69 Khoản {n}" for n in ("1", "2", "2a", "3")]


def test_words_are_corrected_whole_and_keep_their_case() -> None:
    words = {"hằm": "hầm", "tắt cả": "tất cả"}
    pages = {1: ["Hằm chui, ĐƯỜNG HẰM và tắt cả hằm", "hằmm tắt đèn"]}
    assert ocr.corrected(lambda *_: pages, [], words)(Path("x"), [1]) == {
        1: ["Hầm chui, ĐƯỜNG HẦM và tất cả hầm", "hằmm tắt đèn"]}


def test_figure_text_is_cut_and_leaves_its_caption() -> None:
    raw = RawDocument([Line("Trước", 1), Line("Hình 1 rác", 1), Line("@ 0 ?", 1), Line("CHÚ DẪN", 1)], 1, [])
    put_tables(raw, [{"title": "Hình 1", "cut": [{"page": 1, "from": "Hình 1", "to": "CHÚ"}]}])
    assert [e.text for e in raw.elements] == ["Trước", "Hình 1", "CHÚ DẪN"]


def test_parts_of_one_scan_are_separate_documents(db: Session, shop, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder, user, client, calls, body = shop
    body[0] = _scan(tmp_path / "gop.pdf", 3)
    item = json.loads((folder / "nguon.json").read_text())[0] | {"doc_type": "QCVN", "scan": True, "words": "chu.json",
                                                                "sha256": hashlib.sha256(body[0]).hexdigest()}
    parts = [item | {"doc_number": f"QCVN 07-{n}:2023/BXD", "first_page": n, "last_page": n} for n in (1, 2, 3)]
    (folder / "chu.json").write_text(json.dumps({"hằm": "hầm"}))
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "read_pages", lambda _, pages: {
        p: ["1 QUY ĐỊNH CHUNG", "1.1 Phạm vi", f"Phần số {p} quy định về đường hằm trong đô thị."] for p in pages})

    # Máy đã nạp phần đầu từ trước vẫn nhận thêm các phần mới của cùng tệp, và chỉ tải tệp một lần.
    (folder / "nguon.json").write_text(json.dumps(parts[:1]))
    assert len(official.load(db, client, user, folder)) == 1 and len(calls) == 1
    (folder / "nguon.json").write_text(json.dumps(parts))
    assert [d.doc_number for d in official.load(db, client, user, folder)] == [p["doc_number"] for p in parts[1:]]
    assert len(calls) == 2 and official.load(db, client, user, folder) == [] and len(calls) == 2

    texts = {d.doc_number: " ".join(db.scalars(select(Chunk.text).where(Chunk.source_document_id == d.id)))
             for d in db.scalars(select(SourceDocument))}
    assert list(texts) == [p["doc_number"] for p in parts]
    assert all(f"Phần số {n} quy định về đường hầm" in t for n, t in enumerate(texts.values(), 1))
    assert db.scalar(select(func.count()).select_from(DatasetFile)) == 1
