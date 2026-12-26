"""Chữ phông tiếng Việt cũ trong bản vẽ. Bản vẽ mẫu tự đổi phông ngay trong test, không dùng tệp ngoài repo."""

from collections.abc import Callable
from io import StringIO

import ezdxf
import pymupdf
import pytest
from app.drawing.geo import SAMPLE_DIR
from app.drawing.legal import dxf_text, pdf_text
from app.drawing.parsers.pdf import read_pdf_plan
from app.drawing.parsers.pdf_profile import read_pdf_profile
from app.drawing.parsers.pdf_section import read_pdf_section
from app.drawing.viet_fonts import decode, encoding_of, page_text


@pytest.mark.parametrize(
    ("font", "encoding"),
    [
        (".VnArial", "tcvn3"), ("ABCDEF+.VnTime,Bold", "tcvn3"), ("#2EVnArial-Italic", "tcvn3"), ("VnTime", "tcvn3"),
        (".VnArialH", "tcvn3_caps"), (".VnArial NarrowH", "tcvn3_caps"), (".VnTimeH-Bold", "tcvn3_caps"),
        ("vntime.ttf", "tcvn3"), ("VHARIAL.TTF", "tcvn3_caps"), ("VNI-Times", "vni"), ("vni-helve.ttf", "vni"),
        ("Arial", None), ("TimesNewRomanPSMT", None), ("Verdana", None), ("verdana.ttf", None), ("simplex.shx", None), ("", None),
    ],
)  # fmt: skip
def test_encoding_comes_from_the_font_name(font: str, encoding: str | None) -> None:
    assert encoding_of(font) == encoding


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("B×nh ®å tuyÕn", "Bình đồ tuyến"), ("Tr¾c däc, mÆt c¾t ngang", "Trắc dọc, mặt cắt ngang"),
        ("Tû lÖ 1:2000", "Tỷ lệ 1:2000"), ("Cao ®é thiÕt kÕ", "Cao độ thiết kế"), ("NghÞ ®Þnh 15/2021/N§-CP", "Nghị định 15/2021/NĐ-CP"),
        ("®\xad\xeang", "đường"), ("®-êng, n-íc, th-, l-u l-îng, ph-¬ng, -u tiªn", "đường, nước, thư, lưu lượng, phương, ưu tiên"),
        ("mÆt c¾t A-A, a-a, c-c, m-m; TCVN 5729-97; km0-km1; BTCT-M300", "mặt cắt A-A, a-a, c-c, m-m; TCVN 5729-97; km0-km1; BTCT-M300"),
        ("Bình đồ đã là Unicode", "Bình đồ đã là Unicode"),
    ],
)  # fmt: skip
def test_tcvn3(old: str, new: str) -> None:
    assert decode(old, "tcvn3") == new
    assert decode(old, None) == old


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("BÌNH ÑOÀ TUYEÁN", "BÌNH ĐỒ TUYẾN"), ("TRAÉC DOÏC, MAËT CAÉT", "TRẮC DỌC, MẶT CẮT"), ("Tyû leä 1:500", "Tỷ lệ 1:500"),
        ("Cao ñoä thieát keá", "Cao độ thiết kế"), ("ñöôøng, nöôùc, löu löôïng", "đường, nước, lưu lượng"),
        ("Nghò ñònh, kyõ sö, nghæ, lyù, kyø", "Nghị định, kỹ sư, nghỉ, lý, kỳ"), ("laøn xe, leà ñaát", "làn xe, lề đất"),
    ],
)  # fmt: skip
def test_vni(old: str, new: str) -> None:
    assert decode(old, "vni") == new


def test_caps_font_shows_capitals() -> None:
    assert decode("b×nh ®å tcvn 5729-97", "tcvn3_caps") == "BÌNH ĐỒ TCVN 5729-97"


def _refont(name: str, font: str, swap: Callable[[str], str]) -> bytes:
    """Vẽ lại chữ của bản mẫu (chữ không dấu) bằng phông cũ tại đúng chỗ, giữ nguyên nét."""
    with pymupdf.open(SAMPLE_DIR / name) as doc:
        for page in doc:
            spans = [(s, ln["dir"]) for b in page.get_text("dict")["blocks"] for ln in b.get("lines", []) for s in ln["spans"]]
            page.add_redact_annot(page.rect)
            page.apply_redactions(images=0, graphics=0, text=0)
            for s, along in spans:
                page.insert_text(s["origin"], swap(s["text"]), fontsize=s["size"], rotate=90 if along[1] < -0.5 else 0)
        for page in doc:
            for ref in page.get_fonts():
                doc.xref_set_key(ref[0], "BaseFont", "/" + font)
        return doc.tobytes()


def _swap(pairs: dict[str, str]) -> Callable[[str], str]:
    def swap(text: str) -> str:
        for a, b in pairs.items():
            text = text.replace(a, b)
        return text

    return swap


TCVN3 = {"LAN DUNG KHAN CAP": "lµn dõng khÈn cÊp", "LAN XE": "lµn xe", "LE DAT": "lÒ ®Êt", "PHAN CACH": "ph©n c¸ch",
         "BINH DO": "b×nh ®å", "TRAC DOC": "tr¾c däc", "MAT CAT": "mÆt c¾t"}  # fmt: skip
VNI = {"LAN DUNG KHAN CAP": "LAØN DÖØNG KHAÅN CAÁP", "LAN XE": "LAØN XE", "LE DAT": "LEÀ ÑAÁT", "PHAN CACH": "PHAÂN CAÙCH"}


@pytest.mark.parametrize(("font", "pairs"), [(".VnArialH", TCVN3), ("VNI-Helve", VNI)])
def test_section_with_old_fonts(font: str, pairs: dict[str, str]) -> None:
    data = _refont("mat_cat_mau_gia.pdf", font, _swap(pairs))
    (section,) = read_pdf_section(data).sections
    assert (section.left.lanes, section.left.lane_width, section.left.shoulder_width) == (2, 3.75, 3)
    assert section.strips[1].label == "LÀN DỪNG KHẨN CẤP"


def test_plan_page_and_scale_with_old_fonts() -> None:
    data = _refont("bo_ho_so_mau_gia.pdf", ".VnArialH", _swap(TCVN3 | {"TL 1:": "tû lÖ 1:"}))
    plan = read_pdf_plan(data)
    assert plan.page == 3 and plan.scale_denominator == 2000
    with pymupdf.open(stream=data) as doc:
        assert "BÌNH ĐỒ" in page_text(doc[2])
    assert any("BÌNH ĐỒ" in text for text, _ in pdf_text(data))


@pytest.mark.parametrize(("font", "title"), [(".VnTime", "Cao ®é thiÕt kÕ"), ("VNI-Times", "Cao ñoä thieát keá")])
def test_profile_with_old_fonts(font: str, title: str) -> None:
    swap = _swap({"Cao do thiet ke": title, "CAO DO THIET KE": title})
    old, new = read_pdf_profile((SAMPLE_DIR / "trac_doc_mau_gia.pdf").read_bytes()), read_pdf_profile(_refont("trac_doc_mau_gia.pdf", font, swap))
    assert [p.sta for p in new.points] == pytest.approx([p.sta for p in old.points], abs=0.5)


def _dxf(text: str, *, font: str = "txt", mtext: bool = False, encoding: str = "cp1252") -> list[str]:
    doc = ezdxf.new("R2000")
    doc.encoding = encoding
    doc.styles.add("CU", font=font)
    if mtext:
        doc.modelspace().add_mtext(text)
    else:
        doc.modelspace().add_text(text, dxfattribs={"style": "CU"})
    stream = StringIO()
    doc.write(stream)
    data = stream.getvalue().encode(encoding)
    return [text for text, _ in dxf_text(data)]


def test_dxf_text_with_old_fonts() -> None:
    assert _dxf("NghÞ ®Þnh 15/2021/N§-CP", font="vntime.ttf") == ["Nghị định 15/2021/NĐ-CP"]
    assert _dxf("NghÞ ®Þnh", font="arial.ttf") == ["NghÞ ®Þnh"]
    assert _dxf(r"{\f.VnArial|b0|i0;B×nh ®å}", mtext=True) == ["Bình đồ"]


def test_dxf_saved_with_the_vietnamese_code_page() -> None:
    """AutoCAD trên Windows tiếng Việt đọc các byte TCVN3 theo bảng mã 1258, nên chữ đã bị đổi thêm một lần."""
    seen = "®êng cÊp ®Æc biÖt, tr¾c däc, ®Þnh".encode("latin-1").decode("cp1258")
    assert "Þ" not in seen  # chữ đã bị đổi thật
    assert _dxf(seen, font="vntime.ttf", encoding="cp1258") == ["đờng cấp đặc biệt, trắc dọc, định"]
