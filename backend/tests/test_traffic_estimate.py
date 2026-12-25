"""Kiểm ước tính giao thông phân tích (G4-03A): Webster, BPR, Frank–Wolfe, kịch bản cầu vượt, cảnh báo, lỗi.

Mọi trị số trong test (dòng bão hòa, thời gian tổn thất, PHF, α, β, năng lực, lưu lượng) là giả định minh họa,
chưa hiệu chỉnh với số đếm thực.
"""

import copy
import csv
import dataclasses
import json
from math import isclose
from pathlib import Path

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.traffic import LABEL, TrafficInputError, estimate
from app.traffic.formulas import (
    SignalPlanSpec,
    bpr_time,
    signal_delay,
    webster_optimal_cycle,
    webster_timing,
)
from app.traffic.plainxml import network_skeleton
from app.traffic.schemas import EstimateRequest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

SAMPLES = Path(__file__).resolve().parents[2] / "samples/traffic"
SAMPLE = json.loads((SAMPLES / "g4-03-estimate/request.json").read_text(encoding="utf-8"))


def sample() -> dict:
    return copy.deepcopy(SAMPLE)


def run(body: dict) -> dict:
    return estimate(EstimateRequest.model_validate(body))


# --- Webster và HCM 2000: lời giải tính tay -------------------------------------------------------------------------------
# Nút hai pha, thời gian tổn thất 5 s/pha (giả định minh họa) → L = 10 s.
#   Pha 1: N q=600, s=1800 → y=0,3333; S q=450, s=1800 → y=0,25.  Y1 = 0,3333
#   Pha 2: E q=500, s=2000 → y=0,25;  W q=300, s=1500 → y=0,20.  Y2 = 0,25
#   Y = 0,58333;  C0 = (1,5·10 + 5)/(1 − 0,58333) = 20/0,416667 = 48,0 s
#   Xanh hữu hiệu: 48 − 10 = 38 s → g1 = 38·(4/7) = 21,714 s; g2 = 38·(3/7) = 16,286 s
# Độ trễ HCM 2000: d = d1 + d2, d1 = 0,5C(1−λ)²/(1 − min(1, x)λ), d2 = 900T[(x−1) + √((x−1)² + 4x/(cT))], T = 1 giờ.
# Hướng N: λ = 21,714/48 = 0,452381; c = 1800·λ = 814,286; x = 600/814,286 = 0,736842; λx = y = 1/3
#   d1 = 24·0,547619²/(1 − 1/3) = 24·0,299887/0,666667 = 10,79592
#   d2 = 900·(−0,263158 + √(0,0692521 + 4·0,736842/814,286)) = 900·(−0,263158 + √0,0728717) = 6,11064
#   d_N = 16,9066 s/xe
# Hướng E: λ = 16,286/48 = 0,339286; c = 678,571; x = 500/678,571 = 0,736842; λx = 0,25
#   d1 = 24·0,660714²/0,75 = 13,96939
#   d2 = 900·(−0,263158 + √(0,0692521 + 4·0,736842/678,571)) = 900·(−0,263158 + √0,0735956) = 7,31442
#   d_E = 21,2838 s/xe
HAND_PLAN = SignalPlanSpec(
    "J", [("p1", ["N", "S"]), ("p2", ["E", "W"])], 5, 20, 150, None,
    {"N": 1800, "S": 1800, "E": 2000, "W": 1500},
)
HAND_FLOWS = {"N": 600, "S": 450, "E": 500, "W": 300}


def test_webster_cycle_split_and_delay_match_hand_calculation():
    timing = webster_timing(HAND_PLAN, HAND_FLOWS)
    assert timing.lost_time_s == 10
    assert isclose(timing.sum_critical_y, 0.58333, abs_tol=1e-4)
    assert isclose(timing.cycle_s, 48.0, abs_tol=1e-6) and timing.cycle_method == "webster_toi_uu"
    assert [round(p.green_s, 3) for p in timing.phases] == [21.714, 16.286]
    assert [p.critical_connection for p in timing.phases] == ["N", "E"]
    assert isclose(timing.green_ratio["N"], 0.452381, abs_tol=1e-6)
    assert isclose(signal_delay(600, 1800, timing.cycle_s, timing.green_ratio["N"], 1), 16.9066, abs_tol=2e-3)
    assert isclose(signal_delay(500, 2000, timing.cycle_s, timing.green_ratio["E"], 1), 21.2838, abs_tol=2e-3)


def test_webster_cycle_is_clamped_and_refuses_y_above_one():
    narrow = dataclasses.replace(HAND_PLAN, min_cycle_s=60, max_cycle_s=90)
    timing = webster_timing(narrow, HAND_FLOWS)
    assert timing.cycle_s == 60 and timing.cycle_method == "webster_bi_chan"
    assert "48.0 s nằm ngoài" in timing.warnings[0]
    with pytest.raises(TrafficInputError, match="Y ≥ 1"):
        webster_optimal_cycle(10, 1.0)


def test_bpr_formula_by_hand():
    # t = 100·(1 + 0,15·(750/1000)^4) = 100·(1 + 0,15·0,31640625) = 104,74609375
    assert isclose(bpr_time(100, 750, 1000, 0.15, 4), 104.74609375, rel_tol=1e-12)
    assert bpr_time(100, 0, 1000, 0.15, 4) == 100


# --- Frank–Wolfe: hai tuyến song song -------------------------------------------------------------------------
def parallel(beta: float, method: str = "user_equilibrium") -> dict:
    # Tuyến 1: t0 = 1000 m / 10 m/s = 100 s, c1 = 1000; tuyến 2: t0 = 150 s, c2 = 1500; Q = 3000 xe/giờ.
    return {
        "network": {
            "revision": "two-routes",
            "nodes": [{"id": "o"}, {"id": "d"}],
            "edges": [
                {"id": "r1", "from": "o", "to": "d", "length_m": 1000, "free_flow_speed_mps": 10,
                 "capacity_veh_h": 1000},
                {"id": "r2", "from": "o", "to": "d", "length_m": 1500, "free_flow_speed_mps": 10,
                 "capacity_veh_h": 1500},
            ],
        },
        "demand": {"peak_hour_factor": 1, "analysis_period_h": 1,
                   "volumes": [{"entry": "o", "exit": "d", "volume_veh_h": 3000}]},
        "parameters": {"bpr_alpha": 1, "bpr_beta": beta},
        "assignment": {"method": method, "relative_gap": 1e-8, "max_iterations": 2000},
        "project": {"name": "Mở rộng tuyến 2",
                    "operations": [{"op": "set_edge_capacity", "edge": "r2", "capacity_veh_h": 3000}]},
    }


def links(scenario: dict) -> dict:
    return {row["id"]: row for row in scenario["links"]}


def test_frank_wolfe_matches_analytic_equilibrium_on_two_parallel_routes():
    # β = 1: t_i = t0_i + a_i·v_i, a_i = α·t0_i/c_i. a1 = 0,1; a2 = 0,1.
    # Cân bằng: 100 + 0,1·v1 = 150 + 0,1·(3000 − v1) → v1 = 1750, v2 = 1250, t = 275 s.
    # Công trình c2 = 3000 → a2 = 0,05: v1 = (50 + 0,05·3000)/0,15 = 1333,33; v2 = 1666,67; t = 233,33 s.
    result = run(parallel(1))
    for key, (v1, t) in {"existing": (1750.0, 275.0), "project": (4000 / 3, 700 / 3)}.items():
        scenario = result["scenarios"][key]
        rows = links(scenario)
        assert scenario["assignment"]["converged"] is True
        assert isclose(rows["r1"]["flow_veh_h"], v1, rel_tol=1e-4)
        assert isclose(rows["r2"]["flow_veh_h"], 3000 - v1, rel_tol=1e-4)
        assert isclose(rows["r1"]["travel_time_s"], t, rel_tol=1e-4)
        assert isclose(rows["r2"]["travel_time_s"], t, rel_tol=1e-4)


def test_frank_wolfe_equalises_route_times_with_nonlinear_bpr():
    scenario = run(parallel(4))["scenarios"]["existing"]
    rows = links(scenario)
    assert scenario["assignment"]["relative_gap"] <= 1e-8
    assert rows["r1"]["flow_veh_h"] > 0 and rows["r2"]["flow_veh_h"] > 0
    assert isclose(rows["r1"]["travel_time_s"], rows["r2"]["travel_time_s"], rel_tol=1e-4)
    # Giữ nguyên (không phân bổ lại): toàn bộ đi tuyến ngắn nhất theo thời gian tự do.
    fixed = links(run(parallel(4, "fixed"))["scenarios"]["existing"])
    assert fixed["r1"]["flow_veh_h"] == 3000 and fixed["r2"]["flow_veh_h"] == 0


# --- Kịch bản cầu vượt ----------------------------------------------------------------------------------------
def test_flyover_removing_a_phase_reduces_junction_delay():
    result = run(sample())
    before, after = result["scenarios"]["existing"], result["scenarios"]["project"]
    assert result["label"] == LABEL and "chưa hiệu chỉnh với số đếm thực" in LABEL and result["calibrated"] is False
    j0, j1 = before["junctions"][0], after["junctions"][0]
    assert (len(j0["phases"]), len(j1["phases"])) == (3, 2)
    assert (j0["lost_time_s"], j1["lost_time_s"]) == (12, 8)
    assert j1["cycle_s"] < j0["cycle_s"]
    assert "arm_a_in->arm_c_out" not in {m["connection"] for m in j1["movements"]}
    assert j1["average_delay_s"] < j0["average_delay_s"]
    totals = result["comparison"]["totals"]
    assert totals["total_delay_veh_h"]["change"] < 0
    assert totals["average_delay_s"]["project"] < totals["average_delay_s"]["existing"]
    assert totals["max_vc_junction"]["project"] < totals["max_vc_junction"]["existing"]
    bridge = next(row for row in after["links"] if row["kind"] == "bridge")
    assert bridge["id"] == "arm_a_in->arm_c_out" and isclose(bridge["flow_veh_h"], 300 / 0.9)
    assert any("bỏ pha" in note for note in after["modifications"])
    assert result["comparison"]["junctions"][0]["phases"] == {"existing": 3, "project": 2}
    # Tổng thời gian = Σ lưu lượng tính toán × thời gian chạy trên đoạn + Σ lưu lượng × độ trễ nút.
    expected = sum(r["travel_veh_h"] for r in before["links"]) + j0["delay_veh_h"]
    assert isclose(before["totals"]["total_travel_time_veh_h"], expected, rel_tol=1e-9)
    assert result["warnings"] == []


def test_sample_delays_match_the_hand_calculation_in_its_readme():
    # Tính tay từ request.json (Webster, HCM 2000 với T = 1 giờ, BPR), không chạy mã; bảng trong README của mẫu.
    result = run(sample())
    expected = {
        "existing": (0.743464, 89.65605, 40.34593, {"a_in->arm_b": 31.63652, "b_in->arm_a": 41.40187,
                                                   "b_in->arm_c": 22.18531, "a_in->arm_c": 58.00393,
                                                   "c_in->arm_a": 58.00393}),
        "project": (0.535131, 36.56942, 10.06477, {"a_in->arm_b": 9.50272, "b_in->arm_a": 12.21193,
                                                  "b_in->arm_c": 7.00091, "c_in->arm_a": 19.11543}),
    }
    for key, (total_y, cycle, average, delays) in expected.items():
        scenario = result["scenarios"][key]
        junction = scenario["junctions"][0]
        assert isclose(junction["sum_critical_y"], total_y, abs_tol=1e-6)
        assert isclose(junction["cycle_s"], cycle, abs_tol=1e-4)
        assert isclose(scenario["totals"]["average_delay_s"], average, abs_tol=1e-4)
        assert {m["connection"].removeprefix("arm_").removesuffix("_out"): round(m["delay_s"], 4)
                for m in junction["movements"]} == {k: round(v, 4) for k, v in delays.items()}


def test_user_equilibrium_on_sample_converges_and_keeps_single_paths():
    body = sample()
    body["assignment"] = {"method": "user_equilibrium"}
    result = run(body)
    fixed = run(sample())
    for key in ("existing", "project"):
        assert result["scenarios"][key]["assignment"]["converged"] is True
        assert isclose(result["scenarios"][key]["totals"]["total_delay_veh_h"],
                       fixed["scenarios"][key]["totals"]["total_delay_veh_h"], rel_tol=1e-6)


def test_vc_at_or_above_one_warns_about_oversaturation():
    body = sample()
    body["network"]["junctions"][0]["signal"]["cycle_s"] = 60
    body["demand"]["volumes"][0]["volume_veh_h"] = 2000  # A → B, giả định để cố ý quá tải
    result = run(body)
    movement = next(
        m for m in result["scenarios"]["existing"]["junctions"][0]["movements"]
        if m["connection"] == "arm_a_in->arm_b_out"
    )
    assert movement["vc"] >= 1 and movement["method"] == "hcm2000"
    assert any("quá bão hòa" in w and "arm_a_in->arm_b_out" in w for w in result["warnings"])
    assert result["comparison"]["totals"]["max_vc_junction"]["existing"] >= 1

    body = sample()
    for row in body["demand"]["volumes"]:
        row["volume_veh_h"] *= 2
    result = run(body)
    assert any("Y = " in w and "≥ 1" in w for w in result["scenarios"]["existing"]["warnings"])
    assert result["scenarios"]["existing"]["junctions"][0]["cycle_method"] == "y_vuot_1"


def test_removing_phase_that_strands_a_movement_is_an_error():
    body = sample()
    body["project"]["operations"] = [{"op": "remove_phase", "junction": "center", "phase": "p3_nhanh_c"}]
    with pytest.raises(TrafficInputError, match="không thuộc pha nào"):
        run(body)


def test_counts_in_g402_format_need_pcu_and_never_treat_blank_as_zero():
    with (SAMPLES / "g4-02-counts/observed.csv").open(encoding="utf-8", newline="") as stream:
        rows = [dict(row, count=int(row["count"]) if row["count"] else None) for row in csv.DictReader(stream)]
    body = sample()
    body["demand"] = {"peak_hour_factor": 1, "analysis_period_h": 1, "counts": rows,
                      "pcu_factors": {"motorcycle": 0.25, "car": 1}}
    with pytest.raises(TrafficInputError, match="không tự coi là 0"):
        run(body)

    counts = []
    for minute in (0, 15, 30, 45):
        stamp = f"2099-01-05T16:{minute:02d}:00+07:00"
        for (entry, exit_arm), (cars, bikes) in {("arm_a", "arm_b"): (50, 100), ("arm_b", "arm_a"): (30, 40)}.items():
            counts.append({"network_revision": "synthetic-junction-r1", "interval_start": stamp, "entry": entry,
                           "exit": exit_arm, "vehicle_class": "car", "count": cars})
            counts.append({"network_revision": "synthetic-junction-r1", "interval_start": stamp, "entry": entry,
                           "exit": exit_arm, "vehicle_class": "motorcycle", "count": bikes})
    body["demand"]["counts"] = counts
    od = {(r["entry"], r["exit"]): r["volume_veh_h"] for r in run(body)["demand"]["od"]}
    # A → B: 4·(50·1 + 100·0,25) = 300 xe quy đổi/giờ; B → A: 4·(30 + 40·0,25) = 160.
    assert od == {("arm_a", "arm_b"): 300.0, ("arm_b", "arm_a"): 160.0}
    body["demand"]["pcu_factors"] = {"car": 1}
    with pytest.raises(TrafficInputError, match="pcu_factors cho loại xe motorcycle"):
        run(body)


def test_plainxml_reader_reuses_g401_network_for_the_sample():
    skeleton = network_skeleton(SAMPLES / "g4-01-network", "junction", "synthetic-junction-r1")
    network = SAMPLE["network"]
    assert skeleton["nodes"] == network["nodes"]
    assert [{k: v for k, v in e.items() if k != "capacity_veh_h"} for e in network["edges"]] == skeleton["edges"]
    assert [{"from": c["from"], "to": c["to"]} for c in network["connections"]] == skeleton["connections"]


# --- API ------------------------------------------------------------------------------------------------------
@pytest.fixture
def client(settings: Settings, db: Session) -> TestClient:
    make_user(db, "traffic-viewer", "viewer")
    return TestClient(create_app(settings))


def test_estimate_api_requires_login_and_returns_comparison(client: TestClient):
    assert client.post("/traffic/estimate", json=sample()).status_code == 401
    response = client.post("/traffic/estimate", json=sample(), headers=login_headers(client, "traffic-viewer"))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["label"] == LABEL
    assert set(data["scenarios"]) == {"existing", "project"}
    assert data["comparison"]["totals"]["average_delay_s"]["change"] < 0


def _drop(path: list) -> callable:
    def mutate(body: dict) -> None:
        target = body
        for key in path[:-1]:
            target = target[key]
        del target[path[-1]]
    return mutate


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (_drop(["network", "connections", 0, "saturation_flow_veh_h"]), "Thiếu dòng bão hòa"),
        (_drop(["demand", "peak_hour_factor"]), "peak_hour_factor"),
        (_drop(["network", "junctions", 0, "signal", "lost_time_per_phase_s"]), "lost_time_per_phase_s"),
        (_drop(["parameters", "bpr_beta"]), "bpr_beta"),
        (_drop(["network", "edges", 0, "capacity_veh_h"]), "capacity_veh_h"),
        (_drop(["project", "operations", 0, "bridge"]), "bridge"),
    ],
)
def test_missing_parameter_gives_clear_422(client: TestClient, mutate, needle: str):
    body = sample()
    mutate(body)
    response = client.post("/traffic/estimate", json=body, headers=login_headers(client, "traffic-viewer"))
    assert response.status_code == 422
    assert needle in response.text


def test_openapi_lists_traffic_estimate_path():
    paths = create_app().openapi()["paths"]
    assert {path for path in paths if path.startswith("/traffic/")} == {"/traffic/estimate", "/traffic/options"}
    assert set(paths["/traffic/estimate"]) == {"post"}
