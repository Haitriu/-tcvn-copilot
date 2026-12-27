"""Dò tim tuyến trên bản quét theo điểm người dùng chạm. Hình tự sinh có đáp án tính tay, không gọi mạng."""

import json
import time
from collections.abc import Iterator
from itertools import pairwise
from math import cos, dist, pi, sin
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.geo import SAMPLE_DIR
from app.drawing.models import Project
from app.drawing.parsers.pdf import PdfPlanError, read_pdf_plan, render_page
from app.drawing.parsers.raster import RasterTraceError, trace_ink
from app.drawing.parsers.tangent_fit import _at, _errors, _slopes, fit_tangent
from app.drawing.pdf_confirm import PdfConfirmation, build_confirmed
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

SCAN = (SAMPLE_DIR / "ban_quet_gia.jpg").read_bytes()  # 2184 × 1569, 130 dpi, tỉ lệ 1:2000
TAPS = [(139 / 2184, 1014 / 1569), (2040 / 2184, 392 / 1569)]
# Đáp án của bình đồ mẫu giả, lấy từ make_pdf_sample.py.
TRUTH = [("line", None, 180.0, None), ("arc", "left", 183.26, 300.0), ("line", None, 160.0, None),
         ("arc", "right", 219.91, 700.0), ("line", None, 60.0, None)]  # fmt: skip
PROJECT = Project(name="Quét", crs="EPSG:5897", design_speed_kmh=60, road_class="do_thi", terrain="dong_bang")
W, H = 900, 500


def _path(pieces: list[tuple[float, float]], start: tuple[float, float], heading: float) -> np.ndarray:
    """Đường (dài, độ cong) theo điểm ảnh, trục y xuống."""
    points, (x, y) = [], start
    for length, bend in pieces:
        for _ in range(round(length)):
            points.append((x, y))
            x, y, heading = x + cos(heading + bend / 2), y + sin(heading + bend / 2), heading + bend
    return np.array([*points, (x, y)])


CURVE = _path([(300, 0), (240, -1 / 300), (260, 0)], (60, 420), 0.0)


def _picture(*lines: tuple[np.ndarray, str], width: float = 2.5) -> np.ndarray:
    """Vẽ các nét lên giấy trắng. Kiểu nét theo cú pháp PDF, rỗng là nét liền."""
    with pymupdf.open() as doc:
        page = doc.new_page(width=W, height=H)
        for points, dashes in lines:
            shape = page.new_shape()
            shape.draw_polyline([tuple(p) for p in points])
            shape.finish(color=(0, 0, 0), width=width, dashes=dashes, closePath=False)
            shape.commit()
        pix = page.get_pixmap(alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(H, W, 3).copy()


def _worst(line: np.ndarray, truth: np.ndarray) -> float:
    return max(float(np.min(np.hypot(*(truth + 0.0 - p).T))) for p in line + 0.5)


@pytest.mark.parametrize("dashes", ["", "[30 6 6 6] 0", "[16 10] 0"])
def test_solid_and_dashed_lines_are_followed_from_imprecise_taps(dashes: str) -> None:
    edges = [(CURVE + (0, off), "") for off in (-26, 26)]  # hai mép đường nét liền chạy sát bên
    picture = _picture((CURVE, dashes), *edges)
    line, inked = trace_ink(picture, [tuple(CURVE[0] + (7, -6)), tuple(CURVE[-1] + (-5, 6))])
    assert _worst(line, CURVE) < 1.5
    assert dist(line[0], CURVE[0]) < 4 and dist(line[-1], CURVE[-1]) < 12  # nét đứt có thể tắt trước điểm cuối
    assert (inked < 0.9) == bool(dashes)


def test_uneven_noisy_paper_and_dark_background() -> None:
    clean = _picture((CURVE, "[30 6 6 6] 0")).astype(float)
    shade = np.linspace(0.5, 1, W)[None, :, None]
    noisy = clean * shade * [0.96, 0.92, 0.8] + np.random.default_rng(3).normal(0, 7, clean.shape)
    for picture in (np.clip(noisy, 0, 255), 255 - clean):
        line, _ = trace_ink(picture.astype(np.uint8), [tuple(CURVE[0]), tuple(CURVE[-1])])
        assert _worst(line, CURVE) < 1.5


def test_faint_line_under_a_shadow() -> None:
    """Ảnh chụp có bóng đổ: vùng tối vẫn là giấy, nét mờ trong đó vẫn là nét."""
    clean = 255 - (255 - _picture((CURVE, "")).astype(float)) * 0.45
    across = np.hypot(np.arange(W) - 450, 0)[None, :, None]
    shade = 1 - 0.75 / (1 + np.exp((across - 180) / 12))
    picture = clean * shade + np.random.default_rng(4).normal(0, 2, clean.shape)
    line, inked = trace_ink(np.clip(picture, 0, 255).astype(np.uint8), [tuple(CURVE[0]), tuple(CURVE[-1])])
    assert _worst(line, CURVE) < 1.5 and inked > 0.8  # mép bóng đổ được tính là chỗ nét mờ


def test_middle_taps_choose_the_branch() -> None:
    upper = np.array([(100, 250), (300, 120), (600, 120), (800, 250)], dtype=float)
    lower = np.array([(100, 250), (300, 400), (600, 400), (800, 250)], dtype=float)
    picture = _picture((upper, ""), (lower, ""))
    for y in (120, 400):
        line, _ = trace_ink(picture, [(100, 250), (450, y), (800, 250)])
        assert min(abs(line[:, 1] - y)) < 2
        assert all(line[:, 1] < 256) if y == 120 else all(line[:, 1] > 244)


def test_a_tap_short_of_a_continuing_line_stays_there() -> None:
    straight = np.array([(50.0, 200.0), (850.0, 200.0)])
    line, _ = trace_ink(_picture((straight, "")), [(100, 200), (500, 200)])
    assert abs(line[0][0] - 100) < 2 and abs(line[-1][0] - 500) < 2


@pytest.mark.parametrize(
    ("taps", "reason"),
    [
        ([(60, 420), (700, 60)], "Điểm chạm 2 không nằm gần nét"),
        ([(60, 420), (66, 420)], "quá gần"),
    ],
)
def test_bad_taps_are_explained(taps: list, reason: str) -> None:
    with pytest.raises(RasterTraceError, match=reason):
        trace_ink(_picture((CURVE, "")), taps)


def test_two_separate_lines_are_not_joined() -> None:
    a, b = np.array([(50.0, 100.0), (300.0, 100.0)]), np.array([(560.0, 400.0), (850.0, 400.0)])
    with pytest.raises(RasterTraceError, match="đứt đoạn"):
        trace_ink(_picture((a, ""), (b, "")), [(50, 100), (850, 400)])


@pytest.mark.parametrize(
    "pieces",
    [
        [(400, 0)],
        [(150, 0), (120, 1 / 150), (60, 0), (120, -1 / 200), (150, 0)],
        [(200, 0), (200, 1 / 1500), (200, 0)],
        [(200, 0), (24, 1 / 15), (200, 0)],
    ],
)
def test_tangent_fit_recovers_lines_and_arcs(pieces: list[tuple[float, float]]) -> None:
    points = _path(pieces, (0, 0), 0.4)[::4]
    points = points + np.random.default_rng(1).normal(0, 0.1, points.shape)
    found = fit_tangent(points, 0.6)
    assert found is not None and len(found) == len(pieces)
    for got, (length, bend) in zip(found, pieces, strict=True):
        assert got.length == pytest.approx(length, abs=5)
        assert got.curvature == pytest.approx(bend, rel=0.04, abs=1e-9)
    turned = 0.4
    for got, following in pairwise(found):
        turned += got.length * got.curvature
        chord = np.arctan2(following.end[1] - following.start[1], following.end[0] - following.start[0])
        assert (chord - following.length * following.curvature / 2) == pytest.approx(turned, abs=0.02)


@pytest.mark.parametrize(
    "radii",
    [(200, 100), (150, 300), (200, 160), (400, 150), (300, 100, 300)],
)
@pytest.mark.parametrize("shake", [0.03, 0.1])
def test_touching_arcs_keep_their_own_radii(radii: tuple[float, ...], shake: float) -> None:
    """Dung sai rộng hơn độ run nhiều, nên một cung chung cho cả hai từng được coi là đủ khớp."""
    turns = (0.35, 0.9, 0.35) if len(radii) == 3 else (0.6, 0.7)
    pieces = [(130, 0), *((r * turn, 1 / r) for r, turn in zip(radii, turns, strict=True)), (110, 0)]
    points = _path(pieces, (0, 0), 0.2)[::6]
    points = points + np.random.default_rng(2).normal(0, shake, points.shape)
    found = fit_tangent(points, 0.72)
    assert found is not None
    assert [round(p.curvature and 1 / p.curvature) for p in found] == [
        0, *(pytest.approx(r, rel=0.06) for r in radii), 0
    ]  # fmt: skip


def test_a_shaky_single_arc_is_not_cut_up() -> None:
    """Nét run tay có sai số nối nhau; không được coi đó là nhiều bán kính."""
    rng = np.random.default_rng(4)
    path = _path([(120, 0), (160, 1 / 200), (120, 0)], (0, 0), 0.4)
    for _ in range(6):
        sway = np.array([np.convolve(rng.normal(size=len(path) + 80), np.hanning(80), "valid")[: len(path)] for _ in range(2)]).T
        found = fit_tangent((path + 0.15 * sway / sway.std())[::6], 0.72)
        assert found is not None and [p.curvature != 0 for p in found] == [False, True, False]
        assert 1 / found[1].curvature == pytest.approx(200, rel=0.05)


def test_slopes_match_small_steps() -> None:
    params = np.array([3, 5, 0.3, 50, 40, 30, 60, 45, 0.7, 1e-5])
    share = np.linspace(0, 1, 60)
    points, heading, _ = _at(params, share * params[3:8].sum())
    points = points + np.column_stack([-np.sin(heading), np.cos(heading)]) * 0.001
    steps = np.eye(len(params)) * 1e-5
    rough = [
        (np.concatenate(_errors(params + e, points, share)) - np.concatenate(_errors(params - e, points, share))) / 2e-5
        for e in steps
    ]
    assert _slopes(params, points, share) == pytest.approx(np.column_stack(rough), abs=0.02)


def test_long_route_with_many_curves_stays_quick() -> None:
    pieces: list[tuple[float, float]] = [(60, 0)]
    for i in range(12):
        side = 1 if i % 2 else -1
        pieces += [(42, side / 120), (26, side / 60), (50, 0)] if i % 3 else [(63, side / 90), (50, 0)]
    points = _path(pieces, (0, 0), 0.4)[::8]
    began = time.process_time()
    found = fit_tangent(points, 0.72)
    assert time.process_time() - began < 30  # máy CI chậm và đo cả lần nạp đầu; trên máy thường khoảng 5 giây
    radii = [abs(1 / p.curvature) for p in found if p.curvature]
    assert radii == pytest.approx([abs(1 / k) for _, k in pieces if k], rel=0.1)


def test_tangent_fit_gives_up_on_shapes_it_cannot_describe() -> None:
    rng = np.random.default_rng(5)
    assert fit_tangent(np.cumsum(rng.normal(0, 4, (200, 2)), axis=0), 0.3) is None


def _elements(result) -> list:
    return [(e.type, e.dir, e.length_m, e.radius_m) for e in result.candidates[0].elements]


def test_scanned_sheet_gives_the_radii_written_on_it() -> None:
    result = read_pdf_plan(SCAN, scale=2000, trace=TAPS)
    assert result.status == "ok" and result.page_size_pt == pytest.approx((1209.6, 869), abs=1)
    assert result.candidates[0].selection == "trace"
    assert result.candidates[0].length_m == pytest.approx(803.17, abs=2)
    for got, want in zip(_elements(result), TRUTH, strict=True):
        assert got[:2] == want[:2]
        assert got[2] == pytest.approx(want[2], abs=6)
        assert got[3] == (want[3] and pytest.approx(want[3], rel=0.02))
    assert any("Hình quét hoặc ảnh chụp" in w for w in result.warnings)
    assert read_pdf_plan(SCAN).status == "needs_ocr"
    assert read_pdf_plan(SCAN, trace=TAPS).candidates[0].length_m is None  # không đoán tỉ lệ


def test_scan_inside_a_pdf_and_vector_page_by_taps() -> None:
    with pymupdf.open() as doc:
        doc.new_page()
        page = doc.new_page(width=1209.6, height=869)
        page.insert_image(page.rect, stream=SCAN)
        data = doc.tobytes()
    result = read_pdf_plan(data, page=2, scale=2000, trace=TAPS)
    assert [e[3] and round(e[3], -1) for e in _elements(result)] == [None, 300, None, 700, None]
    vector = (SAMPLE_DIR / "binh_do_mau_gia.pdf").read_bytes()
    drawn = read_pdf_plan(vector, trace=[(70 / 1190, 560 / 842), (1115 / 1190, 192 / 842)])
    assert drawn.scale_denominator == 2000
    assert [e[3] and round(e[3], -1) for e in _elements(drawn)] == [None, 300, None, 700, None]
    assert [e.label_radius_m for e in drawn.candidates[0].elements] == [None, 300, None, 700, None]


def test_page_picture_and_limits() -> None:
    with pymupdf.open(stream=render_page(SCAN), filetype="jpg") as doc:
        assert (doc[0].get_image_info()[0]["width"], doc[0].get_image_info()[0]["height"]) == (2000, 1437)
    with pytest.raises(PdfPlanError, match="không có trang 2"):
        render_page(SCAN, 2)
    for trace in ([(0.1, 0.1)], [(0.1, 0.1), (1.2, 0.5)], [(0.1, 0.1)] * 21):
        with pytest.raises(PdfPlanError, match="2 đến 20 điểm"):
            read_pdf_plan(SCAN, trace=trace)


def _request(**changes: object) -> PdfConfirmation:
    length = read_pdf_plan(SCAN, scale=2000, trace=TAPS).candidates[0].length_m
    body = {
        "scale": 2000, "trace": TAPS, "start": (105.9, 20.6), "toward": (105.9071, 20.6024), "lanes": 2,
        "lane_width": 3.5, "profile": [{"sta": 0, "elev": 5}, {"sta": length, "elev": 6}], "confirmed": True,
    }  # fmt: skip
    return PdfConfirmation.model_validate({**body, **changes})


def test_confirmed_scan_builds_a_road_and_says_where_the_scale_came_from(db: Session) -> None:
    from app.core.db import utcnow

    def build(scale: float, derived: bool):
        plan = read_pdf_plan(SCAN, scale=scale, trace=TAPS)
        profile = [{"sta": 0, "elev": 5}, {"sta": plan.candidates[0].length_m, "elev": 6}]
        request = _request(scale=scale, scale_from_points=derived, profile=profile)
        return build_confirmed(SCAN, request, PROJECT, filename="quet.jpg", user="an", at=utcnow())

    measured = 2000 * (1 + build(2000, False)[1].difference_pct / 100)  # đúng bằng tỉ lệ suy từ hai điểm
    for scale, derived, text in ((2000, False, "Đối chiếu tỉ lệ"), (measured, True, "chưa được đối chiếu độc lập")):
        model, placed, _, _ = build(scale, derived)
        assert [round(e.radius, -1) for e in model.alignment.horizontal if e.type == "arc"] == [300, 700]
        assert placed.rebuild_deviation_m < 1
        notes = " ".join(model.source.warnings)
        assert "dò trên hình trang 1 theo 2 điểm người dùng chạm" in notes and text in notes
    # Ảnh không ghi khổ giấy: tỉ lệ in trên bản vẽ ra chiều dài sai hẳn so với bản đồ thì không dựng.
    from io import BytesIO

    from PIL import Image

    bare = BytesIO()
    Image.open(BytesIO(SCAN)).save(bare, "PNG", dpi=(72, 72))
    with pytest.raises(ValueError, match="không ghi khổ giấy thật"):
        build_confirmed(bare.getvalue(), _request(profile=[{"sta": 0, "elev": 5}, {"sta": read_pdf_plan(
            bare.getvalue(), scale=2000, trace=TAPS).candidates[0].length_m, "elev": 6}]), PROJECT,
            filename="chup.png", user="an", at=utcnow())  # fmt: skip
    # Đổi điểm sau khi tính thì tỉ lệ cũ không được lọt qua.
    with pytest.raises(ValueError, match="đã đổi sau khi tính tỉ lệ"):
        build(measured * 1.4, True)


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "ky-su", "contributor")
    with TestClient(create_app(settings)) as value:
        value.headers = login_headers(value, "ky-su")
        yield value


def test_scan_api_from_picture_to_saved_road(client: TestClient, settings: Settings) -> None:
    project = client.post("/drawing/projects", json=PROJECT.model_dump(mode="json")).json()["id"]
    url = f"/drawing/projects/{project}/pdf-plan"
    files = {"file": ("quet.jpg", SCAN, "image/jpeg")}
    picture = client.post(f"{url}/page", files=files)
    assert picture.status_code == 200 and picture.headers["content-type"] == "image/jpeg"
    trace = ";".join(f"{x:.5f},{y:.5f}" for x, y in TAPS)
    plan = client.post(url, files=files, params={"trace": trace, "scale": 2000}).json()
    assert len(plan["candidates"][0]["elements"]) == 5
    assert client.post(url, files=files, params={"trace": "0.1,0.2"}).status_code == 422
    missed = client.post(url, files=files, params={"trace": "0.5,0.1;0.6,0.12"})
    assert missed.status_code == 422 and "Điểm chạm 1" in missed.json()["detail"]
    assert client.post(url, files={"file": ("a.webp", b"RIFF0000WEBP", "image/webp")}).status_code == 422
    body = _request().model_dump(mode="json")
    sent = client.post(f"{url}/confirm", files=files, data={"confirmation": json.dumps(body)})
    assert sent.status_code == 201, sent.text
    folder: Path = settings.data_dir / "drawing" / project / sent.json()["revision"]
    assert (folder / "source.jpg").read_bytes() == SCAN
    assert json.loads((folder / "confirmation.json").read_text())["request"]["trace"] == [pytest.approx(p) for p in TAPS]


def test_straightened_photo_is_declared(client: TestClient, settings: Settings) -> None:
    """Tệp lưu lại không phải ảnh gốc, nên báo cáo phải nói ảnh đã nắn và khổ giấy do ai chọn."""
    project = client.post("/drawing/projects", json=PROJECT.model_dump(mode="json")).json()["id"]
    body = _request().model_dump(mode="json")

    def confirm(flat: dict | None):
        return client.post(
            f"/drawing/projects/{project}/pdf-plan/confirm",
            files={"file": ("quet.jpg", SCAN, "image/jpeg")},
            data={"confirmation": json.dumps(body | {"straightened": flat})},
        )

    def notes(flat: dict | None) -> list[str]:
        return [w for w in confirm(flat).json()["warnings"] if "nắn phẳng" in w]

    assert notes(None) == []
    assert "khổ 420 × 297 mm" in notes({"paper_mm": [420, 297]})[0]
    assert "không rõ cỡ giấy" in notes({"paper_mm": None})[0]
    assert confirm({"paper_mm": [420, 0]}).status_code == 422


def test_full_circle_of_headings() -> None:
    """Tuyến quay hơn nửa vòng: hướng vẫn liên tục, không nhảy 360 độ."""
    points = _path([(80, 0), (100 * pi * 1.3, 1 / 100), (80, 0)], (0, 0), 2.5)[::4]
    found = fit_tangent(points, 0.5)
    assert found is not None and [round(1 / p.curvature) if p.curvature else 0 for p in found] == [0, 100, 0]


@pytest.mark.parametrize("width", [6, 12, 20])
def test_thick_line_is_followed_along_its_middle(width: float) -> None:
    truth = _path([(150, 0), (300, 1 / 500), (150, 0)], (80, 100), 0.1)
    side = np.array([0, width / 2 - 1])
    taps = [tuple(p + d) for p, d in ((truth[0], side), (truth[-1], -side))]
    line, _ = trace_ink(_picture((truth, ""), width=width), taps)
    pieces = fit_tangent(line, 1.5)
    assert pieces is not None
    assert [round(1 / abs(p.curvature)) for p in pieces if p.curvature] == [pytest.approx(500, rel=0.03)]


def _photo(dpi: tuple[int, int] | None, kind: str = "PNG") -> bytes:
    from io import BytesIO

    from PIL import Image

    picture = _picture((np.array([(100, 300), (700, 300)]), ""))
    out = BytesIO()
    Image.fromarray(np.uint8(picture)).save(out, kind, **({"dpi": dpi} if dpi else {}))
    return out.getvalue()


def test_photo_without_paper_size_does_not_take_a_printed_scale() -> None:
    for dpi, unsized in ((None, True), ((72, 72), True), ((300, 300), False)):
        data = _photo(dpi)
        plan = read_pdf_plan(data, scale=1000, trace=[(100 / W, 300 / H), (700 / W, 300 / H)])
        assert plan.unsized_image is unsized
        assert any("khổ giấy thật" in w for w in plan.warnings) is unsized


def test_png_with_uneven_resolution_is_refused() -> None:
    with pytest.raises(PdfPlanError, match="ngang và dọc khác nhau"):
        read_pdf_plan(_photo((200, 100)), scale=1000, trace=[(100 / W, 300 / H), (700 / W, 300 / H)])
