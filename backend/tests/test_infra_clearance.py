"""S2-06: kiểm giao cắt hình học cầu × vật cản, đối chiếu đáp án độc lập S2-05 của Dot."""

import itertools
import json
import math
from pathlib import Path

import numpy as np
import pytest
import shapely
import trimesh
from app.infra.bridge import build_bridge
from app.infra.clearance import Obstruction, bridge_parts, check, check_all
from app.infra.models import InfraModel
from shapely.geometry import Polygon, box

FIXTURE = Path(__file__).resolve().parents[2] / "samples/drawing/s2-05-ngatu-so"


def read(name):
    return json.loads((FIXTURE / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def deck():
    model = InfraModel.model_validate(read("bridge.infra.json"))
    parts = bridge_parts(build_bridge(model, "HN01-DEMO-BRIDGE"), "HN01-DEMO-BRIDGE")
    assert list(parts) == [read("cases.json")["bridge_part_id"]]
    return next(iter(parts.items()))


def test_glb_height_offset_is_added_exactly_once(deck):
    _, mesh = deck
    bounds = read("expected.json")["bridge_bounds_m"]
    assert mesh.bounds[0].tolist() == pytest.approx(bounds["min"], abs=1e-6)
    assert mesh.bounds[1].tolist() == pytest.approx(bounds["max"], abs=1e-6)


@pytest.mark.parametrize("case", read("cases.json")["cases"], ids=lambda c: c["id"])
def test_fixture_cases_match_independent_answer_key(deck, case):
    part_id, mesh = deck
    obstruction = case["obstruction"]
    found = check(part_id, mesh, Obstruction.from_box(obstruction["id"], obstruction["min"], obstruction["max"]))
    expected = read("expected.json")["expected_by_case"][case["id"]]
    got = found.as_dict()
    got.pop("notes")
    for key in ("plan_overlap_m2", "vertical_overlap_m", "overlap_m3", "vertical_gap_m"):
        if expected[key] is None:
            assert got[key] is None, key
        else:
            assert got[key] == pytest.approx(expected[key], abs=1e-6), key
    assert got["pair"] == expected["pair"] and got["geometric_result"] == expected["geometric_result"]


def test_missing_height_is_never_a_clean_case(deck):
    part_id, mesh = deck
    found = check(part_id, mesh, Obstruction.from_box("x", [8, -1, None], [10, 1, None]))
    assert found.geometric_result == "insufficient_data" and found.overlap_m3 is None
    assert any("Thiếu cao độ" in n for n in found.notes)


def _box(center, size):
    mesh = trimesh.creation.box(extents=size)
    mesh.apply_translation(center)
    return mesh


@pytest.mark.parametrize(
    ("center", "low", "high", "volume"),
    [
        ((0, 0, 0), (-0.5, -0.5, -0.5), (0.5, 0.5, 0.5), 1.0),  # trùng khít
        ((0, 0, 0), (0.25, -2, -2), (2, 2, 2), 0.25),  # một phần theo X
        ((0, 0, 0), (0.2, 0.3, 0.4), (2, 2, 2), 0.3 * 0.2 * 0.1),  # góc
        ((10, 0, 0), (0, 0, 0), (1, 1, 1), 0.0),  # xa
    ],
)
def test_overlap_volume_on_boxes_matches_hand_computation(center, low, high, volume):
    found = check("p", _box(center, (1, 1, 1)), Obstruction.from_box("o", list(low), list(high)))
    assert (found.overlap_m3 or 0.0) == pytest.approx(volume, abs=1e-6)


def test_volume_against_rotated_and_concave_obstruction():
    # Lưới hộp 4×4×1 xoay 45°, vật cản hình chữ L (không lồi) chiều cao vượt hộp.
    mesh = trimesh.creation.box(extents=(4, 4, 1))
    mesh.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 4, (0, 0, 1)))
    shape = Polygon([(-3, -3), (3, -3), (3, 0), (0, 0), (0, 3), (-3, 3)])
    found = check("p", mesh, Obstruction("L", shape, -5, 5))
    square = Polygon(mesh.vertices[:, :2][np.unique(mesh.vertices[:, :2], axis=0, return_index=True)[1]]).convex_hull
    expected_area = square.intersection(shape).area
    assert found.plan_overlap_m2 == pytest.approx(expected_area, abs=1e-6)
    assert found.overlap_m3 == pytest.approx(expected_area * 1.0, abs=1e-6)
    assert found.geometric_result == "intersects"


def test_sloped_part_with_overlapping_height_range_but_no_contact():
    # Tấm nghiêng: dải cao độ chồng với vật cản nhưng vật cản nằm dưới phần thấp nhất ở mặt bằng của nó.
    mesh = trimesh.creation.box(extents=(10, 2, 0.2))
    mesh.apply_transform(trimesh.transformations.rotation_matrix(math.atan(0.2), (0, 1, 0)))
    found = check("p", mesh, Obstruction.from_box("o", [-5, -1, -1.5], [-4, 1, -1.4]))
    assert found.geometric_result == "no_intersection"
    assert found.vertical_gap_m is not None and found.vertical_gap_m > 0


def test_check_all_skips_far_pairs_and_keeps_ids():
    parts = {"cau/a": _box((0, 0, 0), (1, 1, 1)), "cau/b": _box((50, 0, 0), (1, 1, 1))}
    findings = check_all(parts, [Obstruction.from_box("o", [-1, -1, -1], [1, 1, 1])])
    assert [f.pair for f in findings] == [("cau/a", "o")]


@pytest.mark.parametrize(
    ("low", "high"),
    [([0, 0, 1], [1, 1, None]), ([0, 0, 2], [1, 1, 1]), ([0, 0, 0], [0, 1, 1])],
)
def test_invalid_obstructions_are_rejected(low, high):
    with pytest.raises(ValueError):
        Obstruction.from_box("o", low, high)


def _prism(shape, low, high):
    """Lăng trụ kín từ đa giác, không cần bộ tam giác hóa của trimesh."""
    triangles = []
    for piece in shapely.get_parts(shapely.constrained_delaunay_triangles(shape)):
        ring = np.array(shapely.geometry.polygon.orient(piece).exterior.coords)[:3]
        triangles += [np.c_[ring, [high] * 3], np.c_[ring[::-1], [low] * 3]]
    ring = np.array(shapely.geometry.polygon.orient(shape).exterior.coords)
    for a, b in itertools.pairwise(ring):
        p, q, r, t = [*a, low], [*b, low], [*b, high], [*a, high]
        triangles += [np.array([p, q, r]), np.array([p, r, t])]
    vertices = np.concatenate(triangles)
    return trimesh.Trimesh(vertices, np.arange(len(vertices)).reshape(-1, 3), process=True)


def test_concave_part_uses_signed_tetrahedra():
    # Bộ phận chữ L (lõm): tâm hộp bao nằm ngoài khối, nên tứ diện có dấu âm lẫn dương.
    shape = Polygon([(0, 0), (4, 0), (4, 1), (1, 1), (1, 4), (0, 4)])
    part = _prism(shape, 0.0, 1.0)
    assert part.is_volume and part.volume == pytest.approx(shape.area)
    found = check("p", part, Obstruction.from_box("o", [-1, -1, -1], [5, 5, 2]))
    assert found.overlap_m3 == pytest.approx(shape.area, abs=1e-6)
    inner = check("p", part, Obstruction.from_box("o", [1.5, 1.5, -1], [3.5, 3.5, 2]))
    assert inner.geometric_result == "no_intersection" and inner.plan_overlap_m2 == 0


def test_height_ranges_overlap_without_contact():
    # Hai khối trên và dưới (vd bản mặt và bệ) kẹp vật cản ở giữa: khoảng cao độ chồng, khối không giao.
    part = trimesh.util.concatenate([_box((0, 0, 5), (4, 4, 1)), _box((0, 0, 0), (4, 4, 1))])
    found = check("p", part, Obstruction.from_box("o", [-1, -1, 1], [1, 1, 4]))
    assert found.vertical_overlap_m > 0
    assert found.geometric_result == "no_intersection" and found.overlap_m3 == 0
    assert any("không giao" in n for n in found.notes)


def test_heavy_check_stops_at_the_deadline():
    mesh = trimesh.creation.box((10, 10, 2))
    with pytest.raises(ValueError, match="quá nặng"):
        check("C1/deck", mesh, Obstruction("v", box(-1, -1, 1, 1), 0, 1), deadline=0.0)
