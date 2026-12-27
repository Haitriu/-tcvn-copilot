"""Số làn (Bảng 3) và dải phân cách giữa (mục 2.2.3.2.2) theo cấp đường của QCVN 07-4:2023/BXD, CCR-026."""

import json
import re

import pytest
from app.drawing.checks import evaluate
from app.drawing.models import STREETS, RoadModel, SectionElement, Violation
from app.drawing.review_sheet import build
from app.drawing.rules import RULES_DIR

from tests.test_drawing_urban_rules import _model, _rules

# Chép độc lập từ ảnh trang 52: tốc độ thiết kế và số làn xe 2 chiều của từng loại đường.
_TABLE = {
    "cao_toc_do_thi": ((100, 80, 60), 4), "truc_chinh": ((100, 80, 60), 4), "chinh_do_thi": ((100, 80, 60), 4),
    "lien_khu_vuc": ((80, 60), 4), "chinh_khu_vuc": ((60, 50), 4), "khu_vuc": ((50, 40), 2),
    "phan_khu_vuc": ((40,), 2), "nhom_nha_o": ((20, 30), 2),
}


def _road(street: str | None, speed: int, *sections: list[tuple]) -> RoadModel:
    """Mỗi mặt cắt dài 100 m, mặt cắt cuối dài tới hết tuyến, ghi bằng (tên, phía, số làn, bề rộng)."""
    model = _model(speed)
    model.project.street = street
    base = model.typical_sections[0]
    model.typical_sections = [
        base.model_copy(update={"sta_from": i * 100, "sta_to": i * 100 + 100, "elements": [
            SectionElement(name=n, side=side, count=c, width=w) for n, side, c, w in parts]})
        for i, parts in enumerate(sections)
    ]
    if sections:
        model.typical_sections[-1].sta_to = 5000  # tới cuối tuyến
    return model


def _lanes(count: int | None, side: str = "both") -> tuple:
    return ("lan_xe", side, count, 3.75)


def _median(width: float) -> tuple:
    return ("dai_phan_cach", "center", None, width)


def _check(model: RoadModel, rule: str) -> tuple[str, str, list[Violation]]:
    result = evaluate(model, [_rules()[rule]])
    [outcome] = result.outcomes
    return outcome.status, outcome.reason, result.violations


def test_thresholds_match_the_page_and_the_copied_table() -> None:
    assert set(_TABLE) == set(STREETS)
    rules = _rules()
    for speed, spec in rules["X-COUNT-DT"].thresholds.items():
        assert spec == {k: n for k, (speeds, n) in _TABLE.items() if int(speed) in speeds}, speed
    for spec in rules["X-MEDIAN-DT"].thresholds.values():
        assert spec == {k: {"from_lanes": 4, "min": 2} for k in ("truc_chinh", "chinh_do_thi", "lien_khu_vuc")}
    tables = json.loads((RULES_DIR.parent / "data/phap-ly/bang-qcvn-07-4.json").read_text("utf-8"))
    rows = next(t["rows"] for t in tables if t["title"].startswith("Bảng 3"))[1:]
    copied: dict[str, tuple[set[int], int]] = {}
    for _, name, speeds, lanes, *_ in rows:
        if speeds != "–":
            copied.setdefault(re.sub(r"^\d+\. ", "", name).lower(), (set(), int(lanes)))[0].update(map(int, speeds.split(", ")))
    assert copied == {STREETS[k]: (set(speeds), n) for k, (speeds, n) in _TABLE.items()}


def test_lanes_are_counted_over_both_directions() -> None:
    assert _check(_road("truc_chinh", 60, [_lanes(2)]), "X-COUNT-DT")[0] == "pass"
    assert _check(_road("truc_chinh", 60, [_lanes(1, "left"), _lanes(3, "right")]), "X-COUNT-DT")[0] == "pass"
    status, _, [found] = _check(_road("truc_chinh", 60, [_lanes(2)], [_lanes(1, "left"), _lanes(2, "right")]), "X-COUNT-DT")
    assert (status, found.measured.value, found.required.value) == ("fail", 3, 4)
    assert (found.sta_from, found.sta_to) == (100, 5000) and "cả hai chiều" in found.explanation
    assert _check(_road("khu_vuc", 50, [_lanes(1)]), "X-COUNT-DT")[0] == "pass"
    assert _check(_road("chinh_khu_vuc", 50, [_lanes(1)]), "X-COUNT-DT")[0] == "fail"


@pytest.mark.parametrize("rule", ["X-COUNT-DT", "X-MEDIAN-DT"])
def test_unknown_class_lane_count_or_one_way_is_not_a_pass(rule: str) -> None:
    good = [_lanes(2), _median(2)]
    assert _check(_road("truc_chinh", 60, good), rule)[0] == "pass"
    status, reason, _ = _check(_road(None, 60, good), rule)
    assert status == "insufficient_data" and "Chưa khai cấp đường" in reason
    status, reason, _ = _check(_road("truc_chinh", 60, good, [_lanes(None), _median(2)]), rule)
    assert status == "insufficient_data" and "từ 100 đến 5000 m chưa khai số làn" in reason
    status, reason, _ = _check(_road("truc_chinh", 60, [_lanes(4, "center")]), rule)
    assert status == "insufficient_data" and "một chiều" in reason
    assert _check(_road("truc_chinh", 60), rule)[0] == "insufficient_data"


def test_speed_outside_the_table_asks_to_review_instead_of_guessing() -> None:
    status, reason, _ = _check(_road("truc_chinh", 40, [_lanes(1)]), "X-COUNT-DT")
    assert status == "insufficient_data" and "40 km/h cho đường trục chính đô thị" in reason


def test_median_is_required_from_four_lanes_on_urban_level_roads() -> None:
    assert _check(_road("lien_khu_vuc", 60, [_lanes(2), _median(2)]), "X-MEDIAN-DT")[0] == "pass"
    status, _, [found] = _check(_road("lien_khu_vuc", 60, [_lanes(2), _median(1.9)]), "X-MEDIAN-DT")
    assert (status, found.measured.value, found.required.value) == ("fail", 1.9, 2) and "4 làn xe" in found.explanation
    # Chưa khai thì chưa biết là thiếu thật hay quên khai.
    status, reason, _ = _check(_road("lien_khu_vuc", 60, [_lanes(2), _median(2)], [_lanes(2)]), "X-MEDIAN-DT")
    assert status == "insufficient_data" and "từ 100 đến 5000 m có 4 làn xe mà chưa khai dải phân cách" in reason
    # Đoạn dưới 4 làn không bị đòi, đoạn 4 làn vẫn xét.
    for narrow in ([_lanes(1), _median(1)], [_lanes(1)]):
        assert _check(_road("truc_chinh", 60, narrow, [_lanes(2), _median(2)]), "X-MEDIAN-DT")[0] == "pass"


def test_median_rule_says_when_it_does_not_apply() -> None:
    status, reason, _ = _check(_road("truc_chinh", 60, [_lanes(1), _median(1)]), "X-MEDIAN-DT")
    assert status == "not_applicable" and "Đường có 2 làn xe" in reason
    status, reason, _ = _check(_road("chinh_khu_vuc", 60, [_lanes(2)]), "X-MEDIAN-DT")
    assert status == "not_applicable" and "đường chính khu vực" in reason
    # Đường cao tốc đô thị có mục riêng, không ghi bề rộng: chưa biết, không phải miễn.
    status, reason, _ = _check(_road("cao_toc_do_thi", 80, [_lanes(2), _median(1)]), "X-MEDIAN-DT")
    assert status == "insufficient_data" and "mục riêng" in reason


def test_tapered_median_is_measured_at_its_narrowest() -> None:
    model = _road("truc_chinh", 60, [_lanes(2), _median(3)])
    model.typical_sections[0].elements[1].width_end = 1.5
    assert _check(model, "X-MEDIAN-DT")[2][0].measured.value == 1.5


def test_review_sheet_names_the_road_classes() -> None:
    sheet = build()
    assert "50 km/h: đường chính khu vực: 4; đường khu vực: 2" in sheet
    assert "đường trục chính đô thị: khi số làn từ 4; tối thiểu 2" in sheet
