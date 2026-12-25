"""Xác nhận bình đồ PDF: đặt lên bản đồ, dựng tuyến có cung tròn thật và chạy bộ luật. PDF tự sinh, không gọi mạng."""

import hashlib
import json
import threading
from collections.abc import Iterator
from math import atan2, cos, degrees, dist, radians, sin
from pathlib import Path

import pymupdf
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing import pipeline
from app.drawing.geo import from_wgs84, to_wgs84
from app.drawing.geometry import point_at
from app.drawing.models import Arc, Line, Project
from app.drawing.parsers import pdf
from app.drawing.parsers.pdf import read_pdf_plan
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user
from tests.test_drawing_pdf import (
    ARC_M,
    LINE_M,
    RADIUS_M,
    SCALE,
    START,
    SWEEP_DEG,
    K,
    _arc_point,
    _draw_elements,
    make_plan_pdf,
)

CRS = "EPSG:5897"
PROJECT = Project(name="PDF xác nhận", crs=CRS, design_speed_kmh=100, road_class="cao_toc", terrain="dong_bang")
LENGTH = LINE_M + ARC_M
PICK = (105.9, 20.6)
END = _arc_point(radians(SWEEP_DEG))
CHORD = dist(START, END) * K  # đầu đến cuối theo bản vẽ, tính độc lập với mã nguồn


def _toward(distance: float, azimuth_deg: float = 40.0) -> tuple[float, float]:
    x, y = from_wgs84(CRS, PICK)
    a = radians(azimuth_deg)
    return to_wgs84(CRS, (x + distance * sin(a), y + distance * cos(a)))


def _length(data: bytes, **options: object) -> float:
    return read_pdf_plan(data, **options).candidates[0].length_m


def _body(data: bytes, **changes: object) -> dict:
    length = _length(data) if "profile" not in changes else 0
    return {
        "start": PICK,
        "toward": _toward(CHORD),
        "lanes": 2,
        "lane_width": 3.75,
        "profile": [
            {"sta": 0, "elev": 5},
            {"sta": 150, "elev": 6.5, "curve_length": 60},
            {"sta": length, "elev": 6},
        ],
        "confirmed": True,
        **changes,
    }


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "xem", "viewer")
    make_user(db, "ky-su", "contributor")
    with TestClient(create_app(settings)) as c:
        c.headers.update(login_headers(c, "ky-su"))
        yield c


@pytest.fixture
def project_id(client: TestClient) -> str:
    return client.post("/drawing/projects", json=PROJECT.model_dump()).json()["id"]


def _send(client: TestClient, key: str, data: bytes, body: dict, **kwargs: object):
    return client.post(
        f"/drawing/projects/{key}/pdf-plan/confirm",
        files={"file": ("binh-do.pdf", data, "application/pdf")},
        data={"confirmation": json.dumps(body)},
        **kwargs,
    )


def _stored(settings: Settings, key: str, revision: str) -> Path:
    return settings.data_dir / "drawing" / key / revision


def test_confirm_places_true_arc_and_radius_rule_flags_it(
    client: TestClient, settings: Settings, project_id: str
) -> None:
    data = make_plan_pdf()
    response = _send(client, project_id, data, _body(data))
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["filename"] == "binh-do.pdf"

    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    assert pipeline.current(store, project_id) == created["revision"]
    model = pipeline.read_model(store, project_id, created["revision"])
    line, arc = model.alignment.horizontal
    assert isinstance(line, Line) and isinstance(arc, Arc)
    assert arc.radius == pytest.approx(RADIUS_M, rel=0.001) and arc.dir == "right"
    assert arc.length == pytest.approx(ARC_M, rel=0.005)
    # Điểm đầu trùng điểm chọn dưới 1 cm, dây cung đầu–cuối đúng hướng điểm chọn 2 và không bị co giãn.
    x0, y0 = from_wgs84(CRS, PICK)
    assert dist(point_at(model, 0), (x0, y0)) < 0.01
    x1, y1 = point_at(model, line.length + arc.length)
    assert degrees(atan2(x1 - x0, y1 - y0)) == pytest.approx(40, abs=0.02)
    assert dist((x0, y0), (x1, y1)) == pytest.approx(CHORD, abs=0.1)
    assert model.alignment.superelevation == []
    assert model.alignment.vertical[1].curve_length == 60
    (section,) = model.typical_sections
    assert [(e.name, e.count, e.width) for e in section.elements] == [("lan_xe", 2, 3.75)]

    assert client.post(f"/drawing/projects/{project_id}/process").json()["status"] == "queued"
    violations = client.get(f"/drawing/projects/{project_id}/violations").json()
    (radius,) = [v for v in violations if v["rule_id"] == "H-RMIN"]
    assert radius["measured"]["value"] == pytest.approx(RADIUS_M, rel=0.001)
    assert radius["sta_from"] == pytest.approx(LINE_M, abs=0.5)
    assert radius["sta_to"] == pytest.approx(LENGTH, abs=1)
    assert client.get(f"/drawing/projects/{project_id}/corridor.glb").content[:4] == b"glTF"
    assert client.get(f"/drawing/projects/{project_id}/plan.dxf").status_code == 200
    warnings = client.get(f"/drawing/projects/{project_id}/model").json()["model"]["source"]["warnings"]
    text = " ".join(warnings)
    assert "PDF trang 1" in text and "1:1000 (đọc từ chữ trên bản vẽ)" in text and "ky-su xác nhận" in text
    assert "chuyển tiếp và siêu cao" in text and "giả định minh họa" in text and "Đối chiếu tỉ lệ" in text
    assert "chưa xác nhận" not in text
    revisions = client.get(f"/drawing/projects/{project_id}/revisions").json()
    assert [(r["format"], r["current"]) for r in revisions] == [("road_model", True)]
    # Tuyến từ PDF đi được tiếp sang bước tìm phương án.
    variants = client.post(f"/drawing/projects/{project_id}/variants", json={"budget": 5})
    assert variants.status_code == 200, variants.text


def test_original_pdf_and_confirmation_are_kept(
    client: TestClient, settings: Settings, project_id: str
) -> None:
    data = make_plan_pdf()
    body = _body(data, layer="TIM_TUYEN", scale=1000)
    created = _send(client, project_id, data, body).json()
    directory = _stored(settings, project_id, created["revision"])
    assert (directory / "source.pdf").read_bytes() == data
    record = json.loads((directory / "confirmation.json").read_text(encoding="utf-8"))
    assert record["file_sha256"] == hashlib.sha256(data).hexdigest()
    assert record["confirmed_by"]["username"] == "ky-su" and record["confirmed_at"]
    assert record["request"]["layer"] == "TIM_TUYEN" and record["request"]["start"] == list(PICK)
    assert record["read"]["scale_denominator"] == SCALE and record["read"]["scale_source"] == "parameter"
    assert record["placement"] == created["placement"]
    radius = record["provenance"]["alignments[A1].horizontal[1].radius"]
    assert radius["confirmed_by"] == "ky-su" and radius["page"] == 1
    assert "người dùng nhập" in created["warnings"][0]


def test_picked_distance_is_compared_but_never_scales_the_route(
    client: TestClient, settings: Settings, project_id: str
) -> None:
    data = make_plan_pdf()
    created = _send(client, project_id, data, _body(data, toward=_toward(CHORD * 1.25))).json()
    placement = created["placement"]
    assert placement["difference_pct"] == pytest.approx(25, abs=0.1)
    assert placement["difference_m"] == pytest.approx(CHORD * 0.25, abs=0.2)
    assert any("chênh +" in w and "%" in w for w in created["warnings"])
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    model = pipeline.read_model(store, project_id, created["revision"])
    end = point_at(model, sum(e.length for e in model.alignment.horizontal))
    assert dist(point_at(model, 0), end) == pytest.approx(CHORD, abs=0.1)
    assert model.alignment.horizontal[1].radius == pytest.approx(RADIUS_M, rel=0.001)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"confirmed": False}, "xác nhận"),
        ({"start": (100.0, 20.6)}, "ngoài vùng"),
        ({"toward": (105.9, 40.0)}, "ngoài vùng"),
        ({"toward": PICK}, "trùng nhau"),
        ({"candidate": "C4"}, "Không có ứng viên C4"),
        ({"page": 3}, "không có trang 3"),
        ({"lanes": None}, "số làn"),
        ({"lane_width": 0}, "bề rộng làn"),
        ({"shoulder_width": -1}, "bề rộng lề"),
        ({"median_width": 51}, "dải phân cách"),
        ({"crown_pct": 11}, "dốc ngang"),
        ({"section_changes": [{"sta": 50, "lanes": 0, "lane_width": 3.5}]}, "chỗ đổi mặt cắt"),
        ({"section_changes": [{"sta": 9999, "lanes": 1, "lane_width": 3.5}]}, "nằm ngoài tuyến"),
        ({"profile": [{"sta": 0, "elev": 5}, {"sta": 200, "elev": 6}]}, "phủ từ lý trình 0"),
        ({"profile": [{"sta": 20, "elev": 5}, {"sta": -1, "elev": 6}]}, "trắc dọc"),
        ({"profile": [{"sta": 0, "elev": 5}, {"sta": 90, "elev": 5}, {"sta": 80, "elev": 6}]}, "tăng dần"),
        (
            {
                "profile": [
                    {"sta": 0, "elev": 5},
                    {"sta": 100, "elev": 6, "curve_length": 80},
                    {"sta": 150, "elev": 5, "curve_length": 40},
                    {"sta": LENGTH, "elev": 6},
                ]
            },
            "chồng",
        ),
        (
            {"profile": [{"sta": 0, "elev": 5, "curve_length": 10}, {"sta": LENGTH, "elev": 6}]},
            "giữa hai đỉnh",
        ),
        ({"profile": [{"sta": 0, "elev": 5}, {"sta": LENGTH}]}, "trắc dọc (dòng 2) thiếu"),
    ],
)
def test_invalid_confirmation_is_rejected_without_saving(
    client: TestClient, settings: Settings, project_id: str, changes: dict, message: str
) -> None:
    data = make_plan_pdf()
    response = _send(client, project_id, data, _body(data, **changes))
    assert response.status_code == 422, response.text
    assert message in response.json()["detail"]
    assert client.get(f"/drawing/projects/{project_id}/revisions").json() == []
    assert not list((settings.data_dir / "drawing" / project_id).glob("*/source.pdf"))


@pytest.mark.parametrize(
    ("extra", "elements", "text"),
    [
        ({}, [("lan_xe", 3.75, None)], "không khai lề, không khai dải phân cách, mặt đường phẳng"),
        (
            {"shoulder_width": 2.5, "median_width": 1, "crown_pct": 2},
            [("lan_xe", 3.75, -2), ("lan_dung_khan_cap", 2.5, -2), ("dai_phan_cach", 1, -2)],
            "lề 2,5 m, dải phân cách 1 m, dốc ngang 2 %",
        ),
    ],
)
def test_declared_section_reaches_the_model(
    client: TestClient, project_id: str, extra: dict, elements: list, text: str
) -> None:
    data = make_plan_pdf()
    assert _send(client, project_id, data, _body(data, **extra)).status_code == 201
    client.post(f"/drawing/projects/{project_id}/process")
    model = client.get(f"/drawing/projects/{project_id}/model").json()["model"]
    assert [(e["name"], e["width"], e["slope_pct"]) for e in model["typical_sections"][0]["elements"]] == elements
    assert any(text in w for w in model["source"]["warnings"])


def test_one_way_road_reaches_the_model(client: TestClient, project_id: str) -> None:
    data = make_plan_pdf()
    assert _send(client, project_id, data, _body(data, one_way=True, median_width=1)).status_code == 422
    assert _send(client, project_id, data, _body(data, one_way=True, lanes=3)).status_code == 201
    client.post(f"/drawing/projects/{project_id}/process")
    model = client.get(f"/drawing/projects/{project_id}/model").json()["model"]
    lane = model["typical_sections"][0]["elements"][0]
    assert (lane["side"], lane["count"]) == ("center", 3)
    assert any("đường một chiều 3 làn" in w for w in model["source"]["warnings"])


def test_section_changes_reach_the_model(client: TestClient, project_id: str) -> None:
    data = make_plan_pdf()
    changes = [{"sta": 50, "lanes": 1, "lane_width": 3.25}]
    assert _send(client, project_id, data, _body(data, section_changes=changes)).status_code == 201
    client.post(f"/drawing/projects/{project_id}/process")
    first, second = client.get(f"/drawing/projects/{project_id}/model").json()["model"]["typical_sections"]
    assert (first["sta_from"], first["sta_to"], second["sta_from"]) == (0, 50, 50)
    assert second["elements"][0]["width"] == 3.25


@pytest.mark.parametrize("name", ["lanes", "lane_width", "profile", "start", "toward", "confirmed"])
def test_design_values_have_no_default(client: TestClient, project_id: str, name: str) -> None:
    data = make_plan_pdf()
    body = _body(data)
    del body[name]
    assert _send(client, project_id, data, body).status_code == 422


def test_missing_scale_is_asked_for(client: TestClient, project_id: str) -> None:
    data = make_plan_pdf(scale_text=None)
    profile = [{"sta": 0, "elev": 5}, {"sta": _length(data, scale=SCALE), "elev": 6}]
    response = _send(client, project_id, data, _body(data, profile=profile))
    assert response.status_code == 422 and "nhập mẫu số tỉ lệ" in response.json()["detail"]
    assert _send(client, project_id, data, _body(data, profile=profile, scale=SCALE)).status_code == 201


def test_non_pdf_unknown_project_and_plain_crs(client: TestClient, project_id: str) -> None:
    data = make_plan_pdf()
    body = _body(data)
    assert _send(client, project_id, b"khong phai", body).status_code == 422
    assert _send(client, "0" * 32, data, body).status_code == 404
    degrees_crs = PROJECT.model_copy(update={"crs": "EPSG:4326"}).model_dump()
    key = client.post("/drawing/projects", json=degrees_crs).json()["id"]
    response = _send(client, key, data, body)
    assert response.status_code == 422 and "mét" in response.json()["detail"]


def test_viewer_cannot_confirm(client: TestClient, project_id: str) -> None:
    data = make_plan_pdf()
    viewer = login_headers(client, "xem")
    assert _send(client, project_id, data, _body(data), headers=viewer).status_code == 403


def _plan(elements: list[tuple], origin: tuple[float, float] = (80, 600)) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=1190, height=842)
    shape = page.new_shape()
    _draw_elements(shape, origin, elements)
    shape.finish(width=0.5, closePath=False, oc=doc.add_ocg("TIM", on=True))
    shape.commit()
    return doc.tobytes()


def test_rebuilt_route_follows_the_drawing_through_reverse_curves_and_arc_start(
    client: TestClient, settings: Settings, project_id: str
) -> None:
    data = _plan(
        [("arc", 250.0, 25.0, "left"), ("line", 60.0), ("arc", 400.0, 20.0, "right"), ("line", 50.0)]
    )
    plan = read_pdf_plan(data, scale=SCALE).candidates[0]
    profile = [{"sta": 0, "elev": 5}, {"sta": round(plan.length_m, 2), "elev": 6}]
    response = _send(client, project_id, data, _body(data, profile=profile, scale=SCALE))
    assert response.status_code == 201, response.text
    assert response.json()["placement"]["rebuild_deviation_m"] < 0.05
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    model = pipeline.read_model(store, project_id, response.json()["revision"])
    # Mọi khoảng cách từ đầu tuyến tới các điểm nối phải khớp bản vẽ (phép đặt chỉ xoay và tịnh tiến).
    station, origin = 0.0, plan.elements[0].start_pt
    for element in plan.elements:
        station += element.length_m
        drawn = dist(origin, element.end_pt) * K
        assert dist(point_at(model, 0), point_at(model, station)) == pytest.approx(drawn, abs=0.1)
    pipeline.process_project(store, project_id, response.json()["revision"])


def _kinked(*, line_first: bool) -> tuple[bytes, list[dict]]:
    """Đoạn thẳng 100 m gãy góc 60 độ với cung R=300. Chiều tuyến định bằng hai nhãn lý trình."""
    doc = pymupdf.open()
    page = doc.new_page(width=1190, height=842)
    shape = page.new_shape()
    start = (400 - 50 / K, 500 + 86.6 / K)
    shape.draw_line(start, (400, 500))
    _draw_elements(shape, (400, 500), [("arc", 300.0, 30.0, "right")])
    shape.finish(width=0.5, closePath=False, oc=doc.add_ocg("TIM", on=True))
    shape.commit()
    first, second = (0, 100) if line_first else (100, 0)
    page.insert_text((start[0] - 10, start[1] + 20), f"Km 0+{first:03d}")
    page.insert_text((410, 520), f"Km 0+{second:03d}")
    data = doc.tobytes()
    (plan,) = read_pdf_plan(data, scale=SCALE).candidates
    assert [e.type for e in plan.elements] == (["line", "arc"] if line_first else ["arc", "line"])
    return data, [{"sta": 0, "elev": 5}, {"sta": plan.length_m, "elev": 6}]


def test_arc_not_tangent_to_its_neighbour_is_rejected(client: TestClient, project_id: str) -> None:
    """Cung dựng nối tiếp đoạn thẳng gãy góc sẽ đi lạc khỏi nét vẽ nên phải từ chối, không đoán."""
    data, profile = _kinked(line_first=True)
    response = _send(client, project_id, data, _body(data, profile=profile, scale=SCALE))
    assert response.status_code == 422 and "không tiếp tuyến" in response.json()["detail"]


def test_kink_that_still_follows_the_drawing_is_reported(client: TestClient, project_id: str) -> None:
    data, profile = _kinked(line_first=False)
    response = _send(client, project_id, data, _body(data, profile=profile, scale=SCALE))
    assert response.status_code == 201, response.text
    assert any("1 điểm gãy góc" in w and "60.0°" in w for w in response.json()["warnings"])


def test_too_many_reads_at_once_say_busy_and_free_their_slot(
    client: TestClient, project_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = _body(make_plan_pdf())
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(pdf, "_READ_SLOTS", slots)
    monkeypatch.setattr(pdf, "_READ_SECONDS", 0.05)
    url = f"/drawing/projects/{project_id}/pdf-plan"
    files = {"file": ("a.pdf", b"%PDF-1.4 hong", "application/pdf")}
    with slots:
        for path, form in ((url, None), (url + "/confirm", {"confirmation": json.dumps(body)})):
            busy = client.post(path, files=files, data=form)
            assert busy.status_code == 503 and "thử lại" in busy.json()["detail"], busy.text
    # Tệp hỏng cũng phải trả lại chỗ, nếu không lần sau sẽ báo bận mãi.
    monkeypatch.setattr(pdf, "_READ_SECONDS", 10)
    for _ in range(2):
        assert client.post(url, files=files).status_code == 422
