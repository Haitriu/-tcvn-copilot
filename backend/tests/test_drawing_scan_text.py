"""Đọc trắc dọc và mặt cắt từ bản quét. Bản quét được mô phỏng từ bản vẽ giả, không gọi mạng.

Máy không cài Tesseract vẫn chạy các bài dùng bộ đọc chữ giả: nó trả đúng chữ của bản vẽ gốc, và có thể bị làm sai.
"""

import re
from collections.abc import Callable
from itertools import pairwise

import numpy as np
import pymupdf
import pytest
from app.drawing.geo import SAMPLE_DIR
from app.drawing.parsers import scan_text
from app.drawing.parsers.pdf import PdfPlanError
from app.drawing.parsers.pdf_profile import read_pdf_profile
from app.drawing.parsers.pdf_section import read_pdf_section
from app.drawing.parsers.scan_text import _Seen, _without_dashes, _without_rules
from app.ingest.ocr import available

from tests.test_drawing_pdf_profile import _is_truth, _pdf
from tests.test_drawing_pdf_profile import sample as profile_sample

needs_tesseract = pytest.mark.skipif(not available(), reason="máy chưa cài Tesseract tiếng Việt")
SECTION = (SAMPLE_DIR / "mat_cat_mau_gia.pdf").read_bytes()
# Cọc 800 chỉ cách cọc cuối 3 m nên số in đè lên nhau, người đọc cũng không rõ.
CLEAR = [s for s in profile_sample.stakes() if s != 800]


def _scan(data: bytes, dpi: int = 200, tilt: float = 0.4, noise: float = 6, turns: int = 0, photo: bool = False) -> bytes:
    """In ra rồi quét lại: nghiêng, sáng không đều, có hạt nhiễu, nén JPEG."""
    with pymupdf.open(stream=data) as doc:
        zoom = pymupdf.Matrix(dpi / 72, dpi / 72).prerotate(tilt)
        pix = doc[0].get_pixmap(matrix=zoom, colorspace=pymupdf.csGRAY, alpha=False)
    page = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, : pix.width].astype(float)
    page = page * np.linspace(0.75, 1, pix.width) + np.random.default_rng(7).normal(0, noise, page.shape)
    page = np.ascontiguousarray(np.rot90(np.clip(page, 0, 255).astype(np.uint8), turns))
    height, width = page.shape
    image = pymupdf.Pixmap(pymupdf.csGRAY, width, height, page.tobytes(), False).tobytes("jpeg", jpg_quality=70)
    if photo:
        return image
    with pymupdf.open() as doc:
        sheet = doc.new_page(width=width * 72 / dpi, height=height * 72 / dpi)
        sheet.insert_image(sheet.rect, stream=image)
        return doc.tobytes()


def _reader(monkeypatch: pytest.MonkeyPatch, data: bytes, change: Callable[[str], str] = str) -> None:
    """Thay Tesseract bằng chữ lấy từ chính bản vẽ gốc."""
    with pymupdf.open(stream=data) as doc:
        spans = [
            (span["text"].strip(), span["bbox"], line["dir"])
            for block in doc[0].get_text("dict")["blocks"] for line in block.get("lines", []) for span in line["spans"]
        ]  # fmt: skip
        width, height = doc[0].rect.width, doc[0].rect.height

    def read(image: np.ndarray, language: str, layout: str = "11", *settings: str) -> list[_Seen]:
        if layout == "6":
            return []
        lying = language == "eng"  # ảnh đã xoay để số viết dọc nằm ngang
        zoom = image.shape[1] / (height if lying else width)
        seen = []
        for n, (text, (a, b, c, d), way) in enumerate(spans):
            if text and lying == (abs(way[1]) > 0.5):
                # Khung của MuPDF tính cả phần trống trên dưới chữ, khung của Tesseract thì ôm sát.
                x0, y0, x1, y1 = (height - d, a, height - b, c) if lying else (a, b, c, d)
                gap = 0.2 * (y1 - y0)
                box = tuple(v * zoom for v in (x0, y0 + gap, x1, y1 - gap))
                seen.append(_Seen(change(text), box, 95, (n, 1, 1)))
        return seen

    monkeypatch.setattr(scan_text, "_tesseract", read)
    monkeypatch.setattr(scan_text, "available", lambda: True)


@pytest.fixture(scope="module")
def drawing() -> bytes:
    return _pdf({"stakes": CLEAR})


def _is_profile(result) -> None:
    result.stakes.append(result.stakes[-1])  # bỏ cọc 800 nên ít hơn một cọc
    _is_truth(result)


def test_scanned_profile(monkeypatch: pytest.MonkeyPatch, drawing: bytes) -> None:
    _reader(monkeypatch, drawing)
    result = read_pdf_profile(_scan(drawing, tilt=0))
    _is_profile(result)
    assert result.pages == [1]
    assert len(result.warnings) == 1 and "bản quét có thể sai" in result.warnings[0]


def test_scanned_section(monkeypatch: pytest.MonkeyPatch) -> None:
    _reader(monkeypatch, SECTION)
    (section,) = read_pdf_section(_scan(SECTION, tilt=0)).sections
    assert (section.left.lanes, section.left.lane_width, section.left.shoulder_width) == (2, 3.75, 3)
    assert section.total_width == 24 and "bản quét có thể sai" in section.warnings[0]


@pytest.mark.parametrize("change", [lambda t: "?" if t == "0.75" else t, lambda t: "24.80" if t == "24.00" else t])
def test_section_is_not_filled_unless_the_total_agrees(monkeypatch: pytest.MonkeyPatch, change: Callable) -> None:
    _reader(monkeypatch, SECTION, change)
    (section,) = read_pdf_section(_scan(SECTION, tilt=0)).sections
    assert section.left is None and section.median_width is None
    assert "tổng bề rộng" in section.warnings[1]


def _first(old: str, new: str) -> Callable[[str], str]:
    return lambda text: new if text == old else text


STEPS = [f"{b - a:.2f}" for a, b in pairwise(CLEAR)]
ODD_STEP = next(s for s in STEPS if STEPS.count(s) == 1)
NEAR_END = f"{profile_sample.elevation(CLEAR[-2]):.2f}"
DESIGN = f"{profile_sample.elevation(CLEAR[20]):.2f}"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_first(DESIGN, "#"), "không đọc rõ"),
        (_first(DESIGN, "4" + DESIGN), "lệch hẳn"),
        (_first(NEAR_END, f"{float(NEAR_END) + 0.3:.2f}"), "Đoạn dốc|lệch hẳn"),
        (_first(ODD_STEP, f"{float(ODD_STEP) + 3:.2f}"), "khoảng cách lẻ|không khớp"),
    ],
)
def test_misread_profile_numbers_are_refused(
    monkeypatch: pytest.MonkeyPatch, drawing: bytes, change: Callable, reason: str
) -> None:
    _reader(monkeypatch, drawing, change)
    with pytest.raises(PdfPlanError, match=reason) as caught:
        read_pdf_profile(_scan(drawing, tilt=0))
    # Bảng trả lại để sửa có đủ cọc; số không đọc rõ là ô trống chứ không phải số đoán.
    stakes = caught.value.stakes
    assert [s for s, _ in stakes] == [pytest.approx(s) for s in CLEAR]
    assert [i for i, (_, z) in enumerate(stakes) if z is None] == ([20] if "đọc rõ" in reason else [])


def test_step_and_running_total_must_agree(monkeypatch: pytest.MonkeyPatch, drawing: bytes) -> None:
    # Một số cộng dồn không đọc được nên phải cộng khoảng lẻ; một khoảng lẻ sai làm mọi số sau đó lệch.
    lost, wrong = f"{CLEAR[5]:.2f}", _first(ODD_STEP, f"{float(ODD_STEP) + 3:.2f}")
    _reader(monkeypatch, drawing, lambda t: "xx" if t == lost else t)
    result = read_pdf_profile(_scan(drawing, tilt=0))
    assert result.source == "step" and len(result.warnings) == 1 and "kiểm chéo" not in result.warnings[0]
    _reader(monkeypatch, drawing, lambda t: "xx" if t == lost else wrong(t))
    with pytest.raises(PdfPlanError, match="cộng dồn không khớp"):
        read_pdf_profile(_scan(drawing, tilt=0))


def test_no_second_row_to_check_against_is_said(monkeypatch: pytest.MonkeyPatch) -> None:
    drawing = _pdf({"stakes": CLEAR, "rows": ("design", "step")})
    _reader(monkeypatch, drawing)
    assert "kiểm chéo" in read_pdf_profile(_scan(drawing, tilt=0)).warnings[0]


def test_without_tesseract_and_many_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scan_text, "available", lambda: False)
    scan = _scan(SECTION, dpi=60)
    for read in (read_pdf_profile, read_pdf_section):
        with pytest.raises(PdfPlanError, match="chưa cài bộ đọc chữ"):
            read(scan)
    with pymupdf.open(stream=scan) as doc, pymupdf.open(stream=scan) as other:
        doc.insert_pdf(other)
        both = doc.tobytes()
    with pytest.raises(PdfPlanError, match="chọn đúng trang"):
        read_pdf_section(both)
    with pytest.raises(PdfPlanError, match="chưa cài bộ đọc chữ"):
        read_pdf_section(both, 2)


def test_rules_are_removed_but_figures_stay() -> None:
    image = np.full((200, 600), 255, np.uint8)
    image[100:103, 20:580] = 60  # đường kẻ
    image[60:86, 300:304] = 0  # nét số 1
    image[130:170, 400:560] = 0  # mảng đen dày
    clean = _without_rules(image)
    assert (clean[100:103] == 255).all() and (clean[60:86, 300:304] == 0).all() and (clean[132:168, 402:558] == 0).all()
    crop = np.full((70, 140), 255, np.uint8)
    crop[15:40, 40:56] = 0
    crop[55:58, 5:25] = 0
    clean, box = _without_dashes(crop)
    assert box == (40, 15, 56, 40) and (clean[55:58] == 255).all()


@needs_tesseract
@pytest.mark.parametrize("scan", [{"dpi": 150, "tilt": 1.2}, {"dpi": 300, "tilt": -2}, {"turns": 1}, {"photo": True}])
def test_real_reading_of_a_profile(drawing: bytes, scan: dict) -> None:
    result = read_pdf_profile(_scan(drawing, **scan))
    _is_profile(result)
    assert [p.label_radius_m for p in result.points] == [None, 3200, 2400, None]


@needs_tesseract
@pytest.mark.parametrize("scan", [{}, {"dpi": 150, "tilt": -1.5}, {"photo": True}])
def test_real_reading_of_a_section(scan: dict) -> None:
    (section,) = read_pdf_section(_scan(SECTION, **scan)).sections
    assert section.total_width == 24 and section.left.lanes == 2 and section.median_width == 1.5
    assert re.search("bản quét", section.warnings[0])


def test_two_readings_that_differ_are_not_trusted(monkeypatch: pytest.MonkeyPatch) -> None:
    image = np.full((100, 300), 255, np.uint8)
    image[30:60, 50:120] = 0
    once = [_Seen("7.45", (50, 30, 120, 60), 82, (1, 1, 1))]

    def reread(text: str, sure: float, third: str = "") -> str:
        monkeypatch.setattr(
            scan_text, "_tesseract",
            lambda _image, _language, layout, *_: [_Seen(text if layout == "6" else third, (45, 50, 110, 75), sure, (1, 1, 1))],
        )  # fmt: skip
        return scan_text._again(image, once, lambda w: True)[0].text

    assert reread("7.15", 95) == "?" and reread("7.15", 95, "7.15") == "7.15" and reread("7.15", 95, "7.45") == "7.45"
    assert reread("7,45", 95) == "7,45" and reread("7.45", 60) == "7.45"


def test_unread_level_with_only_partial_distances_keeps_the_chainages(monkeypatch: pytest.MonkeyPatch) -> None:
    drawing = _pdf({"stakes": CLEAR, "rows": ("design", "step")})
    _reader(monkeypatch, drawing, _first(DESIGN, "#"))
    with pytest.raises(PdfPlanError, match="không đọc rõ") as caught:
        read_pdf_profile(_scan(drawing, tilt=0))
    stakes = caught.value.stakes
    assert [s for s, _ in stakes] == [pytest.approx(s, abs=0.02) for s in CLEAR]
    assert [i for i, (_, z) in enumerate(stakes) if z is None] == [20]


def _figure(*marks: tuple[int, int, int, int]) -> np.ndarray:
    """Ảnh trắng có một "chữ số" đen cao 20 điểm ở cột 60 và các nét (x0, y0, x1, y1)."""
    image = np.full((60, 120), 255, np.uint8)
    for x0, y0, x1, y1 in ((60, 20, 72, 40), *marks):
        image[y0:y1, x0:x1] = 0
    return image


@pytest.mark.parametrize(
    ("marks", "read", "expected"),
    [
        ([(51, 31, 57, 33)], "2.00", "-2.00"),  # nét ngắn sát chữ số: dấu trừ bị bỏ sót
        ([(51, 31, 57, 33)], "-2.00", "-2.00"),
        ([], "2.00", "2.00"),
        ([], "-2.00", "2.00"),  # đọc ra dấu mà trên ảnh không có nét nào
        ([(30, 31, 57, 33)], "2.00", "2.00"),  # mẩu vạch bảng, dài hơn dấu trừ
        ([(51, 21, 57, 23)], "2.00", "2.00"),  # nét ở ngang đầu chữ số
        ([(51, 31, 57, 33)], "C12", "C12"),
    ],
)
def test_minus_sign_is_looked_for_on_the_image(marks: list, read: str, expected: str) -> None:
    seen = _Seen(read, (60, 20, 100, 40), 96, (1, 1, 1))
    assert scan_text._signed(_figure(*marks), seen).text == expected


@pytest.mark.skipif(not available(), reason="máy không có Tesseract")
def test_real_reading_of_levels_below_zero() -> None:
    keep = profile_sample.VERTICES[:]
    try:
        profile_sample.VERTICES[:] = [(s, z - 6.9, c) for s, z, c in keep]  # thấp hơn nữa thì đường đỏ đè lên bảng số
        data = _scan(_pdf({}), dpi=200)
        try:
            read = read_pdf_profile(data).stakes
        except PdfPlanError as refused:  # vài chữ số mờ thì để trống cho người dùng điền
            read = refused.stakes
        sure = [(sta, z) for sta, z in read if sta is not None and z is not None]
        assert len(sure) >= 44 and sum(z < 0 for _, z in sure) >= 15
        assert all(z == round(profile_sample.elevation(sta), 2) for sta, z in sure)
    finally:
        profile_sample.VERTICES[:] = keep
