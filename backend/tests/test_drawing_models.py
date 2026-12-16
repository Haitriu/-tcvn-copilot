import json
from pathlib import Path

import pytest
from app.drawing import RoadModel, Violation
from pydantic import ValidationError

_DRAWING_DOCS = Path(__file__).resolve().parents[2] / "docs" / "drawing"


def _plan_example(heading: str) -> str:
    section = (_DRAWING_DOCS / "PLAN.md").read_text(encoding="utf-8").split(heading, 1)[1]
    return section.split("```json", 1)[1].split("```", 1)[0]


def test_road_model_accepts_plan_example() -> None:
    raw = _plan_example("### Mô hình dữ liệu chung").replace("[x, y]", "[500000, 2300000]")
    model = RoadModel.model_validate_json(raw)
    assert [element.type for element in model.alignment.horizontal] == ["line", "spiral", "arc"]
    assert model.alignment.vertical[0].curve_length is None
    assert model.typical_sections[0].elements[1].count is None
    assert model.typical_sections[0].elements[1].slope_pct is None


@pytest.mark.parametrize("update", [{"type": "unknown"}, {"start": [1]}, {"bearing_deg": "bắc"}])
def test_road_model_rejects_invalid_horizontal_element(update: dict[str, object]) -> None:
    raw = _plan_example("### Mô hình dữ liệu chung").replace("[x, y]", "[500000, 2300000]")
    data = json.loads(raw)
    data["alignment"]["horizontal"][0].update(update)
    with pytest.raises(ValidationError):
        RoadModel.model_validate(data)


def test_violation_accepts_plan_example() -> None:
    raw = _plan_example("### Schema `Violation`")
    raw = raw.replace("high | medium | low | info", "high").replace("rule | needs_review", "rule")
    violation = Violation.model_validate_json(raw)
    assert violation.geometry.coordinates == [(106.1, 21.0, 15.2)]
    assert violation.required.op == ">="


@pytest.mark.parametrize(
    "update", [{"severity": "critical"}, {"confidence": "verified"}, {"geometry": {"type": "Point"}}],
)
def test_violation_rejects_values_outside_contract(update: dict[str, object]) -> None:
    raw = _plan_example("### Schema `Violation`")
    data = json.loads(raw.replace("high | medium | low | info", "high").replace("rule | needs_review", "rule"))
    data.update(update)
    with pytest.raises(ValidationError):
        Violation.model_validate(data)


@pytest.mark.parametrize(("filename", "model"), [("road_model", RoadModel), ("violation", Violation)])
def test_exported_contracts_match_pydantic(filename: str, model: type[RoadModel | Violation]) -> None:
    contract = _DRAWING_DOCS / "contracts" / f"{filename}.schema.json"
    assert json.loads(contract.read_text(encoding="utf-8")) == model.model_json_schema()
