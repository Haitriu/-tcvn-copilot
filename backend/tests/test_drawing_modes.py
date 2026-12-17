"""Chế độ luật demo và đã duyệt, trạng thái từng luật, độ phủ trong API và Excel."""

from io import BytesIO

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.checks import evaluate, run_checks
from app.drawing.models import RuleOutcome, VerticalPoint, conclude
from app.drawing.rules import Rule, load_rules
from app.drawing.samples import DEFAULT_DIR, build_model
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

RULES = load_rules(allow_unverified=True)


def _verified(rule: Rule, name: str | None = "chuyên gia thử") -> Rule:
    return rule.model_copy(update={"verified_by": name})


def _statuses(outcomes: list[RuleOutcome]) -> dict[str, str]:
    return {o.rule_id: o.status for o in outcomes}


def test_demo_mode_keeps_old_results() -> None:
    model = build_model()
    result = evaluate(model, RULES, mode="demo")
    assert result.violations == run_checks(model, RULES, allow_unverified=True)
    assert len(result.violations) == 8


def test_verified_mode_with_unverified_rules_has_no_basis() -> None:
    """Mọi luật đang chưa duyệt thì chế độ đã duyệt không được trả kết luận nào."""
    result = evaluate(build_model(), RULES, mode="verified")
    assert result.violations == []
    statuses = {o.status for o in result.outcomes}
    assert statuses <= {"insufficient_data", "not_applicable"}
    assert conclude(result.outcomes) == "no_basis"
    assert all(o.reason for o in result.outcomes)


def test_verified_mode_runs_only_verified_rules() -> None:
    rules = [_verified(r) if r.id == "H-RMIN" else r for r in RULES]
    result = evaluate(build_model(), rules, mode="verified")
    assert {v.rule_id for v in result.violations} == {"H-RMIN"}
    assert all(v.confidence == "rule" for v in result.violations)
    statuses = _statuses(result.outcomes)
    assert statuses["H-RMIN"] == "fail"
    assert statuses["H-SPIRAL"] == "insufficient_data"
    assert conclude(result.outcomes) == "partial"


def test_clean_route_passes_but_is_not_complete_while_rules_lack_data() -> None:
    rules = [_verified(r) if r.id == "H-RMIN" else r for r in RULES]
    result = evaluate(build_model(clean=True), rules, mode="verified")
    assert result.violations == []
    assert _statuses(result.outcomes)["H-RMIN"] == "pass"
    assert conclude(result.outcomes) == "partial"


def test_complete_only_when_every_applicable_rule_evaluated() -> None:
    model = build_model(clean=True)
    rules = [_verified(r) for r in RULES if r.id == "H-RMIN"]
    result = evaluate(model, rules, mode="verified")
    assert conclude(result.outcomes) == "complete"


def test_not_applicable_when_road_class_differs() -> None:
    model = build_model()
    model.project.road_class = "do_thi"
    outcomes = evaluate(model, RULES, mode="demo").outcomes
    assert {o.status for o in outcomes} == {"not_applicable"}
    assert conclude(outcomes) == "no_basis"


def test_missing_vertical_profile_is_insufficient_data_not_pass() -> None:
    model = build_model()
    model.alignment.vertical = [VerticalPoint(sta=0, elev=10)]
    statuses = _statuses(evaluate(model, RULES, mode="demo").outcomes)
    for rule_id in ("V-GMAX", "V-GLEN", "V-RCREST", "V-RSAG"):
        assert statuses[rule_id] == "insufficient_data"


def test_missing_typical_sections_is_insufficient_data() -> None:
    model = build_model()
    model.typical_sections = []
    statuses = _statuses(evaluate(model, RULES, mode="demo").outcomes)
    for rule_id in ("X-LANE", "X-COUNT", "X-SHOULDER", "X-MEDIAN"):
        assert statuses[rule_id] == "insufficient_data"


def test_missing_speed_threshold_is_insufficient_data() -> None:
    model = build_model()
    model.project.design_speed_kmh = 70
    statuses = _statuses(evaluate(model, RULES, mode="demo").outcomes)
    assert statuses["H-RMIN"] == "insufficient_data"


def test_geo_rules_need_geo_context() -> None:
    statuses = _statuses(evaluate(build_model(), RULES, mode="demo").outcomes)
    assert statuses["G-ROW"] == "insufficient_data"


def test_rule_exception_becomes_error_without_losing_other_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.drawing import checks

    def boom(model, limit):
        raise ZeroDivisionError("thử")

    monkeypatch.setitem(checks._CHECKS, "horizontal_radius_min", boom)
    result = evaluate(build_model(), RULES, mode="demo")
    statuses = _statuses(result.outcomes)
    assert statuses["H-RMIN"] == "error"
    assert "ZeroDivisionError" in next(o.reason for o in result.outcomes if o.rule_id == "H-RMIN")
    assert {v.rule_id for v in result.violations} - {"H-RMIN"}
    assert conclude(result.outcomes) == "partial"


def test_api_mode_coverage_and_report(settings: Settings, db: Session) -> None:
    make_user(db, "designer", "contributor")
    root = "/drawing/projects"
    with TestClient(create_app(settings)) as client:
        headers = login_headers(client, "designer")
        key = client.post(root, headers=headers, json=build_model().project.model_dump()).json()["id"]
        url = f"{root}/{key}"
        data = (DEFAULT_DIR / "tuyen_mau.xml").read_bytes()
        client.post(url + "/files", headers=headers, files={"file": ("tuyen_mau.xml", data)})

        assert client.post(url + "/process", headers=headers, params={"mode": "bad"}).status_code == 422

        demo = client.post(url + "/process", headers=headers)
        assert demo.status_code == 200
        assert len(client.get(url + "/violations", headers=headers).json()) == 8
        coverage = client.get(url + "/coverage", headers=headers).json()
        assert coverage["mode"] == "demo"
        assert coverage["conclusion"] == "partial"

        verified = client.post(url + "/process", headers=headers, params={"mode": "verified"})
        assert verified.status_code == 200
        assert "đã xác minh" in verified.json()["warning"]
        assert client.get(url + "/violations", headers=headers).json() == []
        coverage = client.get(url + "/coverage", headers=headers).json()
        assert coverage["mode"] == "verified"
        assert coverage["conclusion"] == "no_basis"
        assert {o["status"] for o in coverage["outcomes"]} <= {"insufficient_data", "not_applicable"}
        model = client.get(url + "/model", headers=headers).json()["model"]
        assert any("Chế độ đã duyệt" in w for w in model["source"]["warnings"])

        report = client.get(url + "/report.xlsx", headers=headers)
        book = load_workbook(BytesIO(report.content))
        sheet = book["Độ phủ luật"]
        rows = list(sheet.iter_rows(min_row=2, values_only=True))
        assert len(rows) == len(coverage["outcomes"])
        assert {r[1] for r in rows} <= {"Thiếu dữ liệu", "Không áp dụng"}
        scope = {r[0]: r[1] for r in book["Phạm vi"].iter_rows(values_only=True)}
        assert scope["Chế độ luật"].startswith("Đã duyệt")
        assert scope["Kết luận"].startswith("Không đủ căn cứ")
