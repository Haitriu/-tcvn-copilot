from io import BytesIO
from pathlib import Path

import pytest
from app.documents.service import save_upload
from app.ingest.chunker import parse
from app.ingest.extract import Line, RawDocument, Table, extract
from app.ingest.models import Chunk, SourceDocument
from app.ingest.service import ingest_file
from app.jobs import queue
from app.jobs.worker import run_once
from sqlalchemy import select
from sqlalchemy.orm import Session

from .fixtures.make_samples import make_decree_docx, make_tcvn_pdf


@pytest.fixture(scope="module")
def samples(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    d = tmp_path_factory.mktemp("samples")
    return make_decree_docx(d), make_tcvn_pdf(d)


def by_label(chunks, label: str):
    return next(c for c in chunks if c.label == label)


def test_docx_decree_tree_and_labels(samples) -> None:
    parsed = parse(extract(samples[0]))
    assert parsed.doc_type == "NGHI_DINH" and parsed.doc_number == "10/2021/NĐ-CP"
    assert parsed.title and "QUẢN LÝ CHI PHÍ" in parsed.title
    labels = [c.label for c in parsed.chunks]
    assert any(label.startswith("Điều 2 Khoản 2") for label in labels)
    k2 = next(c for c in parsed.chunks if "Điều 2 Khoản 2" in c.label)
    assert "a) Dự án đầu tư theo phương thức đối tác công tư" in k2.text and "đ) Dự án khác" in k2.text
    assert "Chương I" in k2.path[1] and "Điều 2" in k2.path
    assert k2.text.startswith("10/2021/NĐ-CP › Chương I › Điều 2 › Khoản 2")
    # Điều chỉ có tiêu đề không tạo chunk rỗng.
    assert all(len(c.text.split("\n", 1)[1].strip()) > 0 for c in parsed.chunks)
    table = next(c for c in parsed.chunks if c.kind == "table")
    assert "| Loại công trình | Hệ số |" in table.table_markdown and "Đường cấp II" in table.text


def test_pdf_tcvn_sections_not_confused_with_measurements(samples) -> None:
    raw = extract(samples[1])
    assert raw.page_count == 2 and not raw.needs_ocr
    parsed = parse(raw)
    assert parsed.doc_type == "TCVN" and parsed.doc_number == "TCVN 4054:2005"
    lanes = next(c for c in parsed.chunks if c.label == "Mục 5.2.3")
    # "3.5 m" nằm giữa câu và dòng nối được thành một đoạn, không thành mục mới.
    assert "bằng 3.5 m đối với đường cấp III" in lanes.text and "phải được kiểm tra" in lanes.text
    assert not any(c.label == "Mục 3.5" for c in parsed.chunks)
    assert lanes.path[-1].startswith("Mục 5.2.3 Bề rộng làn xe") and lanes.page_from == 1
    assert any(c.label == "Mục 5.3" and c.page_from == 2 for c in parsed.chunks)


def test_pdf_running_header_and_page_numbers_removed(samples) -> None:
    raw = extract(samples[1])
    texts = [e.text for e in raw.elements if hasattr(e, "text")]
    assert texts.count("TCVN 4054:2005") == 1  # chỉ còn tiêu đề thật ở thân trang 1, header lặp mỗi trang bị bỏ
    assert "1" not in texts and "2" not in texts


def test_cross_page_table_merged_with_title(samples) -> None:
    parsed = parse(extract(samples[1]))
    tables = [c for c in parsed.chunks if c.kind == "table"]
    assert len(tables) == 1
    md = tables[0].table_markdown
    assert tables[0].label == "Bảng 3" and tables[0].text.count("Bảng 3 – Tốc độ thiết kế") >= 1
    assert all(token in md for token in ("120", "100", "80", "60"))
    assert (tables[0].page_from, tables[0].page_to) == (1, 2)


def test_long_chunk_split_and_short_merged() -> None:
    from app.ingest.extract import Line, RawDocument

    long_sentence = "Nội dung rất dài của khoản này nhằm kiểm tra việc cắt đoạn theo câu. " * 60
    raw = RawDocument(elements=[
        Line("Điều 1. Quy định chung", 1), Line("1. Ngắn.", 1), Line("2. Khoản kế tiếp cũng khá ngắn gọn.", 1),
        Line("Điều 2. Dài", 1), Line("1. " + long_sentence, 1),
    ], page_count=1)
    chunks = parse(raw, max_chars=800, min_chars=200).chunks
    merged = [c for c in chunks if "Khoản 1" in c.label and "Khoản 2" in c.label]
    assert len(merged) == 1  # khoản ngắn gộp với khoản kế tiếp cùng Điều
    parts = [c for c in chunks if c.path[-2:] == ["Điều 2", "Khoản 1"]]
    assert len(parts) > 1 and [c.part for c in parts] == list(range(1, len(parts) + 1))
    assert all(len(c.text) < 1000 for c in parts)


def test_scanned_pdf_marked_needs_ocr(tmp_path: Path) -> None:
    from fpdf import FPDF

    pdf = FPDF()
    for _ in range(2):
        pdf.add_page()
        pdf.image(_png(tmp_path), x=10, y=10, w=50)
    path = tmp_path / "scan.pdf"
    pdf.output(str(path))
    raw = extract(path)
    assert raw.needs_ocr and raw.ocr_pages == [1, 2]


def _png(directory: Path) -> str:
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    raw = b"".join(b"\x00" + b"\xff\x00\x00" * 8 for _ in range(8))
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0)) + chunk(
        b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    path = directory / "red.png"
    path.write_bytes(png)
    return str(path)


def test_unsupported_file_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "x.bin"
    bad.write_bytes(b"hello world")
    with pytest.raises(ValueError):
        extract(bad)


def test_ingest_service_persists_and_replaces(db: Session, samples, tmp_path: Path) -> None:
    from app.auth.models import User
    from app.documents.models import Dataset
    from app.documents.service import new_version

    user = User(username="u", password_hash="x", role="admin")
    db.add(user)
    db.flush()
    ds = Dataset(name="corpus", kind="legal_corpus", created_by=user.id)
    db.add(ds)
    db.flush()
    version = new_version(db, ds.id, user.id, None)
    stored = save_upload(db, BytesIO(samples[1].read_bytes()), "tcvn_4054.pdf", "application/pdf")
    db.commit()

    first = ingest_file(db, stored, version.id)
    n_first = len(db.scalars(select(Chunk).where(Chunk.source_document_id == first.id)).all())
    second = ingest_file(db, stored, version.id)  # nạp lại: thay thế, không nhân đôi
    db.commit()
    assert db.scalars(select(SourceDocument)).all() == [second]
    chunks = db.scalars(select(Chunk).where(Chunk.source_document_id == second.id).order_by(Chunk.seq)).all()
    assert len(chunks) == n_first and [c.seq for c in chunks] == list(range(n_first))
    assert second.doc_number == "TCVN 4054:2005" and second.full_text
    c = next(c for c in chunks if c.label == "Mục 5.2.3")
    assert "Bề rộng một làn xe" in second.full_text[c.char_start:c.char_end]


def test_ingest_job_runs_through_worker(db: Session, samples) -> None:
    stored = save_upload(db, BytesIO(samples[0].read_bytes()), "nghi_dinh.docx", None)
    job = queue.enqueue(db, "ingest_document", {"stored_file_id": stored.id, "dataset_version_id": None,
                                                "overrides": {"title": "Tiêu đề ghi đè"}})
    db.commit()
    assert run_once(db, "w")
    db.refresh(job)
    assert job.status == "succeeded" and job.result["doc_number"] == "10/2021/NĐ-CP" and job.result["has_chunks"]
    assert db.scalar(select(SourceDocument.title)) == "Tiêu đề ghi đè"
    assert isinstance(Table([["a"]], 1).markdown(), str)


def _letterhead(*lines: str, cells: list[str]) -> RawDocument:
    table = Table([["BỘ XÂY DỰNG", "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM"], cells], page=1)
    return RawDocument(elements=[table, *(Line(t, 1) for t in lines)])


_CIRCULAR = ("THÔNG TƯ", "Quy định chi tiết một số điều của Nghị định", "số 207/2026/NĐ-CP ngày 15 tháng 6 năm 2026",
             "Căn cứ Luật Xây dựng số 135/2025/QH15;", "Điều 1. Phạm vi điều chỉnh", "Thông tư này quy định chi tiết.")


@pytest.mark.parametrize("cell", ["Số: 32/2026/TT-BXD", "Hà Nội\nSố:  32/2026/TT-BXD", "SỐ 32/2026/TT-BXD"])
def test_number_comes_from_the_letterhead_not_from_a_cited_decree(cell: str) -> None:
    parsed = parse(_letterhead(*_CIRCULAR, cells=[cell, "Hà Nội, ngày 22 tháng 6 năm 2026"]), min_chars=0)
    assert (parsed.doc_type, parsed.doc_number) == ("THONG_TU", "32/2026/TT-BXD")
    assert parsed.title == "Quy định chi tiết một số điều của Nghị định số 207/2026/NĐ-CP ngày 15 tháng 6 năm 2026"
    assert next(c for c in parsed.chunks if c.label == "Điều 1").path[0] == "32/2026/TT-BXD"


@pytest.mark.parametrize("cell", ["Số:      /2026/TT-BXD", "Số: 32/2026/TT-BXD\nSố: 33/2026/TT-BXD"])
def test_missing_or_conflicting_number_is_left_for_the_person(cell: str) -> None:
    raw = _letterhead(*_CIRCULAR, cells=[cell, ""])
    parsed = parse(raw)
    assert parsed.doc_number is None and parsed.doc_type == "THONG_TU"
    typed = parse(raw, {"doc_number": "32/2026/TT-BXD"})
    assert (typed.doc_type, typed.doc_number) == ("THONG_TU", "32/2026/TT-BXD")


@pytest.mark.parametrize(("line", "number"), [
    ("Luật số: 35/2024/QH15", "35/2024/QH15"), ("Số: 49/VBHN-VPQH", "49/VBHN-VPQH"), ("QCVN 07-4:2023/BXD", "QCVN 07-4:2023/BXD"),
    ("TIÊU CHUẨN QUỐC GIA TCVN 4054:2005", "TCVN 4054:2005"), ("Thiết kế theo TCVN 4054:2005", None),
    # Văn bản hợp nhất không in số hiệu của mình: không được mang số của luật gốc.
    ("Luật Đường bộ số 35/2024/QH15 ngày 27 tháng 6 năm 2024 của Quốc hội,", None),
])
def test_number_on_other_kinds_of_cover(line: str, number: str | None) -> None:
    assert parse(RawDocument(elements=[Line(line, 1), Line("Nội dung.", 1)])).doc_number == number
