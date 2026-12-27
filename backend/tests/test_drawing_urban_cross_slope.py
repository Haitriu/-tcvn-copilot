"""Dốc dọc ở cong nhỏ (Bảng 2) và dốc ngang phần xe chạy (Bảng 5) của QCVN 07-4:2023/BXD, CCR-025."""

import json

import pytest
from app.drawing.checks import Evaluation, evaluate
from app.drawing.models import SURFACES, Arc, Line, RoadModel, Superelevation, VerticalPoint
from app.drawing.optimize import propose_variants
from app.drawing.review_sheet import build
from app.drawing.rules import RULES_DIR, load_rules, rules_path
from pydantic import ValidationError

from tests.test_drawing_urban_rules import _model, _rules

# Chép độc lập từ ảnh trang 51 và 54 của quy chuẩn.
_REDUCE = {"45": 1.0, "30": 1.5, "25": 2.0, "20": 2.5, "15": 3.0}
_SLOPES = {"be_tong": (1.5, 2.5), "be_tong_lap_ghep": (2, 3), "nhua_khac": (2, 3), "lat_da": (2, 3), "da_dam": (2.5, 3.5)}


def _outcome(result: Evaluation, rule: str) -> tuple[str, str]:
    return next((o.status, o.reason) for o in result.outcomes if o.rule_id == rule)


def _check(model: RoadModel, rule: str) -> Evaluation:
    return evaluate(model, [_rules()[rule]])


def _bend(radius: float, points: list[tuple[float, float, float | None]], *, speed: int = 20) -> RoadModel:
    """Thẳng 0–100, cung 100–130, thẳng 130–230."""
    model = _model(speed)
    model.alignment.horizontal = [
        Line(type="line", sta_start=0, length=100, start=(500000, 2300000), bearing_deg=0),
        Arc(type="arc", sta_start=100, length=30, radius=radius, dir="left"),
        Line(type="line", sta_start=130, length=100, start=(500000, 2300200), bearing_deg=0),
    ]
    model.alignment.vertical = [VerticalPoint(sta=s, elev=z, curve_length=c) for s, z, c in points]
    return model


def test_thresholds_match_both_the_page_and_the_copied_tables() -> None:
    rules = _rules()
    grades = rules["V-GMAX-DT"].thresholds
    for speed, spec in rules["V-GCURVE-DT"].thresholds.items():
        assert spec == {"max": grades[speed], "reduce": _REDUCE}
    for spec in rules["X-FALL-DT"].thresholds.values():
        assert spec == {k: {"min": a, "max": b} for k, (a, b) in _SLOPES.items()}
    assert set(_SLOPES) == set(SURFACES)
    tables = json.loads((RULES_DIR.parent / "data/phap-ly/bang-qcvn-07-4.json").read_text("utf-8"))
    rows = {t["title"].split(" —")[0]: t["rows"] for t in tables if "rows" in t}
    number = lambda text: float(text.replace(",", "."))
    assert {head.split("≤ ")[1]: number(v) for head, v in zip(rows["Bảng 2"][0][1:], rows["Bảng 2"][1][1:], strict=True)} == _REDUCE
    assert [(number(r[1]), number(r[2])) for r in rows["Bảng 5"][1:]] == list(_SLOPES.values())


# Dốc cho phép ở 20 km/h là 9 %, trừ phần giảm theo bán kính.
@pytest.mark.parametrize(("radius", "limit"), [(15, 6), (15.1, 6.5), (20, 6.5), (25, 7), (30, 7.5), (30.1, 8), (45, 8)])
def test_small_curves_lower_the_steepest_grade(radius: float, limit: float) -> None:
    level = lambda grade: [(0.0, 0.0, None), (230.0, 2.3 * grade, None)]
    assert _outcome(_check(_bend(radius, level(limit)), "V-GCURVE-DT"), "V-GCURVE-DT")[0] == "pass"
    [found] = _check(_bend(radius, level(limit + 0.1)), "V-GCURVE-DT").violations
    assert (found.sta_from, found.sta_to, found.required.value) == (100, 130, limit)
    assert found.measured.value == pytest.approx(limit + 0.1) and "phải giảm" in found.explanation


def test_curves_wider_than_45_m_keep_the_normal_limit() -> None:
    steep = [(0.0, 0.0, None), (230.0, 23 * 0.89, None)]
    assert not _check(_bend(45.1, steep), "V-GCURVE-DT").violations and _check(_bend(45, steep), "V-GCURVE-DT").violations


def test_only_the_grade_inside_the_curve_counts() -> None:
    # Dốc 9 % hết trước cung, trong cung phẳng.
    before = [(0.0, 0.0, None), (100.0, 9.0, None), (230.0, 9.0, None)]
    assert not _check(_bend(15, before), "V-GCURVE-DT").violations
    # Dốc xuống 9 % nằm gọn bên trong cung, hai đầu cung phẳng.
    inside = [(0.0, 9.0, None), (110.0, 9.0, None), (120.0, 8.1, None), (230.0, 8.1, None)]
    [found] = _check(_bend(15, inside), "V-GCURVE-DT").violations
    assert found.measured.value == pytest.approx(9)
    # Đường cong đứng 90–170: ở cuối cung (130) mới dốc 4,5 %, dù dốc sau đó là 9 %.
    easing = [(0.0, 0.0, None), (130.0, 0.0, 80.0), (230.0, 9.0, None)]
    assert not _check(_bend(15, easing), "V-GCURVE-DT").violations
    # Đỉnh nằm trong cung nhưng đoạn dốc 9 % chỉ bắt đầu hoặc kết thúc ngoài cung: trong cung nhiều nhất 5,625 %.
    for points in ([(0.0, 0.0, None), (120.0, 0.0, 80.0), (230.0, 9.9, None)],
                   [(0.0, 9.9, None), (110.0, 0.0, 80.0), (230.0, 0.0, None)]):
        assert not _check(_bend(15, points), "V-GCURVE-DT").violations
    # Cùng dạng đó mà dốc 10 % (trong cung 6,25 %) thì sai.
    [found] = _check(_bend(15, [(0.0, 0.0, None), (120.0, 0.0, 80.0), (230.0, 11.0, None)]), "V-GCURVE-DT").violations
    assert found.measured.value == pytest.approx(6.25)


def test_missing_curve_or_profile_is_not_a_pass() -> None:
    model = _bend(15, [])
    assert _outcome(_check(model, "V-GCURVE-DT"), "V-GCURVE-DT") == ("insufficient_data", "Thiếu trắc dọc.")
    model = _bend(15, [(0.0, 0.0, None), (230.0, 0.0, None)])
    model.alignment.horizontal = [
        Line(type="line", sta_start=0, length=100, start=(500000, 2300000), bearing_deg=0),
        Line(type="line", sta_start=100, length=100, start=(500000, 2300100), bearing_deg=30),
    ]
    assert _outcome(_check(model, "V-GCURVE-DT"), "V-GCURVE-DT")[0] == "insufficient_data"


def _sloped(surface: str | None, *slopes: float | None) -> RoadModel:
    model = _model(40)
    model.project.surface = surface
    base = model.typical_sections[0]
    lane = next(e for e in base.elements if e.name == "lan_xe")
    others = [e for e in base.elements if e.name != "lan_xe"]
    model.typical_sections = [
        base.model_copy(update={"sta_from": i * 100, "sta_to": i * 100 + 100,
                                "elements": [lane.model_copy(update={"slope_pct": s}), *others]})
        for i, s in enumerate(slopes)
    ]
    model.typical_sections[-1].sta_to = 5000
    return model


@pytest.mark.parametrize("surface", _SLOPES)
def test_cross_slope_range_depends_on_the_surface(surface: str) -> None:
    low, high = _SLOPES[surface]
    for slope in (low, high, -low, -high):
        assert _outcome(_check(_sloped(surface, slope), "X-FALL-DT"), "X-FALL-DT")[0] == "pass"
    [shallow] = _check(_sloped(surface, -(low - 0.1)), "X-FALL-DT").violations
    assert (shallow.required.op, shallow.required.value) == (">=", low)
    [steep] = _check(_sloped(surface, high + 0.1), "X-FALL-DT").violations
    assert (steep.required.op, steep.required.value) == ("<=", high)


def test_cross_slope_needs_the_surface_and_every_section() -> None:
    status, reason = _outcome(_check(_sloped(None, -2), "X-FALL-DT"), "X-FALL-DT")
    assert status == "insufficient_data" and "loại mặt đường" in reason
    status, reason = _outcome(_check(_sloped("be_tong", -2, None), "X-FALL-DT"), "X-FALL-DT")
    assert status == "insufficient_data" and "từ 100 đến 5000 m" in reason
    # Đoạn đã khai mà sai thì vẫn báo sai.
    [found] = _check(_sloped("be_tong", None, -4), "X-FALL-DT").violations
    assert (found.sta_from, found.sta_to) == (100, 5000)
    bare = _sloped("be_tong", -2)
    bare.typical_sections[0].elements = [e for e in bare.typical_sections[0].elements if e.name != "lan_xe"]
    assert _outcome(_check(bare, "X-FALL-DT"), "X-FALL-DT")[0] == "insufficient_data"


def test_superelevation_does_not_count_as_cross_slope() -> None:
    model = _sloped("be_tong", -2)
    model.alignment.superelevation = [Superelevation(sta=0, left_pct=-6, right_pct=6)]
    assert _outcome(_check(model, "X-FALL-DT"), "X-FALL-DT")[0] == "pass"


def test_surface_is_optional_and_only_from_the_list() -> None:
    project = _model(40).project
    assert project.surface is None
    with pytest.raises(ValidationError):
        type(project).model_validate({**project.model_dump(), "surface": "nhung"})


def test_the_optimizer_can_flatten_a_small_curve() -> None:
    model = _bend(45, [(0.0, 0.0, None), (100.0, 8.5, None), (130.0, 11.05, None), (230.0, 11.05, None)], speed=20)
    rules = [r for r in load_rules(rules_path("do_thi"), allow_unverified=True) if r.id in {"V-GCURVE-DT", "V-GMAX-DT"}]
    assert [v.rule_id for v in evaluate(model, rules).violations] == ["V-GCURVE-DT"]
    variants = propose_variants(model, rules, budget=150)
    assert variants and variants[0].fail_count_after == 0


def test_review_sheet_explains_the_new_numbers() -> None:
    sheet = build()
    assert "20 km/h: tối đa 9; R tới 15 m giảm 3; R tới 20 m giảm 2,5" in sheet
    assert "mặt đá dăm, cấp phối: từ 2,5 đến 3,5" in sheet
