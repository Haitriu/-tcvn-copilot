"""Kiểm hồ sơ mẫu S2-05, không nhập bộ phát hiện va chạm của Duet."""

import hashlib
import io
import json
from pathlib import Path

import pytest
import trimesh
from app.infra.bridge import build_bridge
from app.infra.models import InfraModel

FIXTURE = Path(__file__).resolve().parents[2] / "samples/drawing/s2-05-ngatu-so"


def read(name):
    return json.loads((FIXTURE / name).read_text(encoding="utf-8"))


def test_fixture_bridge_renders_in_hn01_with_expected_bounds():
    frame = read("cases.json")["frame"]
    solution = read("expected.json")["bridge_bounds_m"]
    model = InfraModel.model_validate(read("bridge.infra.json"))
    bridge = build_bridge(model, "HN01-DEMO-BRIDGE")
    mesh = trimesh.load_scene(io.BytesIO(bridge.glb), file_type="glb")
    assert bridge.parts == {"deck": 1}
    lon, lat, z = bridge.origin
    assert 105.810 <= lon <= 105.830 and 20.994 <= lat <= 21.012
    assert [lon, lat] == pytest.approx(frame["origin_lonlat"], abs=1e-8)
    assert z == frame["glb_origin_z_m"]
    low, high = mesh.bounds
    assert [low[0], low[1], low[2] + z] == pytest.approx(solution["min"], abs=1e-5)
    assert [high[0], high[1], high[2] + z] == pytest.approx(solution["max"], abs=1e-5)


def test_frozen_inputs_match_analytical_answer_key():
    inputs, key = read("cases.json"), read("expected.json")
    assert set(key["inputs_sha256"]) == {"bridge.infra.json", "cases.json"}
    for name, expected in key["inputs_sha256"].items():
        assert hashlib.sha256((FIXTURE / name).read_bytes()).hexdigest() == expected
    deck = key["bridge_bounds_m"]
    b0, b1 = deck["min"], deck["max"]
    assert inputs["frame"]["length_unit"] == "m"
    assert len(inputs["cases"]) == 4
    assert {c["id"] for c in inputs["cases"]} == set(key["expected_by_case"])
    for case in inputs["cases"]:
        c0, c1 = case["obstruction"]["min"], case["obstruction"]["max"]
        assert all(c0[i] < c1[i] for i in (0, 1))
        x, y = (max(0, min(b1[i], c1[i]) - max(b0[i], c0[i])) for i in (0, 1))
        area = x * y
        assert (c0[2] is None) == (c1[2] is None)
        depth = volume = gap = None
        if area == 0:
            result = "no_intersection"
            volume = 0
        elif c0[2] is None:
            result = "insufficient_data"
        else:
            assert c0[2] < c1[2]
            depth = max(0, min(b1[2], c1[2]) - max(b0[2], c0[2]))
            volume = area * depth
            gap = max(0, b0[2] - c1[2], c0[2] - b1[2])
            result = "intersects" if depth > 0 else "no_intersection"
        assert key["expected_by_case"][case["id"]] == {
            "pair": [inputs["bridge_part_id"], case["obstruction"]["id"]],
            "geometric_result": result,
            "plan_overlap_m2": area,
            "vertical_overlap_m": depth,
            "overlap_m3": volume,
            "vertical_gap_m": gap,
        }
