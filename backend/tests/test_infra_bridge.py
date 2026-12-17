"""Bộ dựng cầu: kích thước trong GLB khớp tham số trong mô hình, sai số 1 cm."""

from io import BytesIO

import pytest
import trimesh
from app.drawing.corridor import corridor_origin
from app.drawing.samples import build_model
from app.infra import infra_from_road
from app.infra.bridge import BridgeBuildError, build_bridge
from app.infra.models import AlignmentEntry, Bridge, InfraModel

TOL = 0.01
DEPTH = 1.8
GROUND = 8.0


def _bridge(**changes: object) -> dict:
    base = {
        "id": "C1",
        "alignment_id": "A1",
        "sta_from": 100.0,
        "sta_to": 160.0,
        "spans": [{"length": 30.0, "girder_type": "dam", "deck_depth": DEPTH}] * 2,
        "piers": [{"sta": 130.0, "type": "tru", "footprint": [2.0, 6.0]}],
        "abutments": [
            {"sta": 100.0, "type": "mo", "length": 4.0},
            {"sta": 160.0, "type": "mo", "length": 4.0},
        ],
        "approaches": [{"sta_from": 60.0, "sta_to": 100.0, "type": "dap"}],
    }
    return base | changes


def _infra(**changes: object) -> InfraModel:
    infra = infra_from_road(build_model(clean=True))
    return infra.model_copy(update={"structures": [Bridge.model_validate(_bridge(**changes))]})


def _scene(build) -> trimesh.Scene:  # type: ignore[no-untyped-def]
    return trimesh.load(BytesIO(build.glb), file_type="glb")


def _extent(scene: trimesh.Scene, name: str) -> tuple[float, float, float]:
    low, high = scene.geometry[name].bounds
    return tuple(float(v) for v in high - low)  # type: ignore[return-value]


def test_dimensions_match_the_model_within_one_centimetre() -> None:
    build = build_bridge(infra_from_road(build_model(clean=True)).model_copy(
        update={"structures": [Bridge.model_validate(_bridge())]}), "C1", ground=GROUND)
    scene = _scene(build)
    assert set(scene.geometry) == {"deck", "pier", "abutment", "approach"}
    assert build.parts == {"deck": 2, "pier": 1, "abutment": 2, "approach": 1}

    # Đoạn đầu tuyến mẫu chạy hướng Đông: trục X là dọc tuyến, trục Y là ngang tuyến.
    deck = _extent(scene, "deck")
    assert deck[0] == pytest.approx(60.0, abs=TOL)
    assert deck[1] == pytest.approx(26.0, abs=TOL)  # 2 x (2 làn x 3,75 + lề 3 + nửa dải phân cách 2,5)
    assert scene.geometry["deck"].volume == pytest.approx(60.0 * 26.0 * DEPTH, rel=1e-6)

    pier = _extent(scene, "pier")
    assert (pier[0], pier[1]) == pytest.approx((2.0, 6.0), abs=TOL)
    # Đỉnh trụ là đáy dầm tại tim tuyến: cao độ 12 + 1% x 130 - dày bản, chân trụ là đất nền.
    assert pier[2] == pytest.approx(12 + 1.3 - DEPTH - GROUND, abs=TOL)

    abutment = scene.geometry["abutment"]
    assert abutment.is_watertight
    assert _extent(scene, "abutment")[1] == pytest.approx(26.0, abs=TOL)
    approach = _extent(scene, "approach")
    assert approach[0] == pytest.approx(40.0, abs=TOL)
    assert approach[1] == pytest.approx(26.0, abs=TOL)
    assert all(scene.geometry[n].is_watertight and scene.geometry[n].volume > 0 for n in scene.geometry)


def test_parts_sit_at_the_declared_stations_in_the_corridor_frame() -> None:
    infra = _infra()
    scene = _scene(build_bridge(infra, "C1", ground=GROUND))
    road = infra.road_view("A1")
    # Gốc cục bộ là đầu tuyến, nên x của sta là chính sta khi tuyến chạy thẳng hướng Đông.
    deck_low, deck_high = scene.geometry["deck"].bounds
    assert deck_low[0] == pytest.approx(100.0, abs=TOL) and deck_high[0] == pytest.approx(160.0, abs=TOL)
    pier_low, pier_high = scene.geometry["pier"].bounds
    assert (pier_low[0] + pier_high[0]) / 2 == pytest.approx(130.0, abs=TOL)
    assert build_bridge(infra, "C1", ground=GROUND).origin == corridor_origin(road)


def test_ground_can_be_a_height_source() -> None:
    infra = _infra()
    flat = _extent(_scene(build_bridge(infra, "C1", ground=GROUND)), "pier")
    sampled = _extent(_scene(build_bridge(infra, "C1", ground=lambda _lon, _lat: GROUND)), "pier")
    assert sampled == pytest.approx(flat, abs=TOL)
    with pytest.raises(BridgeBuildError, match="đất nền"):
        build_bridge(infra, "C1", ground=lambda _lon, _lat: None)


def test_without_ground_only_the_deck_is_built_and_it_says_so() -> None:
    build = build_bridge(_infra(), "C1")
    assert set(_scene(build).geometry) == {"deck"}
    assert any("đất nền" in w for w in build.warnings)


def test_missing_optional_dimensions_skip_the_part_with_a_warning() -> None:
    infra = _infra(
        piers=[{"sta": 130.0, "type": "tru"}],
        abutments=[{"sta": 100.0, "type": "mo"}, {"sta": 160.0, "type": "mo", "length": 4.0}],
    )
    build = build_bridge(infra, "C1", ground=GROUND)
    assert build.parts == {"deck": 2, "abutment": 1, "approach": 1}
    assert sum("footprint" in w for w in build.warnings) == 1
    assert sum("length" in w for w in build.warnings) == 1


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"spans": [{"length": 30.0, "girder_type": "d", "deck_depth": 1.0}] * 3}, "lệch chiều dài cầu"),
        ({"spans": [{"length": 30.0, "girder_type": "d"}] * 2}, "deck_depth"),
        ({"spans": []}, "chưa có nhịp"),
    ],
)
def test_required_dimensions_are_never_invented(changes: dict, message: str) -> None:
    with pytest.raises(BridgeBuildError, match=message):
        build_bridge(_infra(**changes), "C1", ground=GROUND)


def test_ground_above_the_girder_is_an_error() -> None:
    with pytest.raises(BridgeBuildError, match="Đất nền cao hơn"):
        build_bridge(_infra(), "C1", ground=50.0)


def test_unknown_bridge_and_station_without_section() -> None:
    with pytest.raises(KeyError):
        build_bridge(_infra(), "khong-co")
    infra = infra_from_road(build_model(clean=True))
    infra = infra.model_copy(
        update={
            "cross_sections": [],
            "structures": [Bridge.model_validate(_bridge())],
        }
    )
    with pytest.raises(BridgeBuildError, match="mặt cắt"):
        build_bridge(infra, "C1", ground=GROUND)


def test_bridge_on_a_second_alignment_uses_that_alignment() -> None:
    base = infra_from_road(build_model(clean=True))
    second = AlignmentEntry(id="A2", role="duoi", alignment=base.alignments[0].alignment)
    infra = base.model_copy(
        update={
            "alignments": [*base.alignments, second],
            "cross_sections": [*base.cross_sections, base.cross_sections[0].model_copy(update={"alignment_id": "A2"})],
            "structures": [Bridge.model_validate(_bridge(alignment_id="A2"))],
        }
    )
    assert "deck" in _scene(build_bridge(infra, "C1", ground=GROUND)).geometry
