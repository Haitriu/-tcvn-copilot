"""Đọc mặt cắt ngang từ dãy kích thước trong PDF. Bản vẽ tự sinh, không gọi mạng."""

import importlib.util
from collections.abc import Iterator
from pathlib import Path

import pymupdf
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.geo import SAMPLE_DIR
from app.drawing.parsers.pdf import PdfPlanError
from app.drawing.parsers.pdf_section import read_pdf_section
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

_PATH = Path(__file__).resolve().parents[2] / "docs/drawing/e2e/make_section_sample.py"
_SPEC = importlib.util.spec_from_file_location("make_section_sample", _PATH)
sample = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(sample)


def _read(*pages: dict, page: int | None = None):
    with pymupdf.open() as doc:
        for one in pages:
            sample.draw(doc, **one)
        return read_pdf_section(doc.tobytes(), page).sections


def _half(half) -> tuple:
    return (half.lanes, half.lane_width, half.shoulder_width)


def test_sample_section() -> None:
    (section,) = read_pdf_section((SAMPLE_DIR / "mat_cat_mau_gia.pdf").read_bytes()).sections
    assert section.total_width == 24
    assert _half(section.left) == (2, 3.75, 3) and section.right is None and section.median_width == 1.5
    assert [s.kind for s in section.strips] == ["soil", "shoulder", "lane", "median", "lane", "shoulder", "soil"]
    assert [s.label is None for s in section.strips] == [False] * 4 + [True] * 3  # bên phải suy từ đối xứng
    assert len(section.warnings) == 1 and "lề đất (0.75 + 0.75 m)" in section.warnings[0]


@pytest.mark.parametrize(
    ("factor", "note"), [(1000, ""), (100, ""), (1000, "Don vi: mm"), (100, "Kich thuoc ghi bang cm")]
)
def test_units(factor: int, note: str) -> None:
    parts = [
        (f"2x{width / 2 * factor:.0f}" if "x" in size else f"{width * factor:.0f}", width, name)
        for size, width, name in sample.PARTS
    ]
    (section,) = _read({"parts": parts, "note": note})
    assert section.total_width == 24 and _half(section.left) == (2, 3.75, 3)


def test_different_sides_and_separate_lanes() -> None:
    parts = [
        ("2,50", 2.5, "LE GIA CO"), ("3,50", 3.5, "LAN XE 1"), ("3,50", 3.5, "LAN XE 2"), ("2,00", 2, "DAI PHAN CACH"),
        ("3,50", 3.5, "LAN XE 1"), ("3,50", 3.5, "LAN XE 2"), ("3,50", 3.5, "LAN XE 3"), ("1,00", 1, "LE GIA CO"),
    ]  # fmt: skip
    (section,) = _read({"parts": parts})
    assert _half(section.left) == (2, 3.5, 2.5) and _half(section.right) == (3, 3.5, 1)
    assert section.median_width == 2


def test_no_median_is_split_at_the_middle_only_when_mirrored() -> None:
    parts = [("1.00", 1, "LE GIA CO"), ("2x3.50", 7, "LAN XE"), ("1.00", 1, "LE GIA CO")]
    (section,) = _read({"parts": parts})
    assert _half(section.left) == (1, 3.5, 1) and section.median_width == 0
    (section,) = _read({"parts": [("0.50", 0.5, "LE GIA CO"), *parts[1:]]})
    assert section.left is None and "một chiều" in section.warnings[0]


@pytest.mark.parametrize(
    ("parts", "reason"),
    [
        ([("1.50", 1.5, "LE GIA CO"), ("7.50", 7.5, "PHAN XE CHAY"), ("2.00", 2, "PHAN CACH"), ("7.50", 7.5, ""), ("1.50", 1.5, "")], "không ghi mấy làn"),
        ([("1.50", 1.5, "LE GIA CO"), ("3.50", 3.5, "LAN XE"), ("3.75", 3.75, "LAN XE"), ("2.00", 2, "PHAN CACH"), ("3.75", 3.75, ""), ("3.50", 3.5, ""), ("1.50", 1.5, "")], "rộng khác nhau"),
        ([("1.50", 1.5, ""), ("3.50", 3.5, "LAN XE"), ("2.00", 2, "PHAN CACH"), ("3.50", 3.5, "LAN XE"), ("1.50", 1.5, "")], "không ghi tên các dải rộng 1.5, 1.5 m"),
    ],
)  # fmt: skip
def test_unclear_sections_are_shown_but_not_filled(parts: list, reason: str) -> None:
    (section,) = _read({"parts": parts})
    assert section.left is None and section.right is None and reason in section.warnings[0]


def test_inner_and_unpaved_shoulders_are_not_added_to_the_paved_one() -> None:
    half = [("0.75", 0.75, "LE KHONG GIA CO"), ("2.50", 2.5, "LE GIA CO"), ("2x3.75", 7.5, "LAN XE"), ("1.00", 1, "LE TRONG")]
    (section,) = _read({"parts": [*half, ("1.50", 1.5, "PHAN CACH"), *half[::-1]]})
    assert _half(section.left) == (2, 3.75, 2.5) and section.right is None
    assert any("Lề phía trong (1 + 1 m)" in w for w in section.warnings)
    assert any("lề đất (0.75 + 0.75 m)" in w for w in section.warnings)


def test_one_way_road_is_not_read_as_two_way() -> None:
    parts = [("1.00", 1, "LE GIA CO"), ("3.50", 3.5, "LAN XE"), ("3.50", 3.5, "LAN XE"), ("1.00", 1, "LE GIA CO")]
    (section,) = _read({"parts": parts, "note": "NHANH N1 (DUONG MOT CHIEU)"})
    assert section.left is None and "tổng 2 làn, mỗi làn 3.5 m, lề 1 m" in section.warnings[0]
    (section,) = _read({"parts": parts})
    assert _half(section.left) == (1, 3.5, 1) and "coi là đường hai chiều" in section.warnings[0]


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_sheet_stored_turned_keeps_left_and_right(turn: int) -> None:
    parts = [("2.00", 2, "LE GIA CO"), ("2x3.50", 7, "LAN XE"), ("1.50", 1.5, "PHAN CACH"), ("3x3.50", 10.5, "LAN XE"), ("3.00", 3, "LE GIA CO")]
    with pymupdf.open() as doc, pymupdf.open() as out:
        sample.draw(doc, parts)
        wide, high = doc[0].rect.width, doc[0].rect.height
        page = out.new_page(width=wide if turn == 180 else high, height=high if turn == 180 else wide)
        page.show_pdf_page(page.rect, doc, 0, rotate=turn)
        page.set_rotation(turn)
        (section,) = read_pdf_section(out.tobytes()).sections
    assert _half(section.left) == (2, 3.5, 2) and _half(section.right) == (3, 3.5, 3)


@pytest.mark.parametrize("note", ["Don vi: cao do m, kich thuoc cm", "Kich thuoc va cao do ghi bang m"])
def test_unit_note_is_checked_against_the_widths(note: str) -> None:
    parts = [(f"2x{w * 50:.0f}" if "x" in size else f"{w * 100:.0f}", w, name) for size, w, name in sample.PARTS]
    (section,) = _read({"parts": parts, "note": note})
    assert section.total_width == 24


def test_numbers_that_do_not_sit_to_scale_are_ignored() -> None:
    with pytest.raises(PdfPlanError, match="Không tìm thấy mặt cắt"):
        _read({"squeeze": 1.01})


def test_several_pages_best_first_and_no_repeats() -> None:
    unnamed = [("1.50", 1.5, ""), ("3.50", 3.5, "LAN XE"), ("2.00", 2, "PHAN CACH"), ("3.50", 3.5, "LAN XE"), ("1.50", 1.5, "")]
    sections = _read({"parts": unnamed}, {}, {})
    assert [(s.page, s.left is not None) for s in sections] == [(2, True), (1, False)]
    assert [s.page for s in _read({"parts": unnamed}, {}, page=1)] == [1]


def test_other_drawings_are_refused() -> None:
    for name in ("trac_doc_mau_gia.pdf", "binh_do_mau_gia.pdf"):
        with pytest.raises(PdfPlanError, match="Không tìm thấy mặt cắt"):
            read_pdf_section((SAMPLE_DIR / name).read_bytes())
    with pymupdf.open() as doc:
        doc.new_page()
        with pytest.raises(PdfPlanError, match="không có chữ"):
            read_pdf_section(doc.tobytes())


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "ky-su", "contributor")
    with TestClient(create_app(settings)) as value:
        value.headers.update(login_headers(value, "ky-su"))
        yield value


def test_api(client: TestClient) -> None:
    body = {"name": "MC", "crs": "EPSG:5897", "design_speed_kmh": 60, "road_class": "do_thi", "terrain": "dong_bang"}
    url = f"/drawing/projects/{client.post('/drawing/projects', json=body).json()['id']}/pdf-section"
    data = (SAMPLE_DIR / "mat_cat_mau_gia.pdf").read_bytes()
    sent = client.post(url, files={"file": ("mc.pdf", data, "application/pdf")})
    assert sent.status_code == 200 and sent.json()["sections"][0]["left"]["lanes"] == 2
    assert client.post(url, files={"file": ("mc.pdf", data, "application/pdf")}, params={"page": 2}).status_code == 422
    picture = (SAMPLE_DIR / "ban_quet_gia.jpg").read_bytes()
    refused = client.post(url, files={"file": ("a.jpg", picture, "image/jpeg")})  # bình đồ, không có mặt cắt
    assert refused.status_code == 422 and "nhập" in refused.json()["detail"]


ROAD = [
    ("0.50", 0.5, "LE GIA CO"), ("2x3.50", 7, "LAN XE"), ("2.00", 2, "PHAN CACH"), ("2x3.50", 7, "LAN XE"), ("0.50", 0.5, "LE GIA CO"),
]  # fmt: skip


def _row(page: pymupdf.Page, parts: list, y: float = 396, scale: float = 14.17, shift: tuple[float, float] = (0, 0), total: bool = True) -> None:
    """Hàng số ở `y`, tên dải cao hơn 40 điểm. `shift`: đẩy số ở hai dải ngoài cùng ra ngoài."""
    x = left = 300.0
    for i, (size, width, name) in enumerate(parts):
        middle = x + width * scale / 2 + (-shift[0] if i == 0 else shift[1] if i == len(parts) - 1 else 0)
        page.insert_text((middle - pymupdf.get_text_length(size, fontsize=6) / 2, y), size, fontsize=6)
        page.insert_text((x + width * scale / 2 - pymupdf.get_text_length(name, fontsize=5) / 2, y - 40 - 8 * (i % 2)), name, fontsize=5)
        x += width * scale
    if total:
        page.insert_text(((left + x) / 2 - 8, y + 16), f"{sum(p[1] for p in parts):.2f}", fontsize=6)


def _sections(*rows: dict):
    with pymupdf.open() as doc:
        page = doc.new_page(width=1190, height=842)
        for row in rows:
            _row(page, **row)
        return read_pdf_section(doc.tobytes()).sections


@pytest.mark.parametrize("total", [True, False])
@pytest.mark.parametrize("shift", [(10, 10), (0, 10), (16, 16)])
def test_outer_strip_pushed_aside_is_never_read_as_no_shoulder(shift: tuple[float, float], total: bool) -> None:
    (section,) = _sections({"parts": ROAD, "shift": shift, "total": total})
    assert section.left is None and "thiếu dải ở mép" in section.warnings[0]


def test_total_width_larger_than_the_strips_is_noticed() -> None:
    parts = [("?", 2.5, ""), ("3.50", 3.5, "LAN XE"), ("2.00", 2, "PHAN CACH"), ("3.50", 3.5, "LAN XE"), ("?", 2.5, "")]
    (section,) = _sections({"parts": parts, "scale": 20})
    assert section.left is None and "ghi tổng 14" in section.warnings[0]


@pytest.mark.parametrize("label", ["(2.50)", "B=2.50", "2.50(m)"])
def test_ways_of_writing_a_width(label: str) -> None:
    (section,) = _sections({"parts": [(label, 2.5, "LE GIA CO"), *ROAD[1:4], (label, 2.5, "LE GIA CO")]})
    assert _half(section.left) == (2, 3.5, 2.5)


@pytest.mark.parametrize("label", ["250 cm", "min 2.50", "2.50-3.00"])
def test_width_that_cannot_be_read_stops_the_filling(label: str) -> None:
    (section,) = _sections({"parts": [(label, 2.5, "LE GIA CO"), *ROAD[1:4], (label, 2.5, "LE GIA CO")]})
    assert section.left is None


@pytest.mark.parametrize("apart", [70, 85, 150])
def test_names_are_not_taken_from_the_section_below(apart: float) -> None:
    lanes = [("3.50", 3.5, "LAN XE"), ("3.50", 3.5, "LAN XE")]
    upper = [("2.50", 2.5, "LE GIA CO"), *lanes, ("2.00", 2, "PHAN CACH"), *lanes, ("2.50", 2.5, "LE GIA CO")]
    lower = [("3.00", 3, "LE DAT"), *lanes, ("1.00", 1, "PHAN CACH"), *lanes, ("3.00", 3, "LE DAT")]
    first, second = sorted(_sections({"parts": upper, "scale": 28}, {"parts": lower, "scale": 28, "y": 396 + apart}), key=lambda s: -s.median_width)
    assert _half(first.left) == (2, 3.5, 2.5) and _half(second.left) == (2, 3.5, 0)


@pytest.mark.parametrize("outer", [("2.50 - 3.00", 2.5, ""), ("", 2.5, "LE GIA CO")])
def test_either_a_number_or_a_name_beside_the_row_is_enough(outer: tuple) -> None:
    (section,) = _sections({"parts": [outer, *ROAD[1:4], outer], "total": False})
    assert section.left is None and "thiếu dải ở mép" in section.warnings[0]
