"""InfraModel v2 (CCR-001): chuyển đổi hai chiều với RoadModel, cầu, nguồn gốc, JSON Schema."""

import json
from datetime import date
from typing import Any

import pytest
from app.drawing.models import RoadModel
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.samples import DEFAULT_DIR, build_model
from app.infra import InfraModel, infra_from_road
from app.infra.models import AlignmentEntry, Bridge, Constraint, Provenance, SiteRef
from app.infra.schema import SCHEMA_PATH, render
from pydantic import ValidationError

_SHA = "a" * 64


def _roads() -> list[RoadModel]:
    return [
        build_model(),
        build_model(clean=True),
        parse_landxml(DEFAULT_DIR / "tuyen_mau.xml"),
        parse_landxml(DEFAULT_DIR / "tuyen_sach.xml"),
    ]


@pytest.mark.parametrize("road", _roads(), ids=["mau", "sach", "xml-mau", "xml-sach"])
def test_road_to_infra_and_back_is_lossless(road: RoadModel) -> None:
    infra = infra_from_road(road)
    assert len(infra.alignments) == 1 and infra.structures == []
    assert infra.road_view("A1") == road
    again = InfraModel.model_validate_json(infra.model_dump_json())
    assert again == infra and again.road_view("A1") == road


def test_road_view_applies_per_alignment_overrides_and_rejects_unknown() -> None:
    road = build_model()
    infra = infra_from_road(road)
    entry = infra.alignments[0]
    infra.alignments[0] = entry.model_copy(update={"design_speed_kmh": 60, "road_class": "do_thi"})
    view = infra.road_view("A1")
    assert (view.project.design_speed_kmh, view.project.road_class) == (60, "do_thi")
    assert view.alignment == road.alignment
    with pytest.raises(KeyError):
        infra.road_view("khong-co")


def _bridge(**changes: Any) -> dict[str, Any]:
    base = {
        "id": "C1",
        "alignment_id": "A1",
        "sta_from": 100.0,
        "sta_to": 160.0,
        "spans": [{"length": 30.0, "girder_type": "tu_do"}, {"length": 30.0, "girder_type": "tu_do"}],
        "piers": [{"sta": 130.0, "type": "tu_do", "footprint": [2.0, 6.0]}],
        "abutments": [{"sta": 100.0, "type": "tu_do"}, {"sta": 160.0, "type": "tu_do"}],
        "approaches": [{"sta_from": 60.0, "sta_to": 100.0, "type": "tu_do"}],
    }
    return base | changes


def _two_alignments_with_bridge() -> InfraModel:
    base = infra_from_road(build_model())
    second = AlignmentEntry(id="A2", role="under", alignment=base.alignments[0].alignment)
    return base.model_copy(
        update={
            "alignments": [*base.alignments, second],
            "structures": [Bridge.model_validate(_bridge())],
            "constraints": [Constraint(kind="chi_gioi")],
            "site_refs": [SiteRef(id="hn01", as_of=date(2026, 12, 1))],
        }
    )


def test_two_alignments_and_bridge_survive_json() -> None:
    infra = InfraModel.model_validate(_two_alignments_with_bridge().model_dump())
    again = InfraModel.model_validate_json(infra.model_dump_json())
    assert again == infra and again.structures[0].kind == "bridge"
    assert again.road_view("A2").alignment == again.road_view("A1").alignment
    assert again.road_view("A2").typical_sections == []


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_non_finite_numbers_are_rejected(bad: float) -> None:
    with pytest.raises(ValidationError):
        Bridge.model_validate(_bridge(sta_from=bad))
    with pytest.raises(ValidationError):
        Bridge.model_validate(_bridge(spans=[{"length": bad, "girder_type": "x"}]))
    with pytest.raises(ValidationError):
        Bridge.model_validate(_bridge(piers=[{"sta": 130.0, "type": "x", "footprint": [bad, 6.0]}]))


@pytest.mark.parametrize(
    "changes",
    [
        {"sta_to": 50.0},
        {"piers": [{"sta": 999.0, "type": "x"}]},
        {"abutments": [{"sta": 10.0, "type": "x"}]},
        {"spans": [{"length": 0.0, "girder_type": "x"}]},
        {"approaches": [{"sta_from": 90.0, "sta_to": 80.0, "type": "x"}]},
    ],
)
def test_bridge_geometry_must_be_consistent(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Bridge.model_validate(_bridge(**changes))


def test_references_and_ids_must_resolve() -> None:
    infra = _two_alignments_with_bridge().model_dump()
    for change in (
        {"structures": [_bridge(alignment_id="A9")]},
        {"structures": [_bridge(), _bridge()]},
        {"alignments": [infra["alignments"][0], infra["alignments"][0]]},
        {"cross_sections": [{"alignment_id": "A9", "section": infra["cross_sections"][0]["section"]}]},
    ):
        with pytest.raises(ValidationError):
            InfraModel.model_validate(infra | change)


def _provenance(**changes: Any) -> dict[str, Any]:
    return {"file_sha256": _SHA, "page": 3, "method": "vision_model", "raw": "R=2000", "confidence": 0.8} | changes


def test_provenance_requires_one_locator_and_valid_hash() -> None:
    assert Provenance.model_validate(_provenance()).unconfirmed
    for bad in (
        _provenance(page=None),
        _provenance(layer="TIM_TUYEN"),
        _provenance(file_sha256="xyz"),
        _provenance(confidence=1.5),
        _provenance(page=0),
        _provenance(confirmed_by="ks"),
    ):
        with pytest.raises(ValidationError):
            Provenance.model_validate(bad)


def test_unconfirmed_values_are_reported_until_a_person_confirms() -> None:
    infra = infra_from_road(build_model()).model_dump()
    confirmed = _provenance(confirmed_by="ks", confirmed_at="2026-12-17T01:00:00Z")
    infra["provenance"] = {
        "alignments[A1].horizontal[2].radius": _provenance(),
        "alignments[A1].horizontal[3].radius": confirmed,
        "alignments[A1].vertical[0].elev": _provenance(method="xml", layer=None, line=7, page=None),
        "alignments[A1].horizontal[4].radius": _provenance(method="ocr"),
    }
    model = InfraModel.model_validate(infra)
    assert model.unconfirmed_paths() == [
        "alignments[A1].horizontal[2].radius",
        "alignments[A1].horizontal[4].radius",
    ]
    infra["provenance"] = {"khong hop le!": _provenance()}
    with pytest.raises(ValidationError):
        InfraModel.model_validate(infra)


def test_checked_in_json_schema_matches_the_model() -> None:
    assert json.loads(SCHEMA_PATH.read_text(encoding="utf-8")) == json.loads(render()), (
        "Chạy `PYTHONPATH=backend uv run python -m app.infra.schema` để cập nhật hợp đồng."
    )
