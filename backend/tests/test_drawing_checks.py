import json
from math import sqrt

import pytest
from app.drawing.checks import run_checks
from app.drawing.geometry import point_at
from app.drawing.models import Spiral, Superelevation, VerticalPoint
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.rules import RuleError, load_rules
from app.drawing.samples import DEFAULT_DIR, build_model

RULES = {r.id: r for r in load_rules(allow_unverified=True)}


@pytest.mark.parametrize("clean", [False, True])
def test_xml(clean: bool) -> None:
    model = parse_landxml(DEFAULT_DIR / ("tuyen_sach.xml" if clean else "tuyen_mau.xml"))
    spirals = [e for e in model.alignment.horizontal if isinstance(e, Spiral)]
    assert len(spirals) == (4 if clean else 2)
    for e in spirals:
        assert e.length == 220
        assert e.A == pytest.approx(sqrt(220 * 2000), abs=1e-6)
    rules = list(RULES.values())
    found = run_checks(model, rules, allow_unverified=True)
    if clean:
        assert found == []
        return
    expected = json.loads((DEFAULT_DIR / "expected_violations.json").read_text())
    assert len(found) == len(expected) == 8
    assert found == run_checks(model, rules[::-1], allow_unverified=True)
    for index, v in enumerate(found, 1):
        case = next(c for c in expected if c["rule_id"] == v.rule_id)
        assert v.id == f"V-{index:03d}"
        assert (v.sta_from, v.sta_to) == (case["sta_from"], case["sta_to"])
        assert v.measured.model_dump() == case["measured"]
        assert v.required.unit == RULES[v.rule_id].unit
        assert v.citation.doc == RULES[v.rule_id].citation.doc
        assert v.confidence == "needs_review" and "ngưỡng chưa xác minh" in v.explanation
        assert "WGS84" in v.explanation
        assert v.geometry.coordinates[0] == point_at(model, v.sta_from)
        assert v.geometry.coordinates[-1] == point_at(model, v.sta_to)


@pytest.mark.parametrize(
    "key,limit",
    [
        ("H-RMIN", 450),
        ("H-SPIRAL", 210),
        ("H-TANGENT", 200),
        ("H-SE", 8),
        ("V-GMAX", 5),
        ("V-GLEN", 250),
        ("V-RCREST", 6000),
        ("V-RSAG", 3000),
        ("X-LANE", 3.75),
        ("X-COUNT", 2),
        ("X-SHOULDER", 3),
        ("X-MEDIAN", 0.75),
    ],
)
@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_boundary(key: str, limit: float, offset: int) -> None:
    model = build_model(clean=True)
    a = model.alignment
    h = a.horizontal
    value = limit + offset * (1 if key == "X-COUNT" else 0.01)
    if key == "H-RMIN":
        h[2].radius = value
    elif key == "H-SPIRAL":
        h[1].length = value
        h[0].length = h[1].sta_start = h[2].sta_start - value
    elif key == "H-TANGENT":
        h[4].length = value
        for e in h[5:]:
            e.sta_start += value - 960
    elif key == "H-SE":
        a.superelevation = [Superelevation(sta=s, left_pct=-value, right_pct=value) for s in (1100, 3000)]
    elif key == "V-GMAX":
        a.vertical = [VerticalPoint(sta=0, elev=0), VerticalPoint(sta=1000, elev=-10 * value)]
    elif key == "V-GLEN":
        a.vertical = [VerticalPoint(sta=0, elev=0), VerticalPoint(sta=value, elev=0)]
    elif key.startswith("V-R"):
        a.vertical = [
            VerticalPoint(sta=0, elev=0),
            VerticalPoint(sta=1000, elev=0, curve_length=value / 100),
            VerticalPoint(sta=2000, elev=10 if key == "V-RSAG" else -10),
        ]
    else:
        lane, shoulder, median = model.typical_sections[0].elements
        if key == "X-COUNT":
            lane.count = int(value)
        else:
            {"X-LANE": lane, "X-SHOULDER": shoulder, "X-MEDIAN": median}[key].width = value
    found = run_checks(model, [RULES[key]], allow_unverified=True)
    assert bool(found) == (offset > 0 if key in ("H-SE", "V-GMAX") else offset < 0)
    for v in found:
        assert v.measured.value == pytest.approx(value)
        assert v.required.value == limit


@pytest.mark.parametrize(
    "grade,distance,fails",
    [(4, 800, False), (4.99, 801, True), (5, 600, False), (5, 601, True), (5.01, 900, False)],
)
def test_steep(grade: float, distance: int, fails: bool) -> None:
    m = build_model(True)
    m.alignment.vertical = [
        VerticalPoint(sta=0, elev=0),
        VerticalPoint(sta=distance, elev=-grade * distance / 100),
    ]
    assert bool(run_checks(m, [RULES["V-GLEN"]], allow_unverified=True)) == fails


def test_policy(caplog: pytest.LogCaptureFixture) -> None:
    m = build_model()
    rules = list(RULES.values())
    with pytest.raises(RuleError):
        run_checks(m, rules, allow_unverified=False)
    verified = RULES["H-RMIN"].model_copy(update={"verified_by": "QA"})
    for speed, limit in [(80, 240), (100, 450), (120, 650)]:
        m.project.design_speed_kmh = speed
        (v,) = run_checks(m, [verified])
        assert v.confidence == "rule" and v.required.value == limit
    assert run_checks(m, [r for r in rules if r.id.startswith("G-")], allow_unverified=True) == []
    assert "G-CUTFILL" in caplog.text
    m.project.design_speed_kmh = 60
    assert run_checks(m, rules, allow_unverified=True) == []
    assert "60 km/h" in caplog.text


def test_missing_crossfall_and_same_direction() -> None:
    m = build_model()
    m.alignment.superelevation = [
        Superelevation(sta=850, left_pct=0, right_pct=0),
        Superelevation(sta=3000, left_pct=-5, right_pct=5),
    ]
    m.alignment.horizontal[3].dir = "left"
    a, b = run_checks(m, [RULES["H-SE"], RULES["H-TANGENT"]], allow_unverified=True)
    assert (a.sta_from, a.sta_to, a.measured.value) == (800, 890, 0)
    assert b.required.value == 600
