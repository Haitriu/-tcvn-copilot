"""Cấp công trình theo Thông tư 34/2026/TT-BXD: đúng ngưỡng của bảng, thiếu số liệu thì nói thiếu."""

from datetime import UTC, date, datetime

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.dossier import Saved, build
from app.drawing.grade import Table, road_grade, table
from app.drawing.samples import DEFAULT_DIR, build_model
from app.drawing.section_input import SectionInput, section_of
from app.infra.declare import BridgeForm, declare
from app.infra.grade import bridge_grade, grade_report
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user
from tests.test_drawing_legal import PROJECT, ROOT

AT = date(2026, 12, 24)


@pytest.mark.parametrize(("key", "grades"), [
    ("highway_speed", {120: "db", 100: "I", 80: "II", 60: "III", 40: "IV", 30: "IV", 90: None, 70: None}),
    ("urban_speed", {100: "db", 80: "I", 60: "II", 50: "II", 40: "III", 30: "IV", 20: "IV", 70: None, 35: None, 15: None}),
    ("urban_lanes", {10: "I", 8: "I", 6: "II", 4: "III", 2: "III", 1: "IV", 3: None, 7: None}),
    ("bridge_span", {150.1: "db", 150: "I", 100.1: "I", 100: "II", 42.1: "II", 42: "III", 25.1: "III", 25: "IV", 5: "IV"}),
    ("bridge_pier", {75.1: "db", 75: "I", 30: "I", 29.9: "II", 15: "II", 14.9: "III", 6: "III", 5.9: "IV"}),
])
def test_thresholds_match_the_circular(key: str, grades: dict[float, str | None]) -> None:
    assert {v: table().criteria[key].grade(v) for v in grades} == grades


def test_table_rows_must_go_from_high_to_low() -> None:
    raw = table().model_dump(by_alias=True)
    raw["criteria"]["bridge_span"]["rows"].reverse()
    with pytest.raises(ValidationError, match="cấp cao xuống"):
        Table.model_validate(raw)


def _road(road_class: str, speed: float, lanes: int | None = 2, length: float | None = None):
    road = build_model(clean=True).model_copy(deep=True)
    road.project.road_class, road.project.design_speed_kmh = road_class, speed
    total = sum(e.length for e in road.alignment.horizontal)
    road.typical_sections = [section_of(SectionInput(lanes=lanes or 1, lane_width=3.5), 0, 0, total)]
    if lanes is None:
        road.typical_sections[0].elements[0].count = None
    if length is not None:
        road.alignment.horizontal = [road.alignment.horizontal[0].model_copy(update={"length": length})]
    return road


def test_expressway_is_never_below_grade_two_and_always_listed() -> None:
    assert (road_grade(_road("cao_toc", 120)).grade, road_grade(_road("cao_toc", 60)).grade) == ("db", "II")
    unknown = road_grade(_road("cao_toc", 90))
    assert unknown.grade is None and not unknown.complete and unknown.major is True
    assert "không có dòng cho tốc độ thiết kế 90" in " ".join(unknown.notes)
    assert road_grade(_road("khac", 60)) is None


def test_urban_road_takes_the_higher_criterion_and_drops_one_grade_when_short() -> None:
    assert road_grade(_road("do_thi", 40, 2, 1001)).grade == "III"
    assert road_grade(_road("do_thi", 40, 3, 1001)).grade == "II"  # 6 làn hai chiều
    short = road_grade(_road("do_thi", 40, 3, 1000))
    assert (short.grade, short.major) == ("III", False) and "1.000 m" in " ".join(short.notes)
    assert road_grade(_road("do_thi", 20, 2, 500)).grade == "IV"  # đã thấp nhất thì không hạ nữa


def test_missing_lane_count_is_a_lower_bound_not_an_answer() -> None:
    result = road_grade(_road("do_thi", 40, None, 2000))
    assert result.grade_text == "ít nhất cấp III" and result.major is None


FOOTING = {"along": 5, "across": 7.6, "depth": 2, "cover": 1}


def _bridge(span: float, pier_height: float | None, foundation: dict | None = FOOTING):
    """Cầu ba nhịp bằng nhau; `pier_height` tính từ đáy bệ tới đỉnh trụ. None: không khai cao độ đất nền."""
    road = _road("cao_toc", 100)
    for point in road.alignment.vertical:
        point.elev, point.curve_length = 100, None
    below = foundation["cover"] + foundation["depth"] if foundation else 0
    ground = None if pier_height is None else 100 - 2 - (pier_height - below)
    form = BridgeForm.model_validate({
        "id": "C1", "sta_from": 200, "ground_m": ground, "assumed": True,
        "spans": [{"length": span, "deck_depth": 2, "girder_type": "Dầm hộp"}] * 3,
        "pier": {"type": "Trụ đặc", "along": 1.8, "across": 5, "foundation": foundation},
        "abutment": {"type": "Mố", "length": 3},
    })
    infra, _ = declare(road, form, note="test")
    return infra, infra.structures[0], ground


def test_example_10_of_the_circular() -> None:
    """Ví dụ 10, trang 52: nhịp 40 m (cấp III), trụ cao 20 m (cấp II) thì cầu là cấp II."""
    result = bridge_grade(*_bridge(40, 20))
    assert (result.grade, result.complete, result.major) == ("II", True, True)
    assert result.reasons == ["nhịp lớn nhất 40 m: cấp III", "chiều cao trụ 20 m: cấp II"]


def test_pier_height_starts_at_the_bottom_of_the_footing() -> None:
    assert bridge_grade(*_bridge(40, 15)).grade == "II"
    low = bridge_grade(*_bridge(40, 14.5))
    assert (low.grade, low.major) == ("III", False)
    piles = {"rows": 2, "columns": 3, "spacing": 2.5, "diameter": 1, "length": 30}
    assert bridge_grade(*_bridge(40, 14.5, FOOTING | {"piles": piles})).grade == "III"  # cọc không tính


def test_bridge_without_ground_or_footing_is_only_a_lower_bound() -> None:
    no_ground = bridge_grade(*_bridge(40, None))
    assert no_ground.grade_text == "ít nhất cấp III" and no_ground.major is None
    no_footing = bridge_grade(*_bridge(40, 14.5, None))
    assert no_footing.grade_text == "ít nhất cấp III" and no_footing.major is None
    assert bridge_grade(*_bridge(50, None)).major is True  # riêng nhịp đã đủ cấp II


def test_longest_span_and_tallest_pier_decide() -> None:
    infra, bridge, ground = _bridge(40, 14)
    bridge.spans[1].length = 43
    assert bridge_grade(infra, bridge, None).reasons == ["nhịp lớn nhất 43 m: cấp II"]
    infra, bridge, ground = _bridge(40, 14)
    first, second = (p.sta for p in bridge.piers)
    vertical = infra.alignments[0].alignment.vertical
    vertical[0].elev, vertical[-1].elev = 100, 100
    vertical[:] = [vertical[0], vertical[0].model_copy(update={"sta": first}),
                   vertical[0].model_copy(update={"sta": second, "elev": 103}), vertical[-1]]
    assert bridge_grade(infra, bridge, ground).reasons[-1] == "chiều cao trụ 17 m: cấp II"


def test_report_needs_a_model_and_the_circular_in_force() -> None:
    infra, _, ground = _bridge(50, 20)
    assert grade_report(None, None, None, AT) is None
    assert grade_report(None, infra, ground, date(2026, 6, 30)) is None
    assert [i.name for i in grade_report(_road("cao_toc", 100), infra, ground, date(2026, 7, 1)).items] == ["Đường cao tốc", "Cầu C1"]


def _saved(major: str) -> Saved:
    return Saved(answers={"major": major}, marks={}, version="1", updated_at=datetime.now(UTC), updated_by="ky-su")


def test_dossier_suggests_but_never_answers() -> None:
    infra, _, ground = _bridge(50, 20)
    grades = grade_report(None, infra, ground, AT)
    fresh = build(None, AT, grades)
    assert fresh.suggested == {"major": "co"} and fresh.answers["major"] == "unknown"
    denied = build(_saved("khong"), AT, grades)
    assert not denied.suggested and any("Hãy xem lại câu trả lời" in w for w in denied.warnings)
    agreed = build(_saved("co"), AT, grades)
    assert not agreed.suggested and not any("Hãy xem lại" in w for w in agreed.warnings)
    infra, _, ground = _bridge(20, 10)
    small = build(None, AT, grade_report(None, infra, ground, AT))
    unclear = build(None, AT, grade_report(None, infra, None, AT))
    assert unclear.grades.items[0].major is None and unclear.suggested == {}
    assert small.suggested == {}  # cấp thấp không đủ để trả lời "không": có thể còn công trình khác


def test_api_and_report_show_the_grade(settings: Settings, db: Session) -> None:
    make_user(db, "ky-su", "contributor")
    with TestClient(create_app(settings)) as client:
        headers = login_headers(client, "ky-su")
        key = client.post(ROOT, headers=headers, json=PROJECT).json()["id"]
        url = f"{ROOT}/{key}/legal-dossier"
        assert client.get(url, headers=headers).json()["grades"] is None
        data = (DEFAULT_DIR / "tuyen_mau.xml").read_bytes()
        client.post(f"{ROOT}/{key}/files", headers=headers, files={"file": ("tuyen_mau.xml", data)}).raise_for_status()
        client.post(f"{ROOT}/{key}/process", headers=headers).raise_for_status()
        body = client.get(url, headers=headers).json()
        assert body["grades"]["items"][0]["name"] == "Đường cao tốc" and body["suggested"] == {"major": "co"}
        assert client.get(url + "?at=2026-06-30", headers=headers).json()["grades"] is None
        saved = client.put(url, headers=headers, json={"answers": {"major": "khong"}, "marks": {}}).json()
        assert saved["grades"] and any("Hãy xem lại" in w for w in saved["warnings"])
        page = client.get(f"{ROOT}/{key}/report.html", headers=headers).text
        assert "Cấp công trình tính từ mô hình" in page and "34/2026/TT-BXD" in page
        assert client.get(f"{ROOT}/{key}/report.xlsx", headers=headers).status_code == 200
