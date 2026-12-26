"""Đọc trắc dọc từ bảng số trong PDF. Bản vẽ tự sinh, đáp án ghi trong make_profile_sample.py. Không gọi mạng."""

import importlib.util
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.geo import SAMPLE_DIR
from app.drawing.parsers.grade_fit import _bend, fit_grade
from app.drawing.parsers.pdf import PdfPlanError
from app.drawing.parsers.pdf_profile import _row_titles, read_pdf_profile
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

_PATH = Path(__file__).resolve().parents[2] / "docs/drawing/e2e/make_profile_sample.py"
_SPEC = importlib.util.spec_from_file_location("make_profile_sample", _PATH)
sample = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(sample)
STAKES = sample.stakes()


def _pdf(*sheets: dict, edit: Callable[[pymupdf.Document], None] | None = None) -> bytes:
    with pymupdf.open() as doc:
        for sheet in sheets:
            sample.draw(doc, **{"stakes": STAKES, **sheet})
        if edit:
            edit(doc)
        return doc.tobytes()


def _is_truth(result, *, length: float = 1.5, elev: float = 0.02) -> None:
    assert result.length_m == pytest.approx(803.17)
    assert len(result.stakes) == len(STAKES)
    assert len(result.points) == 4
    for got, (sta, z, curve) in zip(result.points, sample.VERTICES, strict=True):
        assert got.sta == pytest.approx(sta, abs=0.3)
        assert got.elev == pytest.approx(z, abs=elev)
        assert (got.curve_length or 0) == pytest.approx(curve, abs=length)


def test_sample_sheet() -> None:
    result = read_pdf_profile((SAMPLE_DIR / "trac_doc_mau_gia.pdf").read_bytes())
    _is_truth(result)
    assert result.source == "total" and result.pages == [1] and result.max_deviation_m <= 0.006
    assert [p.label_radius_m for p in result.points] == [None, 3200, 2400, None]
    assert [p.radius_m and round(p.radius_m, -2) for p in result.points] == [None, 3200, 2400, None]
    assert result.warnings == []


@pytest.mark.parametrize(
    ("sheet", "source", "start"),
    [
        ({"rows": ("name", "step", "design")}, "step", None),
        ({"rows": ("design", "chainage", "step"), "offset": 12_340.0}, "chainage", 12_340.0),
        ({"comma": True, "decimals": 3}, "total", 0),
    ],
)
def test_other_table_layouts(sheet: dict, source: str, start: float | None) -> None:
    result = read_pdf_profile(_pdf(sheet))
    _is_truth(result)
    assert (result.source, result.start_chainage) == (source, start)


def test_sheets_are_joined_by_chainage() -> None:
    rows = ("design", "total")
    first, second = [s for s in STAKES if s <= 400], [s for s in STAKES if s >= 400]
    result = read_pdf_profile(_pdf({"stakes": second, "rows": rows}, {"stakes": first, "rows": rows}))
    _is_truth(result)
    assert result.pages == [1, 2]
    one = read_pdf_profile(_pdf({"stakes": second, "rows": rows}, {"stakes": first, "rows": rows}), page=2)
    assert one.length_m == 400
    with pytest.raises(PdfPlanError, match="thiếu đoạn"):
        read_pdf_profile(_pdf({"stakes": first, "rows": rows}, {"stakes": [s for s in STAKES if s > 560], "rows": rows}))
    with pytest.raises(PdfPlanError, match="khoảng cách lẻ"):
        read_pdf_profile(_pdf({"stakes": first, "rows": ("design", "step")}, {"stakes": second, "rows": rows}))


def _swap(old: str, new: str) -> Callable[[pymupdf.Document], None]:
    """Thay một số trên bản vẽ, giữ nguyên chỗ và chiều chữ."""

    def edit(doc: pymupdf.Document) -> None:
        page = doc[0]
        box = page.search_for(old)[0]
        page.add_redact_annot(box)
        page.apply_redactions()
        if new:
            page.insert_text((box.x1 - 1.5, box.y1), new, fontsize=7, rotate=90)

    return edit


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("540.00", "450.00", "không tăng dần"),
        ("620.00", "", "không ghép được lý trình"),
        ("11.55", "14.55", r"14\.55 m ở cọc thứ 34 .*đáng lẽ khoảng 11\.55 m"),
        ("5.00", "", "thiếu số ở đầu hoặc cuối"),
    ],
)
def test_a_wrong_or_missing_number_is_never_accepted(old: str, new: str, reason: str) -> None:
    rows = ("design", "total")
    with pytest.raises(PdfPlanError, match=reason):
        read_pdf_profile(_pdf({"rows": rows}, edit=_swap(old, new)))


def _blank(*stations: float) -> Callable[[pymupdf.Document], None]:
    """Xóa cao độ thiết kế của các cọc, giữ dòng cộng dồn."""

    def edit(doc: pymupdf.Document) -> None:
        page = doc[0]
        design = page.search_for("Cao do thiet ke")[0]
        for sta in stations:
            at = min(page.search_for(f"{sta:.2f}"), key=lambda b: b.width)
            page.add_redact_annot((at.x0 - 1, design.y0 - 12, at.x1 + 1, design.y1 + 12))
        page.apply_redactions(graphics=0)

    return edit


def test_blank_design_cells_are_not_bridged_over() -> None:
    rows = ("design", "total")
    with pytest.raises(PdfPlanError, match="3 cọc liền nhau từ lý trình 440.00 đến 512.30 m"):
        read_pdf_profile(_pdf({"rows": rows}, edit=_blank(460, 480, 500)))
    result = read_pdf_profile(_pdf({"rows": rows}, edit=_blank(620)))
    assert any("một cọc từ lý trình 600.00 đến 640.00 m" in w for w in result.warnings)


def test_cross_section_sheets_do_not_stop_the_search() -> None:
    def cross(doc: pymupdf.Document) -> None:
        sample.draw(doc, stakes=STAKES[:6], rows=("design", "step"))
        page = doc[1]
        for word in ("TRAC DOC", "Trac doc"):
            for box in page.search_for(word):
                page.add_redact_annot(box)
        page.apply_redactions()
        page.insert_text((40, 30), "TRAC NGANG CHI TIET")

    result = read_pdf_profile(_pdf({}, edit=cross))
    _is_truth(result)
    assert result.pages == [1] and result.warnings == []

    def broken(doc: pymupdf.Document) -> None:
        sample.draw(doc, stakes=STAKES[:2])

    result = read_pdf_profile(_pdf({}, edit=broken))
    _is_truth(result)
    assert any("Đã bỏ qua một trang" in w and "Trang 2" in w for w in result.warnings)


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_sheet_stored_turned(turn: int) -> None:
    with pymupdf.open(stream=_pdf({})) as doc, pymupdf.open() as out:
        wide, high = doc[0].rect.width, doc[0].rect.height
        page = out.new_page(width=wide if turn == 180 else high, height=high if turn == 180 else wide)
        page.show_pdf_page(page.rect, doc, 0, rotate=turn)
        page.set_rotation(turn)
        _is_truth(read_pdf_profile(out.tobytes()))


def test_radius_with_a_thousands_dot() -> None:
    def dotted(doc: pymupdf.Document) -> None:
        page = doc[0]
        boxes = [(page.search_for(old)[0], new) for old, new in (("R=3200", "R=3.200"), ("R=2400", "R=2.400"))]
        for box, _ in boxes:
            page.add_redact_annot(box)
        page.apply_redactions()
        for box, new in boxes:
            page.insert_text((box.x0, box.y1 - 2), new, fontsize=8)

    result = read_pdf_profile(_pdf({}, edit=dotted))
    assert [p.label_radius_m for p in result.points] == [None, 3200, 2400, None] and result.warnings == []


def test_existing_road_level_is_not_the_design() -> None:
    kinds = [kind for kind, _ in _row_titles([("Cao độ tim đường cũ", (0, 0, 80, 8)), ("Cao độ tim đường", (0, 20, 80, 28))])]
    assert sorted(kinds) == ["design", "other"]


def test_chainage_that_disagrees_with_the_drawing_scale() -> None:
    with pytest.raises(PdfPlanError, match="không khớp vị trí"):
        read_pdf_profile(_pdf({"rows": ("design", "total"), "broken_from": 400}))


def test_label_that_disagrees_is_reported() -> None:
    result = read_pdf_profile(_pdf({"radii": (3200, 5000)}))
    assert any("bán kính suy từ cao độ là 239" in w and "R=5000" in w for w in result.warnings)


def test_coarse_numbers_are_flagged_not_trusted() -> None:
    result = read_pdf_profile(_pdf({"decimals": 1}))
    assert any("chỉ ghi 1 số lẻ" in w for w in result.warnings)


def test_files_without_a_profile_table() -> None:
    with pytest.raises(PdfPlanError, match="Không tìm thấy dòng"):
        read_pdf_profile((SAMPLE_DIR / "binh_do_mau_gia.pdf").read_bytes())
    with pymupdf.open() as doc:
        doc.new_page()
        with pytest.raises(PdfPlanError, match="không có chữ"):
            read_pdf_profile(doc.tobytes())


def test_accented_and_wrapped_row_titles() -> None:
    lines = [
        ("CAO ĐỘ", (10, 110, 60, 118)), ("THIẾT KẾ (m)", (10, 100, 70, 108)), ("Cao độ tự nhiên", (10, 70, 80, 78)),
        ("Cự ly lẻ", (10, 50, 50, 58)), ("Cự ly cộng dồn", (10, 30, 70, 38)), ("Lý trình", (10, 10, 50, 18)),
    ]  # fmt: skip
    kinds = sorted(kind for kind, _ in _row_titles(lines))
    assert kinds == ["chainage", "design", "other", "step", "total"]


@pytest.mark.parametrize("spacing", [20, 25])
def test_fit_finds_the_fewest_vertices(spacing: int) -> None:
    true = [(150, 60, 0.04), (300, 120, -0.08), (450, 60, 0.04)]  # cầu vượt
    sta = np.arange(0, 601, spacing, dtype=float)
    elev = 5 + sum(change * _bend(sta, at, length) for at, length, change in true)
    line = fit_grade(sta, elev.round(2), 0.012)
    assert [(round(v.sta), pytest.approx(v.curve_length, abs=1.5)) for v in line.vertices[1:-1]] == [
        (at, length) for at, length, _ in true
    ]
    assert fit_grade(sta, elev + np.random.default_rng(1).normal(0, 0.5, len(sta)), 0.012) is None


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "ky-su", "contributor")
    with TestClient(create_app(settings)) as value:
        value.headers.update(login_headers(value, "ky-su"))
        yield value


def test_api_proposes_without_saving(client: TestClient) -> None:
    body = {"name": "TD", "crs": "EPSG:5897", "design_speed_kmh": 60, "road_class": "do_thi", "terrain": "dong_bang"}
    project = client.post("/drawing/projects", json=body).json()["id"]
    url = f"/drawing/projects/{project}/pdf-profile"
    data = (SAMPLE_DIR / "trac_doc_mau_gia.pdf").read_bytes()
    sent = client.post(url, files={"file": ("td.pdf", data, "application/pdf")})
    assert sent.status_code == 200 and len(sent.json()["points"]) == 4
    picture = (SAMPLE_DIR / "ban_quet_gia.jpg").read_bytes()
    refused = client.post(url, files={"file": ("a.jpg", picture, "image/jpeg")})  # bình đồ, không có bảng trắc dọc
    assert refused.status_code == 422 and "nhập" in refused.json()["detail"]
    assert client.post(url, files={"file": ("td.pdf", data, "application/pdf")}, params={"page": 3}).status_code == 422
