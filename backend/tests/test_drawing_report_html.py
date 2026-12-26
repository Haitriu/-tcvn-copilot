"""Báo cáo HTML: an toàn trước dữ liệu người dùng, khớp API, kết luận trung thực, đánh dấu đúng lý trình."""

import json
import re
from base64 import b64encode
from collections.abc import Iterator
from hashlib import sha256
from html.parser import HTMLParser
from io import StringIO
from urllib.parse import quote

import ezdxf
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing import report_html
from app.drawing.models import Citation, LineString, Measurement, Requirement, Violation
from app.drawing.report_html import plan_figure, profile_figure
from app.drawing.rules import load_rules
from app.drawing.samples import DEFAULT_DIR, build_model
from app.infra.models import Bridge
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

ROOT = "/drawing/projects"
PROJECT = {"name": "Tuyến", "crs": "EPSG:5897", "design_speed_kmh": 100, "road_class": "cao_toc", "terrain": "dong_bang"}
EVIL = """x'"><script>alert(1)</script><svg onload=alert(2)>&amp;"""
SKETCH = {
    "source": "map", "points": [[105.8180, 21.0052], [105.8205, 21.0033], [105.8224, 21.0016]], "confirmed": True,
    "lanes": 2, "lane_width": 3.5, "z_start": 6.5, "z_end": 6.5,
    "profile": [{"sta": 120, "elev": 6.5, "curve_length": 40}, {"sta": 300, "elev": 14, "curve_length": 100},
                {"sta": 480, "elev": 6.5, "curve_length": 40}],
}
BRIDGE = {
    "id": "C1", "sta_from": 245, "ground_m": 6,
    "spans": [{"length": 30, "girder_type": EVIL, "deck_depth": 1.6}, {"length": 50, "girder_type": "Hộp", "deck_depth": 2}],
    "pier": {"type": EVIL, "along": 2, "across": 6}, "abutment": {"type": "Mố chữ U", "length": 4},
}


class Page(HTMLParser):
    """Đọc lại trang như trình duyệt: các thẻ kèm thuộc tính, và chữ."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.words: list[str] = []
        self.feed(text)
        self.text = " ".join(" ".join(self.words).split())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data: str) -> None:
        self.words.append(data)


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "ky-su", "contributor")
    make_user(db, "nguoi-xem", "viewer")
    with TestClient(create_app(settings)) as c:
        c.headers.update(login_headers(c, "ky-su"))
        yield c


def _project(client: TestClient, **changes: object) -> str:
    return f"{ROOT}/{client.post(ROOT, json={**PROJECT, **changes}).json()['id']}"


def _upload(client: TestClient, path: str, name: str = "tuyen_mau.xml", data: bytes | None = None, query: str = "") -> None:
    data = data or (DEFAULT_DIR / "tuyen_mau.xml").read_bytes()
    assert client.post(f"{path}/files{query}", files={"file": (name, data)}).status_code == 200
    assert client.post(path + "/process").status_code == 200


def _report(client: TestClient, path: str) -> Page:
    response = client.get(path + "/report.html")
    assert response.status_code == 200, response.text
    return Page(response.text)


def _assert_inert(page: Page) -> None:
    assert not {tag for tag, _ in page.tags} & {"script", "iframe", "img", "link", "object", "a", "form", "foreignobject"}
    for _, attrs in page.tags:
        assert not [k for k in attrs if k.startswith("on") or k in ("href", "src", "style", "xlink:href")]


def test_access_and_missing_results_match_the_neighbouring_endpoints(client: TestClient) -> None:
    path = _project(client)
    for project, status in ((path, 409), (f"{ROOT}/{'0' * 32}", 404), (f"{ROOT}/khong-co", 404)):
        assert client.get(project + "/report.html").status_code == status
        assert client.get(project + "/violations").status_code == status
    _upload(client, path)
    assert client.get(path + "/report.html", headers=login_headers(client, "nguoi-xem")).status_code == 200
    assert client.get(path + "/report.html", headers={"Authorization": ""}).status_code == 401


def test_policy_blocks_scripts_in_the_header_and_inside_the_file(client: TestClient) -> None:
    path = _project(client)
    _upload(client, path)
    response = client.get(path + "/report.html")
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    header = response.headers["content-security-policy"]
    assert "default-src 'none'" in header and "script-src" not in header and "unsafe" not in header
    # Mở bằng blob thì header mất, nên chính sách phải có trong tệp, trước thẻ style.
    page = Page(response.text)
    names = [tag for tag, _ in page.tags]
    meta = next(attrs for tag, attrs in page.tags if attrs.get("http-equiv") == "Content-Security-Policy")
    assert header.startswith(meta["content"])
    assert names.index("style") > [a for _, a in page.tags].index(meta)
    style = re.search("<style>(.*?)</style>", response.text, re.DOTALL)[1]
    assert f"'sha256-{b64encode(sha256(style.encode()).digest()).decode()}'" in meta["content"]
    assert "@page{size:A4" in style and "url(" not in style and "@import" not in style
    assert not re.search(r"https?://(?!www\.w3\.org/2000/svg)", response.text)


def test_user_text_cannot_become_markup(client: TestClient) -> None:
    path = _project(client, name=EVIL, road_class="do_thi", design_speed_kmh=40, terrain=EVIL)
    assert client.post(path + "/sketch", json=SKETCH).status_code == 200
    assert client.post(path + "/process").status_code == 200
    # Mã cầu xuất hiện cả trong chữ của SVG, người khai và loại dầm nằm trong bảng.
    declared = client.post(path + "/infra/bridge", json={**BRIDGE, "id": "<svg onload=x>\"'"})
    assert declared.status_code == 200, declared.text
    page = _report(client, path)
    _assert_inert(page)
    assert page.text.count(EVIL) >= 5  # tiêu đề thẻ, tên dự án, địa hình, loại dầm, trụ
    assert "Cầu <svg onload=x>\"'" in page.text
    assert [tag for tag, _ in page.tags].count("svg") == 2


def test_file_layer_and_legal_text_are_escaped(client: TestClient) -> None:
    doc = ezdxf.new()
    layer = "TIM' & 'ĐƯỜNG"  # bộ đọc DXF đã từ chối tên lớp có dấu < >
    doc.modelspace().add_line((594138, 2278933), (594638, 2278933), dxfattribs={"layer": layer})
    doc.modelspace().add_text("Theo TCVN 5729:2012 <script>alert(3)</script>")
    stream = StringIO()
    doc.write(stream)
    path = _project(client)
    _upload(client, path, "<img src=x onerror=alert(1)>.dxf", stream.getvalue().encode(),
            "?part=1&layer=" + quote(layer))
    page = _report(client, path)
    _assert_inert(page)
    assert "<img src=x onerror=alert(1)>.dxf" in page.text
    assert f"lớp {layer}" in page.text
    assert "bản vẽ không có số liệu trắc dọc" in page.text


def test_every_stored_string_is_escaped(client: TestClient, settings: Settings) -> None:
    """Không dựa vào bộ đọc phía trước: thay mọi chuỗi tự do trong kết quả đã lưu bằng chuỗi độc."""
    path = _project(client)
    _upload(client, path)
    folder = settings.data_dir / "drawing" / path.rsplit("/", 1)[1]
    stored = folder / (folder / "current").read_text() / "result.json"
    result = json.loads(stored.read_text(encoding="utf-8"))
    result["model"]["project"].update(name=EVIL, crs=EVIL, road_class=EVIL, terrain=EVIL)
    (folder / "project.json").write_text(json.dumps(result["model"]["project"]), encoding="utf-8")
    result["model"]["source"].update(file=EVIL, warnings=[EVIL, "H-RMIN " + EVIL])
    for v in result["violations"]:
        v.update(id=EVIL, title=EVIL, explanation=EVIL, citation=dict.fromkeys(("doc", "clause", "table"), EVIL))
        v["measured"]["unit"] = v["required"]["unit"] = v["required"]["op"] = EVIL
    for o in result["outcomes"]:
        o["reason"] = EVIL
    stored.write_text(json.dumps(result), encoding="utf-8")
    page = _report(client, path)
    _assert_inert(page)
    assert page.text.count(EVIL) > 80


def test_numbers_match_the_violations_api(client: TestClient) -> None:
    path = _project(client)
    _upload(client, path)
    violations = client.get(path + "/violations").json()
    page = _report(client, path)
    assert len(violations) == 8
    assert f"Có {len(violations)} phát hiện" in page.text
    # Mỗi số có đúng một vòng trên bình đồ và một trên trắc dọc; bảng cùng thứ tự với API.
    marks = [a["data-no"] for _, a in page.tags if a.get("class") == "marker"]
    assert marks == [str(n) for n in range(1, 9)] * 2
    assert re.findall(r"\b(V-\d{3}) · ([A-Z]-[A-Z]+)", page.text) == [(v["id"], v["rule_id"]) for v in violations]
    assert "180 m ≥ 450 m QCVN 117:2024/BGTVT; Mục 2.5.1" in page.text
    coverage = client.get(path + "/coverage").json()["outcomes"]
    assert all(o["rule_id"] in page.text for o in coverage)
    assert "Thiếu bảng siêu cao." in page.text


def test_header_records_what_was_run(client: TestClient) -> None:
    path = _project(client)
    _upload(client, path)
    run, revision = client.get(path + "/runs").json()[0], client.get(path + "/revisions").json()[0]
    text = _report(client, path).text
    for value in (run["params"]["rules_sha256"], revision["sha256"], revision["id"][:8], "tuyen_mau.xml", "Minh họa"):
        assert value in text
    assert "đã đổi sau lần chạy" not in text


def test_conclusion_is_honest_for_partial_and_unverified_rules(client: TestClient) -> None:
    path = _project(client)
    _upload(client, path)
    text = _report(client, path).text
    assert "Mới kiểm được một phần, chưa thể kết luận cho cả tuyến." in text
    assert "Kết quả chỉ để minh họa" in text
    # Thiếu dữ liệu thì không được ghi là không thấy vi phạm.
    assert "G-ROW Thân đường vượt ranh giới mặt bằng Không kiểm được" in text
    assert "G-CRS" in text and "Kiểm chưa đầy đủ" in text
    assert "Dự án chưa khai báo cầu." in text
    assert "đạt chuẩn" not in text.lower() and "hợp pháp" not in text.lower()


def test_road_class_without_rules_says_nothing_was_checked(client: TestClient) -> None:
    path = _project(client, road_class="duong_o_to", design_speed_kmh=60)
    _upload(client, path)
    text = _report(client, path).text
    assert "Chưa kiểm được: chưa có luật nào được đánh giá." in text
    assert "Danh sách trống không có nghĩa là thiết kế đạt." in text
    assert "Các luật áp dụng" not in text and "Mới kiểm được" not in text


def test_verified_by_is_trusted_only_for_the_rule_file_that_was_run(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _project(client)
    _upload(client, path)
    rules = [r.model_copy(update={"verified_by": "Chuyên gia thử"}) for r in load_rules(allow_unverified=True)]
    monkeypatch.setattr(report_html, "load_rules", lambda *_, **__: rules)
    assert "Chưa luật nào được người" not in _report(client, path).text
    monkeypatch.setattr(report_html.index, "rules_sha256", lambda *_: "f" * 64)
    text = _report(client, path).text
    assert "Chưa luật nào được người có chuyên môn xác minh" in text
    assert "Tệp luật trên máy chủ đã đổi sau lần chạy này" in text


def test_bridge_is_drawn_only_on_the_route_it_was_declared_on(client: TestClient) -> None:
    path = _project(client, road_class="do_thi", design_speed_kmh=40)
    assert client.post(path + "/sketch", json=SKETCH).status_code == 200
    assert client.post(path + "/process").status_code == 200
    assert client.post(path + "/infra/bridge", json=BRIDGE).status_code == 200
    page = _report(client, path)
    assert "Km 0+245 – Km 0+325 (dài 80 m)" in page.text
    assert "nhịp 2: 50 m, Hộp, cao 2 m" in page.text
    assert re.search(r"Người khai báo ky-su, \d\d/", page.text)
    decks = [a for t, a in page.tags if t == "polygon" and a["fill"] == "#d0d0d0"]
    assert len(decks) == 2

    assert client.post(path + "/sketch", json={**SKETCH, "z_end": 7}).status_code == 200
    assert client.post(path + "/process").status_code == 200
    page = _report(client, path)
    assert "Tuyến đã đổi sau khi khai báo cầu." in page.text
    assert not [a for t, a in page.tags if t == "polygon" and a["fill"] == "#d0d0d0"]


def _flyover(client: TestClient) -> str:
    path = _project(client, road_class="do_thi", design_speed_kmh=40)
    assert client.post(path + "/sketch", json=SKETCH).status_code == 200
    assert client.post(path + "/process").status_code == 200
    assert client.post(path + "/infra/bridge", json=BRIDGE).status_code == 200
    return path


def _obstacle(name: str, low: float | None, high: float | None) -> dict:
    """Ô vuông khoảng 20 m quanh giữa cầu, chắc chắn nằm dưới hoặc trên mặt cầu."""
    lon, lat, half = 105.82013, 21.00358, 0.0001
    ring = [[lon - half, lat - half], [lon + half, lat - half], [lon + half, lat + half], [lon - half, lat + half]]
    return {"id": name, "footprint": ring, "z_min": low, "z_max": high}


def test_clearance_result_is_printed_with_its_inputs(client: TestClient) -> None:
    path = _flyover(client)
    assert "Chưa kiểm giao cắt cho cầu hiện tại." in _report(client, path).text
    need = {"value_m": 4.5, "source": EVIL}
    body = {"use_site": False, "ground_m": 6, "required_clearance": need,
            "obstructions": [_obstacle("Xe " + EVIL, 6, 8), _obstacle("Cột", 6, 40), _obstacle("Chưa rõ", None, None)]}
    sent = client.post(path + "/clearance", json=body)
    assert sent.status_code == 200, sent.text
    assert sent.json()["saved"] is True and sent.json()["counts"]["intersects"] >= 1
    page = _report(client, path)
    counts = sent.json()["counts"]
    assert (f"{counts['intersects']} giao nhau, {counts['insufficient_data']} thiếu dữ liệu, "
            f"{counts['no_intersection']} không giao") in page.text
    assert "3 vật cản tự khai, không dùng gói hiện trạng" in page.text
    assert f"4,5 m, theo người kiểm nhập: {EVIL}" in page.text
    assert "chưa phải kết luận" in page.text
    # Chỗ giao nhau đứng đầu bảng.
    rows = re.findall(r"\((?:Vật cản tự khai)\) \S.*? (Giao nhau|Thiếu dữ liệu|Không giao)", page.text)
    order = ["Giao nhau", "Thiếu dữ liệu", "Không giao"]
    assert len(rows) == len(sent.json()["findings"]) and rows == sorted(rows, key=order.index)
    assert "script" not in {t for t, _ in page.tags}


def test_clearance_of_a_moved_or_replaced_bridge_is_not_printed(client: TestClient) -> None:
    path = _flyover(client)
    body = {"use_site": False, "ground_m": 6, "obstructions": [_obstacle("Cột", 6, 40)]}
    assert client.post(path + "/clearance", json=body).json()["counts"]["intersects"] >= 1
    assert "Người kiểm ky-su" in _report(client, path).text

    moved = {"kind": "two_anchors", "crs": "EPSG:5897", "local": [[0, 0], [1, 0]], "world": [[105.0, 21.0], [105.0000096, 21.0]],
             "tolerance_m": 1}
    placed = client.post(path + "/infra/placement", json=moved)
    assert placed.status_code == 200, placed.text
    text = _report(client, path).text
    assert "Cầu đã được đặt lại sau lần kiểm giao cắt gần nhất" in text and "Giao nhau" not in text

    assert client.post(path + "/clearance", json=body).status_code == 200
    assert "Người kiểm ky-su" in _report(client, path).text
    assert client.post(path + "/infra/bridge", json={**BRIDGE, "sta_from": 250}).status_code == 200
    text = _report(client, path).text
    assert "Chưa kiểm giao cắt cho cầu hiện tại." in text and "Người kiểm ky-su" not in text


def test_viewer_can_measure_but_not_change_the_report(client: TestClient) -> None:
    path = _flyover(client)
    sent = client.post(path + "/clearance", json={"use_site": False}, headers=login_headers(client, "nguoi-xem"))
    assert sent.status_code == 200, sent.text
    assert sent.json()["saved"] is False
    assert "Chưa kiểm giao cắt cho cầu hiện tại." in _report(client, path).text


def test_sight_result_is_printed_until_the_road_or_bridge_changes(client: TestClient) -> None:
    path = _project(client, road_class="do_thi", design_speed_kmh=80)
    assert client.post(path + "/sketch", json=SKETCH).status_code == 200
    assert client.post(path + "/process").status_code == 200
    assert "Chưa đo tầm nhìn." in _report(client, path).text
    given = {"eye_m": 1, "object_m": 0.1, "source": EVIL}
    viewer = login_headers(client, "nguoi-xem")
    assert client.post(path + "/sight", json=given, headers=viewer).status_code == 200
    assert "Chưa đo tầm nhìn." in _report(client, path).text  # người chỉ xem không đổi được báo cáo

    sent = client.post(path + "/sight", json=given).json()
    page = _report(client, path)
    _assert_inert(page)
    assert "Người đo ky-su, " in page.text and "100 m ở 80 km/h (QCVN 07-4:2023/BXD" in page.text
    assert f"Mắt 1 m, vật 0,1 m, theo người đo nhập: {EVIL}" in page.text
    assert "Bình đồ Chưa đủ dữ liệu." in page.text and "chưa phải kết luận tuân thủ" in page.text
    assert sent["profile"]["status"] == "short"
    shortest = f"{sent['profile']['available_min_m']:.1f} m".replace(".", ",")
    assert f"Trắc dọc Bị che. {sent['profile']['reason']} Chỗ ngắn nhất thấy được {shortest}." in page.text
    assert page.text.count("Theo chiều tuyến") + page.text.count("Ngược chiều tuyến") == len(sent["profile"]["stretches"])

    old = "Tuyến, cầu hoặc trị số đã đổi sau lần đo tầm nhìn gần nhất"
    assert client.post(path + "/infra/bridge", json=BRIDGE).status_code == 200  # thêm cầu
    page = _report(client, path)
    assert old in page.text and "Người đo" not in page.text and "Bị che" not in page.text
    assert client.post(path + "/sight", json={}).status_code == 200
    page = _report(client, path)
    assert old not in page.text and "Không nhập, nên không đo được trên trắc dọc" in page.text
    assert client.post(path + "/sketch", json={**SKETCH, "z_end": 7}).status_code == 200  # tuyến khác, cầu còn theo tuyến cũ
    assert client.post(path + "/process").status_code == 200
    assert old in _report(client, path).text


def test_obstruction_in_the_sight_zone_is_printed(client: TestClient) -> None:
    path = _project(client, road_class="do_thi", design_speed_kmh=80)
    (x0, y0), (x1, y1) = ends = [SKETCH["points"][0], SKETCH["points"][-1]]
    assert client.post(path + "/sketch", json={**SKETCH, "points": ends}).status_code == 200
    assert client.post(path + "/process").status_code == 200
    x, y, d = (x0 + x1) / 2, (y0 + y1) / 2, 2e-5
    ring = [[x - d, y - d], [x + d, y - d], [x + d, y + d], [x - d, y + d]]
    hiding = client.post(path + "/sight", json={"obstructions": [{"id": EVIL, "footprint": ring}]}).json()["plan"]["hiding"]
    assert hiding
    page = _report(client, path)
    _assert_inert(page)
    assert "Bình đồ Có thể bị che." in page.text
    assert page.text.count(f"{EVIL} (bên ") == len(hiding) and "có thể bị che)" in page.text


def test_signature_cells_are_blank(client: TestClient) -> None:
    path = _project(client)
    _upload(client, path)
    text = client.get(path + "/report.html").text
    section = text[text.index('class="sign"'):]
    assert re.findall("<td>(.*?)</td>", section) == [""] * 6


# --- Hình: vị trí tính tay ----------------------------------------------------------------------------------------


def _violation(low: float, high: float) -> Violation:
    return Violation(
        id="V-001", rule_id="H-RMIN", title="Thử", severity="high", sta_from=low, sta_to=high,
        measured=Measurement(value=1, unit="m"), required=Requirement(value=2, unit="m", op=">="),
        citation=Citation(doc="", clause="", table=""), geometry=LineString(type="LineString", coordinates=[]),
        explanation="", confidence="needs_review",
    )


def _bar(page: Page) -> tuple[float, float]:
    attrs = next(a for t, a in page.tags if t == "rect" and "data-bar" in a)
    return float(attrs["x"]), float(attrs["width"])


def test_profile_marks_sit_at_the_right_station() -> None:
    """Trục từ x = 16 mm tới 171 mm. Tuyến mẫu dài 5000 m nên mỗi mét là 155/5000 = 0,031 mm."""
    page = Page(profile_figure(build_model(), [_violation(800, 890)], [], None))
    # 16 + 800 × 0,031 = 40,80; rộng 90 × 0,031 = 2,79; tâm 16 + 845 × 0,031 = 42,195.
    assert _bar(page) == pytest.approx((40.80, 2.79), abs=0.006)
    circle = next(a for t, a in page.tags if t == "circle")
    assert float(circle["cx"]) == pytest.approx(42.195, abs=0.006)


def test_profile_axis_starts_at_the_first_station() -> None:
    road = build_model()
    for e in road.alignment.horizontal:
        e.sta_start += 1000
    for p in road.alignment.vertical:
        p.sta += 1000
    road.alignment.start_station += 1000
    # Lý trình 1000 nằm ở mép trái; 3500 ở giữa: 16 + 2500 × 0,031 = 93,5.
    assert _bar(Page(profile_figure(road, [_violation(3500, 4500)], [], None))) == pytest.approx((93.5, 31.0), abs=0.006)


def test_profile_height_follows_the_stated_exaggeration() -> None:
    """Cao độ mẫu từ 12 m tới 48 m, phóng đại 20 lần: 36 m × 20 × 0,031 = 22,32 mm."""
    page = Page(profile_figure(build_model(), [], [], None))
    assert "Phóng đại đứng 20 lần" in page.text
    route = [a["d"] for t, a in page.tags if t == "path"][-1]
    ys = [float(pair.split()[1]) for pair in route[1:].split("L")]
    assert ys[0] - ys[-1] == pytest.approx(22.32, abs=0.02)


def test_plan_scale_bar_and_north() -> None:
    page = Page(plan_figure(build_model(), [_violation(800, 890)], []))
    route = next(a["d"] for t, a in page.tags if t == "path" and a["stroke-width"] == "0.55")
    points = [tuple(map(float, pair.split())) for pair in route[1:].split("L")]
    # Đầu và cuối tuyến nằm ngang, chiếm đúng 150 mm.
    assert points[0][1] == pytest.approx(points[-1][1], abs=0.02)
    assert points[-1][0] - points[0][0] == pytest.approx(150, abs=0.02)
    # Tuyến mẫu đi về hướng Đông Bắc nhẹ, xoay cho nằm ngang thì Bắc nghiêng sang phải và vẫn hướng lên.
    head = next(a["points"] for t, a in page.tags if t == "polygon").split()[0].split(",")
    assert float(head[0]) > 169.5 and float(head[1]) < 8.5


def test_many_findings_are_counted_when_they_do_not_fit() -> None:
    violations = [_violation(100, 4900) for _ in range(120)]
    page = Page(profile_figure(build_model(), violations, [], None))
    assert "Còn 106 phát hiện không đủ chỗ vẽ" in page.text
    plan = Page(plan_figure(build_model(), violations, []))
    drawn = sum(a.get("class") == "marker" for _, a in plan.tags)
    missing = re.search(r"Không đủ chỗ ghi số ([\d, ]+);", plan.text)
    assert drawn + len(missing[1].split(",")) == 120


def test_bridge_outside_the_profile_does_not_break_the_figure() -> None:
    bridge = Bridge(id="C", alignment_id="A1", sta_from=9000, sta_to=9030, spans=[{"length": 30, "girder_type": "T"}])
    assert "<svg" in profile_figure(build_model(), [], [bridge], 5)


def test_declared_surface_travels_from_the_project_to_the_report(client: TestClient) -> None:
    path = _project(client, road_class="do_thi", design_speed_kmh=40, surface="be_tong", street="khu_vuc")
    assert client.post(path + "/sketch", json={**SKETCH, "crown_pct": 3}).status_code == 200
    assert client.post(path + "/process").status_code == 200
    rows = client.get(path + "/violations").json()
    [found] = [v for v in rows if v["rule_id"] == "X-FALL-DT"]
    assert (found["measured"]["value"], found["required"]["value"], found["confidence"]) == (3, 2.5, "needs_review")
    text = client.get(path + "/report.html").text
    assert "Cấp đường đô thị" in text and "đường khu vực" in text
    assert "Loại mặt đường" in text and "bê tông nhựa, bê tông xi măng" in text
