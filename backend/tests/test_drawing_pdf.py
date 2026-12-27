"""Bộ đọc bình đồ PDF vector: PDF tự sinh bằng pymupdf, không dùng tệp ngoài repo."""

import itertools
from collections.abc import Iterator
from math import cos, radians, sin, tan
from time import perf_counter

import numpy as np
import pymupdf
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.geo import SAMPLE_DIR
from app.drawing.models import Project
from app.drawing.parsers import pdf
from app.drawing.parsers.pdf import PdfPlanError, _chains, _Item, draft_infra, read_pdf_plan
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

SCALE = 1000
K = SCALE * 25.4 / 72 / 1000  # mét trên một point, tính độc lập với mã nguồn
LINE_M, RADIUS_M, SWEEP_DEG = 200.0, 300.0, 30.0
ARC_M = RADIUS_M * radians(SWEEP_DEG)
START = (100.0, 700.0)  # hệ pymupdf: y hướng xuống
PROJECT = Project(
    name="Thử PDF", crs="EPSG:9207", design_speed_kmh=80, road_class="cap_iii", terrain="dong_bang"
)


def _arc_point(theta: float) -> tuple[float, float]:
    """Cung rẽ phải (trên giấy y lên) bắt đầu ở cuối đoạn thẳng, tiếp tuyến hướng Đông."""
    r = RADIUS_M / K
    x0 = START[0] + LINE_M / K
    return x0 + r * sin(theta), START[1] + r - r * cos(theta)


def _draw_alignment(shape: pymupdf.Shape, *, reverse: bool) -> None:
    end_line = (START[0] + LINE_M / K, START[1])
    pieces: list[tuple] = [("l", START, end_line)]
    steps = 3  # mỗi Bézier 10 độ, như CAD xuất PDF
    r = RADIUS_M / K
    for i in range(steps):
        a, b = radians(SWEEP_DEG) * i / steps, radians(SWEEP_DEG) * (i + 1) / steps
        h = 4 / 3 * tan((b - a) / 4) * r
        p0, p3 = _arc_point(a), _arc_point(b)
        p1 = (p0[0] + h * cos(a), p0[1] + h * sin(a))
        p2 = (p3[0] - h * cos(b), p3[1] - h * sin(b))
        pieces.append(("c", p0, p1, p2, p3))
    if reverse:  # vẽ ngược chiều lý trình để thử tự đảo theo nhãn
        pieces = [(p[0], *reversed(p[1:])) for p in reversed(pieces)]
    for piece in pieces:
        if piece[0] == "l":
            shape.draw_line(*piece[1:])
        else:
            shape.draw_bezier(*piece[1:])


def make_plan_pdf(
    *,
    scale_text: str | None = "TỈ LỆ 1:1000",
    ocg: str | None = "TIM_TUYEN",
    reverse: bool = True,
    label_radius: float = 300,
    noise: bool = True,
) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=1190, height=842)
    xref = doc.add_ocg(ocg, on=True) if ocg else 0
    shape = page.new_shape()
    _draw_alignment(shape, reverse=reverse)
    shape.finish(color=(1, 0, 0), width=0.7, closePath=False, oc=xref)
    shape.commit()
    if noise:
        other = doc.add_ocg("DUONG_DONG_MUC", on=True)
        shape = page.new_shape()
        shape.draw_line((40, 80), (1150, 120))  # nét nhiễu dài hơn tim tuyến
        shape.draw_bezier((40, 300), (300, 200), (600, 420), (1150, 300))
        shape.finish(color=(0, 0, 0), width=0.25, closePath=False, oc=other)
        shape.commit()
        shape = page.new_shape()
        shape.draw_rect(pymupdf.Rect(20, 20, 1170, 822))  # khung tên
        shape.finish(color=(0, 0, 0), width=1)
        shape.commit()
    page.insert_htmlbox(
        pymupdf.Rect(START[0] + 100 / K - 30, START[1] - 30, START[0] + 100 / K + 60, START[1] - 8),
        "Km 0+100",
    )
    page.insert_htmlbox(pymupdf.Rect(START[0] - 30, START[1] - 30, START[0] + 60, START[1] - 8), "Km 0+000")
    mid = _arc_point(radians(SWEEP_DEG / 2))
    page.insert_htmlbox(
        pymupdf.Rect(mid[0] + 10, mid[1] - 40, mid[0] + 90, mid[1] - 18), f"R={label_radius:g}"
    )
    if scale_text:
        page.insert_htmlbox(pymupdf.Rect(900, 760, 1150, 790), scale_text)
    page.insert_htmlbox(pymupdf.Rect(40, 760, 400, 790), "Mái taluy 1:1.5 - ngày 1/12")
    return doc.tobytes()


def test_reads_centerline_layer_with_scale_length_radius_and_labels() -> None:
    result = read_pdf_plan(make_plan_pdf())
    assert result.status == "ok"
    assert result.confirmed is False
    assert (result.scale_denominator, result.scale_source) == (1000, "text")
    main = result.candidates[0]
    assert main.selection == "layer" and main.layer == "TIM_TUYEN"
    # Nét nhiễu ở lớp khác và khung tên bị loại.
    assert len(result.candidates) == 1
    assert main.reversed is True
    assert [e.type for e in main.elements] == ["line", "arc"]
    line, arc = main.elements
    assert line.length_m == pytest.approx(LINE_M, rel=0.005)
    assert arc.length_m == pytest.approx(ARC_M, rel=0.005)
    assert main.length_m == pytest.approx(LINE_M + ARC_M, rel=0.005)
    assert arc.radius_m == pytest.approx(RADIUS_M, rel=0.01)
    assert arc.dir == "right"
    assert arc.label_radius_m == 300
    assert abs(arc.radius_deviation_pct) < 1
    assert main.points_local_m[0] == (0.0, 0.0)
    stations = sorted((lb for lb in result.labels if lb.kind == "station"), key=lambda lb: lb.value)
    assert [lb.value for lb in stations] == [0, 100]
    assert stations[1].along_m == pytest.approx(100, abs=15)
    # "1:1.5" (mái taluy) và "1/12" (ngày) không bị hiểu là tỉ lệ.
    assert {lb.value for lb in result.labels if lb.kind == "scale"} == {1000}
    assert not any("lệch" in w and "Cung" in w for w in result.warnings)


def test_radius_label_mismatch_is_reported() -> None:
    result = read_pdf_plan(make_plan_pdf(label_radius=350))
    arc = result.candidates[0].elements[1]
    assert arc.label_radius_m == 350
    assert arc.radius_deviation_pct == pytest.approx((300 - 350) / 350 * 100, abs=1)
    assert any("R=350" in w and "lệch" in w for w in result.warnings)


def test_without_scale_no_meters_and_warning() -> None:
    result = read_pdf_plan(make_plan_pdf(scale_text=None))
    assert result.status == "ok"
    assert result.scale_denominator is None and result.meters_per_pt is None
    main = result.candidates[0]
    assert main.length_m is None and main.points_local_m is None
    assert all(e.length_m is None and e.radius_m is None for e in main.elements)
    assert main.length_pt == pytest.approx((LINE_M + ARC_M) / K, rel=0.005)
    assert any("Không xác định được tỉ lệ" in w for w in result.warnings)
    assert draft_infra(result, PROJECT, filename="a.pdf") is None


def test_scale_parameter_overrides_and_conflict_is_warned() -> None:
    result = read_pdf_plan(make_plan_pdf(), scale=500)
    assert (result.scale_denominator, result.scale_source) == (500, "parameter")
    assert result.candidates[0].length_m == pytest.approx((LINE_M + ARC_M) / 2, rel=0.005)
    assert any("khác tỉ lệ ghi trên bản vẽ" in w for w in result.warnings)


@pytest.mark.parametrize("text", ["TL 1:1000", "Tỷ lệ: 1/1.000", "1/1000"])
def test_scale_text_variants(text: str) -> None:
    assert read_pdf_plan(make_plan_pdf(scale_text=text)).scale_denominator == 1000


def test_style_filter_and_longest_fallback() -> None:
    data = make_plan_pdf(ocg=None)
    longest = read_pdf_plan(data)
    assert longest.candidates[0].selection == "longest"
    assert any("Độ tin cậy thấp" in w for w in longest.warnings)
    styled = read_pdf_plan(data, color="#ff0000", width=0.7)
    assert styled.candidates[0].selection == "style"
    assert len(styled.candidates) == 1
    assert styled.candidates[0].length_m == pytest.approx(LINE_M + ARC_M, rel=0.005)
    assert read_pdf_plan(data, color="#00ff00").status == "no_candidate"


def test_scanned_pdf_needs_ocr_without_guessing() -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    pix.clear_with(200)
    page.insert_image(pymupdf.Rect(50, 50, 500, 500), pixmap=pix)
    result = read_pdf_plan(doc.tobytes())
    assert result.status == "needs_ocr"
    assert result.candidates == [] and result.scale_denominator is None
    assert any("chạm hai đầu nét" in w for w in result.warnings)


def test_invalid_input_is_rejected() -> None:
    with pytest.raises(PdfPlanError):
        read_pdf_plan(b"khong phai pdf")
    with pytest.raises(PdfPlanError):
        read_pdf_plan(make_plan_pdf(), page=3)
    with pytest.raises(PdfPlanError):
        read_pdf_plan(make_plan_pdf(), color="do")


def test_chord_polyline_arc_is_fitted() -> None:
    """Cung xuất thành nhiều dây cung ngắn (polyline) vẫn ra cung tròn đúng bán kính."""
    doc = pymupdf.open()
    page = doc.new_page(width=1190, height=842)
    shape = page.new_shape()
    shape.draw_line(START, (START[0] + LINE_M / K, START[1]))
    n = 24
    points = [_arc_point(radians(SWEEP_DEG) * i / n) for i in range(n + 1)]
    for a, b in itertools.pairwise(points):
        shape.draw_line(a, b)
    shape.finish(color=(0, 0, 1), width=0.5, closePath=False, oc=doc.add_ocg("Tim tuyến", on=True))
    shape.commit()
    result = read_pdf_plan(doc.tobytes(), scale=1000)
    elements = sorted(result.candidates[0].elements, key=lambda e: e.type)  # không có nhãn: chiều tùy ý
    assert [e.type for e in elements] == ["arc", "line"]
    arc, line = elements
    assert arc.radius_m == pytest.approx(RADIUS_M, rel=0.01)
    assert line.length_m == pytest.approx(LINE_M, rel=0.005)
    assert arc.length_m == pytest.approx(ARC_M, rel=0.005)


def test_draft_infra_is_unconfirmed_with_page_provenance() -> None:
    result = read_pdf_plan(make_plan_pdf())
    infra = draft_infra(result, PROJECT, filename="binh-do.pdf")
    horizontal = infra.alignments[0].alignment.horizontal
    assert [h.type for h in horizontal] == ["line", "arc"]
    assert horizontal[0].start == (0.0, 0.0)
    assert horizontal[0].bearing_deg == pytest.approx(90, abs=0.1)
    assert horizontal[1].radius == pytest.approx(RADIUS_M, rel=0.01)
    assert infra.source.format == "pdf"
    assert infra.provenance
    for prov in infra.provenance.values():
        assert prov.page == 1 and prov.method == "pdf_vector_text" and prov.unconfirmed
        assert prov.confirmed_by is None and prov.file_sha256 == result.file_sha256
    assert "alignments[A1].horizontal[1].radius" in infra.provenance


def _draw_elements(shape: pymupdf.Shape, origin: tuple[float, float], elements: list[tuple]) -> None:
    """Vẽ chuỗi ("line", L) / ("arc", R, góc_độ, "left"|"right") tính bằng mét, tiếp tuyến ban đầu hướng Đông."""
    x, y, heading = 0.0, 0.0, 0.0  # mét, y lên, heading tính từ trục x ngược chiều kim đồng hồ

    def page_xy(px: float, py: float) -> tuple[float, float]:
        return origin[0] + px / K, origin[1] - py / K

    for element in elements:
        if element[0] == "line":
            nx, ny = x + element[1] * cos(heading), y + element[1] * sin(heading)
            shape.draw_line(page_xy(x, y), page_xy(nx, ny))
            x, y = nx, ny
            continue
        _, radius, sweep_deg, side = element
        sign = 1 if side == "left" else -1
        cx, cy = x - sign * radius * sin(heading), y + sign * radius * cos(heading)
        steps = max(1, round(sweep_deg / 10))
        delta = radians(sweep_deg) / steps
        h = 4 / 3 * tan(delta / 4) * radius
        for _ in range(steps):
            nh = heading + sign * delta
            nx, ny = cx + sign * radius * sin(nh), cy - sign * radius * cos(nh)
            p1 = (x + h * cos(heading), y + h * sin(heading))
            p2 = (nx - h * cos(nh), ny - h * sin(nh))
            shape.draw_bezier(page_xy(x, y), page_xy(*p1), page_xy(*p2), page_xy(nx, ny))
            x, y, heading = nx, ny, nh


def test_reverse_curve_alignment_lengths_and_radii() -> None:
    plan = [
        ("line", 80.0),
        ("arc", 250.0, 25.0, "left"),
        ("line", 60.0),
        ("arc", 400.0, 20.0, "right"),
        ("line", 50.0),
    ]
    doc = pymupdf.open()
    page = doc.new_page(width=1684, height=1190)  # đủ rộng để tuyến không tràn ra ngoài giấy
    shape = page.new_shape()
    _draw_elements(shape, (80, 600), plan)
    shape.finish(color=(0, 0, 0), width=0.5, closePath=False, oc=doc.add_ocg("CENTERLINE", on=True))
    shape.commit()
    result = read_pdf_plan(doc.tobytes(), scale=SCALE)
    elements = result.candidates[0].elements
    if elements[0].length_m < 70:  # không có nhãn lý trình: chuỗi có thể chạy ngược
        elements = elements[::-1]
        plan = plan[::-1]
        plan = [
            (p[0], *p[1:3], {"left": "right", "right": "left"}[p[3]]) if p[0] == "arc" else p for p in plan
        ]
    assert [e.type for e in elements] == [p[0] for p in plan]
    for element, expected in zip(elements, plan, strict=True):
        if expected[0] == "line":
            assert element.length_m == pytest.approx(expected[1], rel=0.005)
        else:
            assert element.radius_m == pytest.approx(expected[1], rel=0.01)
            assert element.length_m == pytest.approx(expected[1] * radians(expected[2]), rel=0.005)
            assert element.dir == expected[3]


@pytest.fixture
def pdf_client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "pdf-viewer", "viewer")
    make_user(db, "pdf-contributor", "contributor")
    with TestClient(create_app(settings)) as client:
        yield client


def test_pdf_plan_endpoint_returns_unconfirmed_candidates(pdf_client: TestClient, settings: Settings) -> None:
    client = pdf_client
    headers = login_headers(client, "pdf-contributor")
    created = client.post("/drawing/projects", headers=headers, json=PROJECT.model_dump())
    url = f"/drawing/projects/{created.json()['id']}/pdf-plan"
    before = sorted(p for p in settings.data_dir.rglob("*") if p.is_file())
    response = client.post(
        url, headers=headers, files={"file": ("binh-do.pdf", make_plan_pdf(), "application/pdf")}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok" and body["confirmed"] is False
    assert body["candidates"][0]["length_m"] == pytest.approx(LINE_M + ARC_M, rel=0.005)
    draft = body["draft"]
    assert draft["source"]["file"] == "binh-do.pdf"
    assert all(p["confirmed_by"] is None and p["page"] == 1 for p in draft["provenance"].values())
    # Chỉ đọc, không lưu phiên bản hay mô hình nào.
    assert sorted(p for p in settings.data_dir.rglob("*") if p.is_file() and p.suffix != ".db") == [
        p for p in before if p.suffix != ".db"
    ]
    no_scale = client.post(
        url, headers=headers, files={"file": ("a.pdf", make_plan_pdf(scale_text=None))}, params={"page": 1}
    )
    assert no_scale.status_code == 200
    assert no_scale.json()["draft"] is None and no_scale.json()["scale_denominator"] is None
    assert client.post(url, headers=headers, files={"file": ("a.pdf", b"not a pdf")}).status_code == 422
    assert (
        client.post(
            url, headers=headers, files={"file": ("a.pdf", make_plan_pdf())}, params={"page": 4}
        ).status_code
        == 422
    )
    missing = "/drawing/projects/" + "0" * 32 + "/pdf-plan"
    assert (
        client.post(missing, headers=headers, files={"file": ("a.pdf", make_plan_pdf())}).status_code == 404
    )


def test_pdf_plan_endpoint_requires_contributor(pdf_client: TestClient) -> None:
    url = "/drawing/projects/" + "0" * 32 + "/pdf-plan"
    files = {"file": ("a.pdf", b"%PDF-1.7")}
    assert pdf_client.post(url, files=files).status_code == 401
    viewer = login_headers(pdf_client, "pdf-viewer")
    assert pdf_client.post(url, headers=viewer, files=files).status_code == 403


def test_dense_chords_shorter_than_join_tolerance_still_form_one_arc() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=1190, height=842)
    shape = page.new_shape()
    n = 3000  # dây cung ~0,3 pt, ngắn hơn dung sai nối 0,5 pt
    points = [_arc_point(radians(SWEEP_DEG) * i / n) for i in range(n + 1)]
    for a, b in itertools.pairwise(points):
        shape.draw_line(a, b)
    shape.finish(width=0.5, closePath=False, oc=doc.add_ocg("TIM", on=True))
    shape.commit()
    (arc,) = read_pdf_plan(doc.tobytes(), scale=SCALE).candidates[0].elements
    assert arc.type == "arc"
    assert arc.radius_m == pytest.approx(RADIUS_M, rel=0.01)
    assert arc.length_m == pytest.approx(ARC_M, rel=0.005)


@pytest.mark.parametrize("text", [
    "NO SCALE<br>1/2024", "NOSCALE<br>1/2024", "APPROVED FOR USE<br>1/2024", "SCALE<br>1/2024", "NOT TO SCALE<br>1/500",
    "N.T.S<br>1/500", "KHÔNG THEO TỈ LỆ<br>1/500", "1/2024", "1/1998",
])
def test_approval_date_or_no_scale_is_never_a_scale(text: str) -> None:
    result = read_pdf_plan(make_plan_pdf(scale_text=text))
    assert result.scale_denominator is None and result.meters_per_pt is None
    assert result.candidates[0].length_m is None
    assert not [lb for lb in result.labels if lb.kind == "scale"]
    assert any("hãy nhập tỉ lệ" in w for w in result.warnings)


@pytest.mark.parametrize(("text", "scale"), [
    ("TỈ LỆ 1:500<br>1/2024", 500), ("SCALE 1:1000<br>DO NOT SCALE<br>1/2024", 1000), ("1/2000", 2000), ("TỈ LỆ 1:2024", 2024),
])
def test_real_scale_survives_next_to_a_date(text: str, scale: int) -> None:
    result = read_pdf_plan(make_plan_pdf(scale_text=text))
    assert (result.scale_denominator, result.scale_source) == (scale, "text")
    assert not any("NO SCALE" in w for w in result.warnings)


def test_no_scale_note_beside_a_real_scale_or_an_entered_one_is_warned() -> None:
    data = make_plan_pdf(scale_text="TL 1:1000<br>CHI TIẾT A: NO SCALE")
    for result in (read_pdf_plan(data), read_pdf_plan(data, scale=1000)):
        assert result.scale_denominator == 1000
        assert any("NO SCALE" in w for w in result.warnings)


@pytest.mark.parametrize("text", [
    "TỈ LỆ: 1:1000 (A1), 1:2000 (A3)", "TỈ LỆ A1: 1/1000; A3: 1/2000", "TL 1:1000 (A1)<br>TL 1:2000 (A3)",
    "SCALE 1:1.000 @A1 / 1:2.000 @A3", "TỶ LỆ<br>KHỔ A3: 1/2000<br>KHỔ A1: 1/1000", "TL 1:2000 (KHỔ GIẤY A3)",
])  # fmt: skip
def test_scale_is_taken_for_the_paper_size_of_the_page(text: str) -> None:
    result = read_pdf_plan(make_plan_pdf(scale_text=text))  # trang 1190 x 842 điểm là khổ A3
    assert (result.scale_denominator, result.scale_source) == (2000, "text")
    assert any("Trang này khổ A3 nên dùng 1:2000" in w for w in result.warnings)


@pytest.mark.parametrize("text", [
    "TL 1:1000 (A1)",  # bản in thu nhỏ mà chỉ ghi tỉ lệ của khổ lớn
    "TL 1:1000 (A1), 1:1500 (A3)",  # không khớp mức thu nhỏ
    "TL 1:1000 (A1), 1:2000 (A3)<br>SƠ ĐỒ VỊ TRÍ TL 1:25000", "TL 1:1000 (A1), 1:2000 (A2)",
])  # fmt: skip
def test_unclear_paper_scales_are_asked_for(text: str) -> None:
    result = read_pdf_plan(make_plan_pdf(scale_text=text))
    assert result.scale_denominator is None and result.meters_per_pt is None
    assert any("hãy nhập tỉ lệ" in w for w in result.warnings)
    assert read_pdf_plan(make_plan_pdf(scale_text=text), scale=2000).scale_denominator == 2000


def test_page_of_another_size_does_not_pick_a_paper_scale() -> None:
    data = make_plan_pdf(scale_text="TL 1:1000 (A1), 1:2000 (A3)")
    for size, scale in ((1684, 2384), 1000), ((842, 1786), None):
        with pymupdf.open(stream=data) as small, pymupdf.open() as doc:
            page = doc.new_page(width=size[1], height=size[0])
            page.show_pdf_page(page.rect, small, 0)
            result = read_pdf_plan(doc.tobytes())
        assert result.scale_denominator == scale


@pytest.mark.parametrize("text", ["BẢN VẼ SỐ A1-05<br>TL 1:1000", "TL 1:1000 A1-05", "TL 1:1000<br>A1.05"])
def test_drawing_number_is_not_a_paper_size(text: str) -> None:
    result = read_pdf_plan(make_plan_pdf(scale_text=text))
    assert (result.scale_denominator, result.scale_source) == (1000, "text")


def test_conflicting_scale_texts_are_not_guessed() -> None:
    result = read_pdf_plan(make_plan_pdf(scale_text="TỈ LỆ 1:1000 - SƠ ĐỒ VỊ TRÍ TL 1:25000"))
    assert result.scale_denominator is None and result.candidates[0].length_m is None
    assert any("nhiều tỉ lệ" in w for w in result.warnings)


def _stream_pdf(content: bytes, forms: int = 0) -> bytes:
    """PDF một trang có content stream cho trước. `forms`: số tầng Form XObject, mỗi tầng gọi tầng trong 10 lần."""
    doc = pymupdf.open()
    page = doc.new_page()

    def stream(body: bytes, entries: str = "") -> int:
        xref = doc.get_new_xref()
        doc.update_object(xref, f"<<{entries}>>")
        doc.update_stream(xref, body)
        return xref

    inner = ""
    for _ in range(forms):
        form = stream(content, f"/Type/XObject/Subtype/Form/BBox[0 0 600 800]/Resources<<{inner}>>")
        inner, content = f"/XObject<</A {form} 0 R>>", b"/A Do\n" * 10
    doc.xref_set_key(page.xref, "Resources", f"<<{inner}>>")
    doc.xref_set_key(page.xref, "Contents", f"{stream(content)} 0 R")
    return doc.tobytes(deflate=True)


def test_repeated_strokes_count_once() -> None:
    forward, back = b"0 0 m 99 9 l S 99 9 m 200 9 l S\n", b"99 9 m 0 0 l S\n"
    once = read_pdf_plan(_stream_pdf(forward), scale=1000)
    many = read_pdf_plan(_stream_pdf(forward * 3 + back * 2), scale=1000)
    assert [c.model_dump() for c in many.candidates] == [c.model_dump() for c in once.candidates]
    assert len(once.candidates) == 1 and len(once.candidates[0].elements) == 2


def test_dense_node_is_walked_in_linear_time() -> None:
    items = [_Item("l", np.array([(0.0, 0.0), (10.0, 5.0)]), 0) for _ in range(20_000)]
    start = perf_counter()
    assert len(_chains(items, 0.5)) == len(items)
    assert perf_counter() - start < 5


def test_small_pdf_that_expands_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    # Một đường 800.000 nét trong tệp khoảng 20 KB: tiến trình con chạm trần bộ nhớ.
    heavy = _stream_pdf(b"0 0 m 9 9 l\n" * 800_000 + b"S")
    assert len(heavy) < 30_000
    with pytest.raises(PdfPlanError, match="quá nặng"):
        read_pdf_plan(heavy, scale=1000)
    # Chín tầng Form lồng nhau: 10^9 nét trong vài KB, chỉ hạn thời gian mới chặn được.
    monkeypatch.setattr(pdf, "_READ_SECONDS", 2)
    start = perf_counter()
    with pytest.raises(PdfPlanError, match="quá nặng"):
        read_pdf_plan(_stream_pdf(b"0 0 m 9 9 l S\n", forms=9), scale=1000)
    assert perf_counter() - start < 6


def _titled(*titles: str) -> bytes:
    with pymupdf.open() as doc:
        for title in titles:
            page = doc.new_page(width=600, height=400)
            page.insert_text((40, 40), title)
            page.draw_line((50, 200), (550, 200))
        return doc.tobytes()


@pytest.mark.parametrize(
    ("titles", "page"),
    [
        (("TRAC DOC", "MAT CAT NGANG", "BINH DO TUYEN"), 3),
        (("DANH MUC BAN VE: BINH DO, TRAC DOC", "TRAC DOC", "BINH DO TUYEN"), 3),  # trang mục lục cũng có chữ bình đồ
        (("TRAC DOC", "BINH DO - TRAC DOC"), 2),
        (("MAT CAT NGANG", "KHONG TEN"), 2),
        (("KHONG TEN", "KHONG TEN"), 1),
    ],
)
def test_plan_page_is_chosen_by_title(titles: tuple[str, ...], page: int) -> None:
    result = read_pdf_plan(_titled(*titles))
    assert result.page == page
    assert any(f"Đang đọc trang {page}," in w for w in result.warnings)


def test_whole_set_in_one_file() -> None:
    from app.drawing.parsers.pdf_profile import read_pdf_profile
    from app.drawing.parsers.pdf_section import read_pdf_section

    data = (SAMPLE_DIR / "bo_ho_so_mau_gia.pdf").read_bytes()
    plan = read_pdf_plan(data)
    assert plan.page == 3 and plan.candidates[0].length_m == pytest.approx(803.17, abs=0.1)
    assert read_pdf_profile(data).pages == [2]
    assert [s.page for s in read_pdf_section(data).sections] == [1]


@pytest.mark.parametrize(
    ("text", "value"), [("TL 1:2,000", 2000), ("TỈ LỆ 1:1 000", 1000), ("TỶ LỆ 1:1.000", 1000), ("TL 1:500 2024 01", 500)]
)
def test_scale_with_grouped_digits(text: str, value: float) -> None:
    from app.drawing.parsers.pdf import _labels

    assert [lb.value for lb in _labels([(text, (0, 0, 1, 1), False)])] == [value]


def _with_labels(labels: list[tuple[float, float]], *, mirrored: bool = False) -> pdf.PdfPlanResult:
    """Tuyến thẳng 1000 m ở tỉ lệ 1:2000, nhãn (vị trí thật trên tuyến, lý trình ghi)."""
    k = 2000 * 0.0254 / 72
    with pymupdf.open() as doc:
        page = doc.new_page(width=1700, height=400)
        shape = page.new_shape()
        shape.draw_line((100, 200), (100 + 1000 / k, 200))
        shape.finish(color=(1, 0, 0), width=1, oc=doc.add_ocg("TIM_TUYEN", on=True))
        shape.commit()
        for at, value in labels:
            x = 100 + (1000 - at if mirrored else at) / k
            page.insert_text((x, 190), f"Km{int(value // 1000)}+{value % 1000:06.2f}", fontsize=6)
        page.insert_text((1200, 350), "TL 1:2000", fontsize=10)
        return read_pdf_plan(doc.tobytes())


@pytest.mark.parametrize("mirrored", [False, True])
def test_start_chainage_comes_from_the_labels(mirrored: bool) -> None:
    result = _with_labels([(0, 12_300), (400, 12_700), (1000, 13_300)], mirrored=mirrored)
    assert result.start and result.start.chainage_m == pytest.approx(12_300, abs=result.start.tolerance_m)
    assert 20 < result.start.tolerance_m < 50
    # Một nhãn lạc (của đường khác) không kéo lệch kết quả.
    odd = _with_labels([(700, 3_000), (0, 12_300), (400, 12_700), (1000, 13_300)], mirrored=mirrored)
    assert odd.start and odd.start.chainage_m == pytest.approx(result.start.chainage_m, abs=5)


@pytest.mark.parametrize(
    "labels",
    [[], [(0, 12_300)], [(300, 12_600), (330, 12_630)], [(0, 12_300), (1000, 12_800)], [(0, 100), (300, 400), (600, 5000), (900, 7000)]],
)
def test_start_chainage_is_not_guessed(labels: list) -> None:
    assert _with_labels(labels).start is None


SHEET = (1684, 1190)
CURVED = [("line", 100.0), ("arc", 300.0, 25.0, "left"), ("line", 100.0)]


def _drawn_page(rotation: int = 0) -> tuple[pymupdf.Document, pymupdf.Page]:
    doc = pymupdf.open()
    page = doc.new_page(width=SHEET[0], height=SHEET[1])
    page.set_rotation(rotation)
    return doc, page


def _stroke(page: pymupdf.Page, points: list, color: tuple = (1, 0, 0), layer: int = 0) -> None:
    shape = page.new_shape()
    shape.draw_polyline([pymupdf.Point(*p) for p in points])
    shape.finish(color=color, width=0.5, closePath=False, oc=layer)
    shape.commit()


def _chords(plan: list[tuple], step_m: float, k: float, origin: tuple[float, float] = (100, 700)) -> list:
    """Tuyến vẽ bằng dây cung dài `step_m`, `k` mét cho mỗi điểm giấy."""
    x, y, heading, out = 0.0, 0.0, 0.0, [(0.0, 0.0)]
    for piece in plan:
        if piece[0] == "line":
            x, y = x + piece[1] * cos(heading), y + piece[1] * sin(heading)
            out.append((x, y))
            continue
        _, radius, sweep, side = piece
        turn = radians(sweep) * (1 if side == "left" else -1)
        count = max(2, round(radius * radians(sweep) / step_m))
        for _ in range(count):
            chord = 2 * radius * sin(abs(turn) / count / 2)
            heading += turn / count / 2
            x, y = x + chord * cos(heading), y + chord * sin(heading)
            heading += turn / count / 2
            out.append((x, y))
    return [(origin[0] + a / k, origin[1] - b / k) for a, b in out]


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_rotated_page_keeps_the_whole_line(rotation: int) -> None:
    doc, page = _drawn_page(rotation)
    _stroke(page, [(20, 40), (1660, 40)])
    assert read_pdf_plan(doc.tobytes(), scale=1000).candidates[0].length_pt == pytest.approx(1640, abs=0.1)


@pytest.mark.parametrize(
    ("plan", "step", "scale"),
    [
        ([("line", 100.0), ("arc", 300.0, 25.0, "left"), ("arc", 300.0, 25.0, "right"), ("line", 100.0)], 5, 1000),
        ([("line", 100.0), ("arc", 200.0, 30.0, "left"), ("arc", 400.0, 20.0, "left"), ("line", 100.0)], 2, 1000),
        ([("line", 150.0), ("arc", 60.0, 76.4, "left"), ("line", 100.0)], 10, 2000),
        ([("line", 300.0), ("arc", 600.0, 19.1, "left"), ("line", 200.0)], 50, 2000),
    ],
)
def test_curves_drawn_with_chords_keep_count_and_radius(plan: list, step: float, scale: int) -> None:
    doc, page = _drawn_page()
    _stroke(page, _chords(plan, step, scale * 0.0254 / 72))
    elements = read_pdf_plan(doc.tobytes(), scale=scale).candidates[0].elements
    if [e.type for e in elements] != [p[0] for p in plan] or elements[0].length_m != pytest.approx(plan[0][1], rel=0.02):
        elements = elements[::-1]
    assert [e.type for e in elements] == [p[0] for p in plan]
    for element, expected in zip(elements, plan, strict=True):
        if expected[0] == "arc":
            assert element.radius_m == pytest.approx(expected[1], rel=0.02)


def test_hand_drawn_contours_do_not_use_up_the_reading_time() -> None:
    doc, page = _drawn_page()
    t = np.linspace(0, 1, 300)
    for row in range(5):
        r = np.random.default_rng(row)
        y = sum(r.normal() * 2 / n * np.sin(2 * np.pi * n * t + r.uniform(0, 6)) for n in range(1, 30))
        _stroke(page, list(zip(100 + 1400 * t, 200 + 60 * row + y, strict=True)))
    assert read_pdf_plan(doc.tobytes(), scale=1000).status == "ok"


def test_only_the_visible_part_of_a_clipped_line_counts() -> None:
    seen = _stream_pdf(b"q 0 0 300 800 re W n 1 0 0 RG 100 400 m 500 400 l S Q 0 0 1 RG 100 100 m 250 100 l S")
    first, second = read_pdf_plan(seen, scale=1000).candidates
    assert (first.length_pt, second.length_pt) == (pytest.approx(200, abs=0.1), pytest.approx(150, abs=0.1))
    hidden = _stream_pdf(b"q 0 0 50 50 re W n 1 0 0 RG 100 400 m 500 400 l S Q 0 0 1 RG 100 100 m 250 100 l S")
    assert [c.length_pt for c in read_pdf_plan(hidden, scale=1000).candidates] == [pytest.approx(150, abs=0.1)]


def test_line_running_off_the_paper_is_cut_at_the_edge() -> None:
    doc, page = _drawn_page()
    _stroke(page, [(1000, 300), (3000, 300)])
    assert read_pdf_plan(doc.tobytes(), scale=1000).candidates[0].length_pt == pytest.approx(684, abs=0.1)


def test_white_line_is_seen_only_on_a_dark_sheet() -> None:
    for dark, length in ((False, 300), (True, 900)):
        doc, page = _drawn_page()
        if dark:
            page.draw_rect(page.rect, color=None, fill=(0, 0, 0))
        _stroke(page, [(100, 300), (1000, 300)], color=(1, 1, 1))
        _stroke(page, [(100, 500), (400, 500)])
        assert read_pdf_plan(doc.tobytes(), scale=1000).candidates[0].length_pt == pytest.approx(length, abs=0.1)


def _layered(*lines: list) -> pdf.PdfPlanResult:
    doc, page = _drawn_page()
    layer = doc.add_ocg("TIM TUYEN", on=True)
    for points in lines:
        _stroke(page, points, layer=layer)
    return read_pdf_plan(doc.tobytes(), scale=1000)


def test_exploded_dash_dot_line_is_joined_and_declared() -> None:
    dashes, x = [], 100.0
    for _ in range(30):
        dashes += [[(x, 300), (x + 20, 300)], [(x + 24, 300), (x + 25, 300)]]
        x += 29
    result = _layered(*dashes)
    assert result.candidates[0].length_pt == pytest.approx(29 * 29 + 25, abs=0.2)
    assert any("đã nối 59 chỗ hở" in w for w in result.warnings)


def test_far_or_sideways_pieces_stay_apart_and_all_are_counted() -> None:
    apart = _layered([(100, 300), (500, 300)], [(520, 300), (800, 300)], [(100, 310), (400, 310)])
    assert apart.candidates[0].length_pt == pytest.approx(400, abs=0.1)
    many = _layered(*([(100, 100 + 30 * i), (400 + i, 100 + 30 * i)] for i in range(9)))
    assert len(many.candidates) == 5
    assert any("Có 9 chuỗi" in w for w in many.warnings)


def test_station_ticks_do_not_cut_the_line() -> None:
    ticks = [[(x, 300), (x, 294)] for x in range(200, 900, 100)]
    pieces = [[(x, 300), (x + 100, 300)] for x in range(100, 900, 100)]
    assert _layered(*pieces, *ticks).candidates[0].length_pt == pytest.approx(800, abs=0.1)


def _scale_of(*texts: str) -> pdf.PdfPlanResult:
    return read_pdf_plan(make_plan_pdf(scale_text="<br>".join(texts)))


@pytest.mark.parametrize(
    ("texts", "value"),
    [
        (("BÌNH ĐỒ TỶ LỆ BẢN VẼ: 1/500",), 500),
        (("TỶ LỆ (SCALE): 1:500",), 500),
        (("TỶ LỆ 1:1000", "MÁI TALUY TL 1:1.5"), 1000),
        (("TỶ LỆ 1:1000", "Độ dốc TL 1:2"), 1000),
        (("Mái đắp tỷ lệ 1:1.5",), None),
        (("BÌNH ĐỒ 1:1000", "TRẮC NGANG", "TỶ LỆ 1:200"), None),
        (("TỶ LỆ NGANG 1:1000", "TỶ LỆ ĐỨNG 1:100"), None),
        (("1:1000",), None),
    ],
)
def test_scale_words_slopes_and_other_views(texts: tuple[str, ...], value: float | None) -> None:
    assert _scale_of(*texts).scale_denominator == value


def test_radius_with_a_comma_for_thousands() -> None:
    labels = _scale_of("TỶ LỆ 1:1000", "R = 1,200 m").labels
    assert [lb.value for lb in labels if lb.kind == "radius"][-1] == 1200


def test_picture_too_large_for_memory_is_named() -> None:
    def refuse(*_: object, **__: object) -> None:
        raise RuntimeError("code=1: malloc of 300000000 bytes failed")

    with pytest.raises(PdfPlanError, match="Hình quá lớn"):
        pdf._open(make_plan_pdf(), None, refuse)


def test_ticks_do_not_cut_an_unlayered_line_either() -> None:
    doc, page = _drawn_page()
    for x in range(100, 900, 100):
        _stroke(page, [(x, 300), (x + 100, 300)])
        if x > 100:
            _stroke(page, [(x, 300), (x, 294)])
    result = read_pdf_plan(doc.tobytes(), scale=1000)
    assert result.candidates[0].selection == "longest"
    assert result.candidates[0].length_pt == pytest.approx(800, abs=0.1)


def test_long_winding_route_keeps_every_curve() -> None:
    plan: list[tuple] = [("line", 100.0)]
    for i in range(18):  # nhiều hơn mức khớp cả tuyến một lần
        plan.append(("arc", (150.0, 300.0)[i // 2 % 2], 25.0, ("left", "right")[i % 2]))
    plan.append(("line", 100.0))
    doc, page = _drawn_page()
    _stroke(page, _chords(plan, 5, 4000 * 0.0254 / 72))
    arcs = [e for e in read_pdf_plan(doc.tobytes(), scale=4000).candidates[0].elements if e.type == "arc"]
    assert len(arcs) == 18
    assert sorted(e.radius_m for e in arcs) == pytest.approx(sorted(p[1] for p in plan if p[0] == "arc"), rel=0.02)
