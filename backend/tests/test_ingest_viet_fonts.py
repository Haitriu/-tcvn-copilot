"""Hồ sơ Word, PDF gõ bằng phông tiếng Việt cũ. Tệp mẫu tự tạo ngay trong test."""

from pathlib import Path

import docx
import pymupdf
import pytest
from app.drawing.viet_fonts import decode
from app.ingest.extract import Line, Table, extract
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


def _lines(path: Path) -> list[str]:
    return [e.text for e in extract(path).elements if isinstance(e, Line)]


def _save(document, tmp_path: Path) -> Path:
    document.save(str(tmp_path / "a.docx"))
    return tmp_path / "a.docx"


def _rename_font(doc: pymupdf.Document, page: pymupdf.Page, name: str) -> None:
    """Đặt tên phông cũ kèm bề rộng từng ký tự, như tệp do Word in ra."""
    box = doc.get_new_xref()
    doc.update_object(box, f"<</Type/FontDescriptor/FontName/{name}/Flags 32/FontBBox[-200 -250 1100 950]/Ascent 900"
                           "/Descent -210/CapHeight 700/ItalicAngle 0/StemV 80>>")  # fmt: skip
    widths = " ".join(str(round(1000 * pymupdf.get_text_length(chr(c), fontsize=1))) for c in range(32, 256))
    for ref in page.get_fonts():
        for key, value in (("BaseFont", f"/{name}"), ("FirstChar", "32"), ("LastChar", "255"),
                           ("Widths", f"[{widths}]"), ("FontDescriptor", f"{box} 0 R")):  # fmt: skip
            doc.xref_set_key(ref[0], key, value)


def _font(target, name: str) -> None:
    target.font.name = name


def test_word_run_font_and_mixed_fonts(tmp_path: Path) -> None:
    d = docx.Document()
    p = d.add_paragraph()
    _font(p.add_run("VËn tèc thiÕt kÕ 80 km/h, ®­êng cÊp III; "), ".VnTime")
    _font(p.add_run("đã sửa bằng phông mới, NghÞ"), "Times New Roman")
    _font(d.add_paragraph().add_run("thuyÕt minh"), ".VnTimeH")
    assert _lines(_save(d, tmp_path)) == ["Vận tốc thiết kế 80 km/h, đường cấp III; đã sửa bằng phông mới, NghÞ", "THUYẾT MINH"]


def test_word_font_from_styles(tmp_path: Path) -> None:
    d = docx.Document()
    _font(d.styles["Normal"], ".VnTime")
    d.add_paragraph("B¸n kÝnh ®­êng cong")
    d.styles.add_style("Con", 1).base_style = d.styles["Normal"]
    d.add_paragraph("chiÒu réng lµn", style="Con")
    _font(d.styles.add_style("Moi", 2), "Arial")
    d.add_paragraph().add_run("30°, m²·K", style="Moi")
    table = d.add_table(1, 2)
    table.cell(0, 0).text, table.cell(0, 1).text = "§é dèc", "4 %"
    raw = extract(_save(d, tmp_path)).elements
    assert [e.text for e in raw if isinstance(e, Line)] == ["Bán kính đường cong", "chiều rộng làn", "30°, m²·K"]
    assert [e.rows for e in raw if isinstance(e, Table)] == [[["Độ dốc", "4 %"]]]


def test_word_theme_font_wins_over_the_old_name(tmp_path: Path) -> None:
    d = docx.Document()
    _font(d.add_paragraph().add_run("cò"), ".VnTime")
    run = d.add_paragraph().add_run("cò")
    _font(run, ".VnTime")
    run._r.rPr.find(qn("w:rFonts")).set(qn("w:hAnsiTheme"), "minorHAnsi")
    assert _lines(_save(d, tmp_path)) == ["cũ", "cò"]


def test_word_vni_split_between_runs_and_soft_hyphen(tmp_path: Path) -> None:
    d = docx.Document()
    p = d.add_paragraph()
    for part in ("Toác ño", "ä thieá", "t keá"):
        _font(p.add_run(part), "VNI-Times")
    run = d.add_paragraph().add_run("n")
    _font(run, ".VnTime")
    run._r.append(OxmlElement("w:softHyphen"))
    rest = OxmlElement("w:t")
    rest.text = "íc, c-u, 5729-97"
    run._r.append(rest)
    # Trong Word dấu gạch là gạch thật, không phải chữ ư bị mất.
    assert _lines(_save(d, tmp_path)) == ["Tốc độ thiết kế", "nước, c-u, 5729-97"]


def test_word_without_old_fonts_is_untouched(tmp_path: Path) -> None:
    d = docx.Document()
    d.add_paragraph("Diện tích 5 m², ®, § 3")
    assert _lines(_save(d, tmp_path)) == ["Diện tích 5 m², ®, § 3"]


@pytest.mark.parametrize(
    ("font", "old"),
    [
        (".VnTime", ["VËn tèc thiÕt kÕ cña ®­êng lµ 80 km/h", "B¸n kÝnh nhá nhÊt 250 m theo TCVN 5729-97"]),
        ("VNI-Times", ["Vaän toác thieát keá cuûa ñöôøng laø 80 km/h", "Baùn kính nhoû nhaát 250 m theo TCVN 5729-97"]),
    ],
)
def test_pdf_with_old_fonts(tmp_path: Path, font: str, old: list[str]) -> None:
    with pymupdf.open() as doc:
        page = doc.new_page()
        for i, text in enumerate(old):
            page.insert_text((72, 100 + 30 * i), text)
        _rename_font(doc, page, font)
        doc.save(str(tmp_path / "a.pdf"))
    assert _lines(tmp_path / "a.pdf") == [
        "Vận tốc thiết kế của đường là 80 km/h", "Bán kính nhỏ nhất 250 m theo TCVN 5729-97",
    ]


def test_real_hyphen_is_kept_when_the_source_is_exact() -> None:
    assert decode("n-íc", "tcvn3", lost_u=False) == "n-íc".translate({0xED: "ớ"})
