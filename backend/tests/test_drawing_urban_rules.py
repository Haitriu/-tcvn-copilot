"""Bộ luật đường đô thị (QCVN 07-4:2023/BXD), tĩnh không, phiếu duyệt và lời nhắc cho tệp DWG."""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.checks import Evaluation, evaluate
from app.drawing.models import Horizontal, Project, RoadModel, Superelevation, VerticalPoint
from app.drawing.review_sheet import build, fingerprint
from app.drawing.rules import (
    DEFAULT_RULES_PATH,
    PACKS,
    RULES_DIR,
    Rule,
    load_clearances,
    load_rules,
    load_sight,
    rules_path,
)
from app.drawing.samples import build_model
from fastapi.testclient import TestClient
from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user
from tests.test_drawing_revisions import PROJECT, ROOT

_SPEEDS = ("100", "80", "60", "50", "40", "30", "20")
# Chép lại độc lập từ Bảng 1 (trang 48, 49) và Bảng 3 (trang 52) của QCVN 07-4:2023/BXD, theo thứ tự _SPEEDS.
_OFFICIAL = {
    "H-RMIN-DT": (400, 250, 125, 80, 60, 30, 15),
    "V-GMAX-DT": (4, 5, 6, 6, 7, 8, 9),
    "V-CLEN-DT": (85, 70, 50, 40, 35, 25, 20),
    "V-RCREST-DT": (6500, 3000, 1400, 800, 450, 250, 100),
    "V-RSAG-DT": (3000, 2000, 1000, 700, 450, 250, 100),
    "X-LANE-DT": (3.75, 3.75, 3.5, 3.5, 3.5, 3, 3),
    "V-CURVE-DT": (1, 1, 1, 2, 2, 2, 2),
}
_SE_MAX = (8, 8, 7, 6, 6, 6, 6)
_NO_SE_RADIUS = (4000, 2500, 1500, 1000, 600, 350, 250)
_GRADE_LENGTH = (200, 150, 100, 80, 70, 50, 30)


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "ky-su", "contributor")
    with TestClient(create_app(settings)) as client:
        yield client


def _rules() -> dict[str, Rule]:
    return {r.id: r for r in load_rules(rules_path("do_thi"), allow_unverified=True)}


def _model(speed: int) -> RoadModel:
    model = build_model()
    model.project = Project(
        name="x", crs=model.project.crs, design_speed_kmh=speed, road_class="do_thi", terrain="dong_bang"
    )
    return model


def _status(result: Evaluation, rule: str) -> str:
    return next(o.status for o in result.outcomes if o.rule_id == rule)


def _run(model: RoadModel) -> Evaluation:
    return evaluate(model, list(_rules().values()))


def test_urban_thresholds_match_the_regulation_and_stay_unverified() -> None:
    rules = _rules()
    for key, values in _OFFICIAL.items():
        assert rules[key].thresholds == dict(zip(_SPEEDS, values, strict=True)), key
    assert rules["H-SE-DT"].thresholds == {
        s: {"max": m, "for_radius": r} for s, m, r in zip(_SPEEDS, _SE_MAX, _NO_SE_RADIUS, strict=True)
    }
    assert rules["V-GLEN-DT"].thresholds == {
        s: {"min": m, "max_on_steep_grade": {}} for s, m in zip(_SPEEDS, _GRADE_LENGTH, strict=True)
    }
    assert {s for s, v in rules["H-SPIRAL-DT"].thresholds.items() if v is not None} == {"100", "80", "60"}
    for rule in rules.values():
        assert rule.verified_by is None and rule.applies_to == {"road_class": "do_thi"}
        assert rule.id.startswith("G-") or (rule.citation.doc == "QCVN 07-4:2023/BXD" and "trang" in (rule.citation.table or ""))


def test_each_road_class_gets_its_own_pack() -> None:
    assert rules_path("cao_toc") == rules_path("loai_la") == DEFAULT_RULES_PATH != rules_path("do_thi")
    result = _run(_model(60))
    assert _status(result, "V-GMAX-DT") == "fail" and _status(result, "X-LANE-DT") == "fail"
    # Bán kính 180 m: đạt ở 60 km/h (125), không đạt ở 80 km/h (250).
    assert _status(result, "H-RMIN-DT") == "pass" and _status(_run(_model(80)), "H-RMIN-DT") == "fail"


def _curve(speed: int, *, spiral: bool) -> RoadModel:
    model = _model(speed)
    start, sta = (500000.0, 2300000.0), 0.0
    arc = {"type": "arc", "radius": 500, "dir": "left"}
    clothoid = {"type": "spiral", "A": 150}
    straight = {"type": "line"}
    parts = [straight, clothoid, arc, clothoid, straight] if spiral else [straight, arc, straight]
    elements = []
    for part in parts:
        elements.append(TypeAdapter(Horizontal).validate_python(
            {**part, "sta_start": sta, "length": 100, "start": start, "bearing_deg": 0}))
        sta += 100
    model.alignment.horizontal = elements
    model.alignment.vertical = []
    model.typical_sections = []
    model.alignment.superelevation = []
    return model


def test_spiral_is_required_only_from_60_and_only_next_to_a_straight() -> None:
    assert _status(_run(_curve(60, spiral=False)), "H-SPIRAL-DT") == "fail"
    assert _status(_run(_curve(60, spiral=True)), "H-SPIRAL-DT") == "pass"
    slow = next(o for o in _run(_curve(50, spiral=False)).outcomes if o.rule_id == "H-SPIRAL-DT")
    assert slow.status == "not_applicable" and slow.reason == "Quy chuẩn không yêu cầu ở 50 km/h."


@pytest.mark.parametrize(("speed", "change", "curve", "expected"), [
    (60, 1.0, None, "fail"), (60, 0.99, None, "pass"), (50, 1.99, None, "pass"), (50, 2.0, None, "fail"),
    (50, 2.0, 40, "pass"),
])
def test_grade_change_needs_a_vertical_curve(speed: int, change: float, curve: float | None, expected: str) -> None:
    model = _model(speed)
    model.alignment.vertical = [
        VerticalPoint(sta=0, elev=0), VerticalPoint(sta=1000, elev=0, curve_length=curve),
        VerticalPoint(sta=5000, elev=change * 40),
    ]
    assert _status(_run(model), "V-CURVE-DT") == expected


@pytest.mark.parametrize(("length", "expected"), [(39.9, "fail"), (40, "pass")])
def test_vertical_curve_has_a_minimum_length(length: float, expected: str) -> None:
    model = _model(50)
    model.alignment.vertical = [
        VerticalPoint(sta=0, elev=0), VerticalPoint(sta=1000, elev=0, curve_length=length), VerticalPoint(sta=5000, elev=20),
    ]
    assert _status(_run(model), "V-CLEN-DT") == expected


def test_a_kinked_route_without_curves_is_not_reported_as_passing() -> None:
    model = _curve(40, spiral=False)
    line = model.alignment.horizontal[0]
    straight = line.model_copy(update={"sta_start": line.length})
    model.alignment.superelevation = [Superelevation(sta=0, left_pct=2, right_pct=2)]
    model.alignment.horizontal = [line, straight]
    assert _status(_run(model), "H-RMIN-DT") == "pass"
    model.alignment.horizontal = [line, straight.model_copy(update={"bearing_deg": 20})]
    result = _run(model)
    assert _status(result, "H-RMIN-DT") == _status(result, "H-SE-DT") == "insufficient_data"


def test_clearance_presets_are_the_regulation_values(client: TestClient) -> None:
    assert client.get("/drawing/clearance-presets").status_code == 401
    rows = client.get("/drawing/clearance-presets", headers=login_headers(client, "ky-su")).json()
    assert {r["id"]: r["value_m"] for r in rows} == {
        "CAO_TOC": 5.0, "DO_THI_KHU_VUC": 4.75, "NOI_BO": 4.5, "XE_DAP_DI_BO": 2.5,
    }
    assert all(r["verified_by"] is None and "QCVN 07-4:2023/BXD, mục 2.9.6" in r["source"] for r in rows)


def test_dwg_gets_told_to_save_as_dxf(client: TestClient) -> None:
    headers = login_headers(client, "ky-su")
    key = client.post(ROOT, headers=headers, json=PROJECT).json()["id"]
    answer = client.post(f"{ROOT}/{key}/files", headers=headers, files={"file": ("Cau.DWG", b"AC1032")})
    assert answer.status_code == 422 and "DXF" in answer.json()["detail"]


def test_review_sheet_lists_every_number_and_changes_with_the_rule() -> None:
    sheet = build()
    checked = yaml.safe_load((RULES_DIR / "doi-chieu.yaml").read_text(encoding="utf-8"))["luat"]
    rules = [r for path in PACKS.values() for r in load_rules(path, allow_unverified=True)]
    items = [r for r in rules if any(v is not None for v in r.thresholds.values())] + load_clearances() + load_sight()
    assert set(checked) == {i.id for i in items}
    for item in items:
        assert f"<b>{item.id}</b><br><code>{fingerprint(item)}</code>" in sheet
    assert sheet.count("☐ Đúng") == len(items) and "None" not in sheet
    rule = _rules()["H-RMIN-DT"]
    assert fingerprint(rule) == fingerprint(rule.model_copy(update={"verified_by": "Tên người duyệt"}))
    assert fingerprint(rule) != fingerprint(rule.model_copy(update={"thresholds": {**rule.thresholds, "60": 124.0}}))
    # Người dò ghi "Khớp" thì phải ghi trang để người duyệt mở đúng chỗ.
    assert all(re.search(r"trang \d+", v) for v in checked.values() if v.startswith("Khớp"))
    assert Path(PACKS["do_thi"]).name in sheet
