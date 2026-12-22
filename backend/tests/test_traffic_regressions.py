"""Lỗi đã tái hiện trong ước tính giao thông: độ trễ nhảy ở v/c = 1, chồng pha, khối lượng tính, đầu vào trùng.

Mọi trị số là giả định minh họa, chưa hiệu chỉnh. Đáp số đối chiếu được tính tay từ công thức, không lấy từ mã.
"""

import copy
import json
import random
import time
from itertools import pairwise
from math import isclose
from pathlib import Path

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.traffic import TrafficInputError, estimate
from app.traffic.schemas import EstimateRequest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

SAMPLE = json.loads(
    (Path(__file__).resolve().parents[2] / "samples/traffic/g4-03-estimate/request.json").read_text(encoding="utf-8")
)


def run(body: dict) -> dict:
    return estimate(EstimateRequest.model_validate(body))


def cross(phases: list[list[str]], we: float, sn: float, **signal) -> dict:
    """Nút J bốn nhánh, hướng we và sn, dòng bão hòa 3600 xe/giờ xanh, tổn thất 4 s/pha."""
    ends = [(f"{a}J", a, "J") for a in "WESN"] + [(f"J{a}", "J", a) for a in "WESN"]
    return {
        "network": {
            "revision": "r", "nodes": [{"id": i} for i in "WESNJ"],
            "edges": [{"id": i, "from": a, "to": b, "length_m": 200, "free_flow_speed_mps": 10,
                       "capacity_veh_h": 4000} for i, a, b in ends],
            "connections": [{"id": "we", "from": "WJ", "to": "JE", "saturation_flow_veh_h": 3600},
                            {"id": "sn", "from": "SJ", "to": "JN", "saturation_flow_veh_h": 3600}],
            "junctions": [{"id": "J", "control": "signal", "signal": {
                "phases": [{"id": str(i), "connections": p} for i, p in enumerate(phases, 1)],
                "lost_time_per_phase_s": 4, "min_cycle_s": 40, "max_cycle_s": 120} | signal}],
        },
        "demand": {"peak_hour_factor": 1, "analysis_period_h": 1,
                   "volumes": [{"entry": "W", "exit": "E", "volume_veh_h": we},
                               {"entry": "S", "exit": "N", "volume_veh_h": sn}]},
        "parameters": {"bpr_alpha": 0.15, "bpr_beta": 4}, "assignment": {"method": "fixed"},
        "project": {"name": "x", "operations": [{"op": "set_edge_capacity", "edge": "WJ", "capacity_veh_h": 5000}]},
    }


def junction(result: dict, scenario: str = "existing") -> dict:
    return result["scenarios"][scenario]["junctions"][0]


# --- 1. Độ trễ liên tục qua v/c = 1 ---------------------------------------------------------------------------
def test_small_capacity_gain_near_saturation_does_not_flip_the_conclusion():
    # C = 80 s, L = 8 s, hai hướng bằng nhau → λ = 36/80 = 0,45. v = 1640 xe/giờ, T = 1 giờ.
    # s = 3600: c = 1620; x = 1,0123457. d1 = 0,5·80·0,55²/(1 − 0,45) = 22
    #   d2 = 900·(0,0123457 + √(0,0123457² + 4·1,0123457/1620)) = 900·(0,0123457 + 0,0514979) = 57,459 → 79,459
    # s = 3650: c = 1642,5; x = 0,9984779. d1 = 0,5·80·0,55²/(1 − 1640/3650) = 21,973
    #   d2 = 900·(−0,0015221 + √(0,0015221² + 4·0,9984779/1642,5)) = 900·(−0,0015221 + 0,0493349) = 43,031 → 65,004
    body = cross([["we"], ["sn"]], 1640, 1640, cycle_s=80)
    body["project"]["operations"] = [
        {"op": "set_saturation_flow", "connection": c, "saturation_flow_veh_h": 3650} for c in ("we", "sn")]
    result = run(body)
    assert isclose(junction(result)["average_delay_s"], 79.459, abs_tol=2e-3)
    assert isclose(junction(result, "project")["average_delay_s"], 65.004, abs_tol=2e-3)
    assert result["comparison"]["totals"]["total_delay_veh_h"]["change"] < 0


def test_delay_is_continuous_and_monotone_in_flow_and_saturation():
    def delay(flow: float, saturation: float = 3600) -> float:
        body = cross([["we"], ["sn"]], flow, flow, cycle_s=80)
        for row in body["network"]["connections"]:
            row["saturation_flow_veh_h"] = saturation
        return junction(run(body))["average_delay_s"]

    by_flow = [delay(v) for v in range(1000, 2300, 20)]
    assert all(a < b for a, b in pairwise(by_flow))
    by_saturation = [delay(1640, s) for s in range(3000, 4400, 25)]
    assert all(a > b for a, b in pairwise(by_saturation))
    # x = 1 đúng tại v = 1620: d = 22 + 900·√(4/1620) = 22 + 44,7214 = 66,7214 từ cả hai phía.
    for flow in (1619.999, 1620, 1620.001):
        assert isclose(delay(flow), 66.7214, abs_tol=2e-3)


def test_signal_delay_formula_by_hand_for_other_period():
    from app.traffic.formulas import signal_delay

    # C = 60, λ = 0,4, s = 1800 → c = 720; v = 864 → x = 1,2; T = 0,25 giờ.
    #   d1 = 0,5·60·0,36/(1 − 0,4) = 18; d2 = 225·(0,2 + √(0,04 + 4·1,2/(720·0,25)))
    #      = 225·(0,2 + √0,0666667) = 225·0,4581989 = 103,0948 → 121,0948 s/xe
    assert isclose(signal_delay(864, 1800, 60, 0.4, 0.25), 121.0948, abs_tol=1e-3)
    # Lưu lượng 0: d1 = 0,5·60·0,36 = 10,8; d2 = 0.
    assert isclose(signal_delay(0, 1800, 60, 0.4, 0.25), 10.8, abs_tol=1e-12)


def test_missing_period_uses_declared_assumption_or_counted_time():
    body = cross([["we"], ["sn"]], 1200, 1200)
    explicit = run(body)
    del body["demand"]["analysis_period_h"]
    result = run(body)
    assert result["demand"]["analysis_period_h"] == 1
    assert junction(result) == junction(explicit)
    assert any("giả định T = 1 giờ" in note for note in result["demand"]["notes"])
    assert not any("giả định T" in note for note in explicit["demand"]["notes"])

    del body["demand"]["volumes"]
    body["demand"] |= {"pcu_factors": {"car": 1}, "counts": [
        {"interval_start": f"2099-01-05T07:{m}:00+07:00", "entry": a, "exit": b, "vehicle_class": "car", "count": 300}
        for m in ("00", "15") for a, b in ("WE", "SN")]}
    result = run(body)
    assert result["demand"]["analysis_period_h"] == 0.5
    assert any("T = 0,5 giờ" in note and "số đếm" in note for note in result["demand"]["notes"])


# --- 2. Hướng chạy ở nhiều pha --------------------------------------------------------------------------------
def overlap() -> dict:
    body = cross([["we"], ["we", "wn"], ["sn"]], 1500, 900)
    body["network"]["connections"].append({"id": "wn", "from": "WJ", "to": "JN", "saturation_flow_veh_h": 1800})
    body["demand"]["volumes"].append({"entry": "W", "exit": "N", "volume_veh_h": 300})
    return body


def test_overlapping_movement_is_not_charged_in_full_to_every_phase():
    # y: we = 0,416667 (pha 1 + 2), wn = 0,166667 (pha 2), sn = 0,25 (pha 3) → Y = 0,416667 + 0,25 = 0,666667.
    # L = 12 → C0 = (18 + 5)/(1/3) = 69 s; xanh 57 s: pha 1 + pha 2 = 57·0,625 = 35,625 s; pha 3 = 21,375 s.
    # v/c của hướng tới hạn = Y·C/(C − L) = 0,666667·69/57 = 0,807018.
    j = junction(run(overlap()))
    assert isclose(j["sum_critical_y"], 2 / 3, abs_tol=1e-6)
    assert isclose(j["cycle_s"], 69, abs_tol=1e-3) and j["cycle_method"] == "webster_toi_uu"
    greens = [p["green_s"] for p in j["phases"]]
    assert isclose(greens[0] + greens[1], 35.625, abs_tol=1e-3) and isclose(greens[2], 21.375, abs_tol=1e-3)
    # Nhiều cách chia pha 1/pha 2 cùng cho Y nhỏ nhất: lấy cách đều nhất để không pha nào bị bỏ đói.
    assert isclose(greens[0], greens[1], abs_tol=1e-3)
    vc = {m["connection"]: m["vc"] for m in j["movements"]}
    assert isclose(vc["we"], 0.807018, abs_tol=1e-5) and isclose(vc["sn"], 0.807018, abs_tol=1e-5)
    assert vc["wn"] <= 0.807018 + 1e-6
    assert [p["critical_connection"] for p in j["phases"]] == ["we", "we", "sn"]


def test_phase_split_is_minimal_and_sufficient_against_brute_force():
    from app.traffic.formulas import SignalPlanSpec, phase_flow_ratios

    rng = random.Random(7)
    for _ in range(150):
        n = rng.randint(2, 5)
        # Tỷ số bội của 1/20, các pha liền nhau (ma trận khoảng) → nghiệm tối ưu nguyên theo 1/20, duyệt hết được.
        spans = [sorted((rng.randrange(n), rng.randrange(n))) for _ in range(rng.randint(2, 6))]
        need = {f"m{i}": rng.randint(0, 5) for i in range(len(spans))}
        phases = [(str(j), [f"m{i}" for i, (a, b) in enumerate(spans) if a <= j <= b]) for j in range(n)]
        plan = SignalPlanSpec("J", phases, 4, 40, 120, None, dict.fromkeys(need, 2000.0))
        ratios = phase_flow_ratios(plan, {k: v * 100.0 for k, v in need.items()})
        for i, (a, b) in enumerate(spans):
            assert sum(ratios[a:b + 1]) >= need[f"m{i}"] / 20 - 1e-6
        # Quy hoạch động theo tổng tích lũy: pha j nhận ít nhất phần còn thiếu của các hướng kết thúc tại j.
        greedy = [0] * n
        for j in range(n):
            greedy[j] = max([0] + [need[f"m{i}"] - sum(greedy[a:j]) for i, (a, b) in enumerate(spans) if b == j])
        assert isclose(sum(ratios), sum(greedy) / 20, abs_tol=1e-6)


# --- 3. Khối lượng tính ---------------------------------------------------------------------------------------
def grid(n: int, pairs: int, **assignment) -> dict:
    ids = [f"{i}_{j}" for i in range(n) for j in range(n)]
    rng = random.Random(1)
    near = [(f"{i}_{j}", f"{i + a}_{j + b}") for i in range(n) for j in range(n) for a, b in ((1, 0), (0, 1))
            if i + a < n and j + b < n]
    edges = [{"id": f"{a}>{b}", "from": a, "to": b, "length_m": 200 + rng.random() * 50, "free_flow_speed_mps": 10,
              "capacity_veh_h": 500} for x, y in near for a, b in ((x, y), (y, x))]
    od: set[tuple[str, str]] = set()
    while len(od) < pairs:
        a, b = rng.sample(ids, 2)
        od.add((a, b))
    return {
        "network": {"revision": "r", "nodes": [{"id": i} for i in ids], "edges": edges},
        "demand": {"peak_hour_factor": 1, "analysis_period_h": 1,
                   "volumes": [{"entry": a, "exit": b, "volume_veh_h": 100} for a, b in sorted(od)]},
        "parameters": {"bpr_alpha": 0.15, "bpr_beta": 4},
        "assignment": {"method": "user_equilibrium", "relative_gap": 1e-12} | assignment,
        "project": {"name": "x", "operations": [
            {"op": "set_edge_capacity", "edge": edges[0]["id"], "capacity_veh_h": 600}]},
    }


def test_oversized_assignment_is_refused_before_running():
    body = grid(20, 1000, max_iterations=5000, signal_iterations=50)
    assert (len(body["network"]["nodes"]), len(body["network"]["edges"])) == (400, 1520)
    started = time.monotonic()
    with pytest.raises(TrafficInputError, match="Khối lượng tính vượt giới hạn.*max_iterations"):
        run(body)
    assert time.monotonic() - started < 3


def test_running_time_limit_stops_a_job_that_passed_the_ceiling(monkeypatch):
    from app.traffic import limits

    monkeypatch.setattr(limits, "TIME_LIMIT_S", 0.5)
    started = time.monotonic()
    with pytest.raises(TrafficInputError, match="quá thời hạn 0,5 giây"):
        run(grid(10, 300, max_iterations=1000))
    assert time.monotonic() - started < 3


def test_default_settings_still_accept_a_small_grid():
    result = run(grid(4, 30, relative_gap=1e-3))
    assert result["scenarios"]["existing"]["assignment"]["converged"] is True


def test_huge_implicit_turn_table_is_refused_quickly():
    # Nút giữa không khai hướng rẽ, 999 cạnh vào × 999 cạnh ra → gần một triệu hướng rẽ mặc định.
    arms = [str(i) for i in range(999)]
    body = grid(4, 3)
    body["network"] = {
        "revision": "r", "nodes": [{"id": i} for i in ["hub", *arms]],
        "edges": [{"id": f"{a}>{b}", "from": a, "to": b, "length_m": 100, "free_flow_speed_mps": 10,
                   "capacity_veh_h": 500} for i in arms for a, b in ((i, "hub"), ("hub", i))],
    }
    body["demand"]["volumes"] = [{"entry": "0", "exit": "1", "volume_veh_h": 10}]
    body["project"]["operations"][0]["edge"] = "0>hub"
    body["assignment"] = {"method": "fixed"}
    started = time.monotonic()
    with pytest.raises(TrafficInputError, match="hướng rẽ"):
        run(body)
    assert time.monotonic() - started < 2


# --- 4. Đầu vào trùng hoặc vượt phạm vi số --------------------------------------------------------------------
@pytest.fixture
def post(settings: Settings, db: Session):
    make_user(db, "traffic-viewer", "viewer")
    client = TestClient(create_app(settings), raise_server_exceptions=False)
    headers = login_headers(client, "traffic-viewer")
    return lambda body: client.post("/traffic/estimate", json=body, headers=headers)


def test_duplicate_connection_in_a_phase_is_422(post):
    body = cross([["we", "we"], ["sn"]], 900, 900)
    for operations in (body["project"]["operations"], [{"op": "grade_separate", "connection": "we", "bridge": {
            "length_m": 100, "free_flow_speed_mps": 10, "capacity_veh_h": 3000}}]):
        body["project"]["operations"] = operations
        response = post(body)
        assert response.status_code == 422
        assert "Pha 1 liệt kê hướng rẽ we nhiều lần" in response.text


def counted(stamps: list[str]) -> dict:
    body = cross([["we"], ["sn"]], 0, 0)
    del body["demand"]["volumes"]
    body["demand"] |= {"pcu_factors": {"car": 1}, "counts": [
        {"interval_start": t, "entry": a, "exit": b, "vehicle_class": "car", "count": 100}
        for t in stamps for a, b in ("WE", "SN")]}
    return body


@pytest.mark.parametrize("other", ["2026-01-05T07:00:00+07:00", "2026-01-05T00:00Z", "2026-01-05T08:00+08:00"])
def test_same_interval_written_differently_is_rejected(post, other: str):
    response = post(counted(["2026-01-05T07:00+07:00", other]))
    assert response.status_code == 422 and "trùng khóa khoảng giờ" in response.text


def test_directions_counted_in_different_time_zones_share_one_interval(post):
    body = counted(["2026-01-05T07:00+07:00"])
    body["demand"]["counts"][1]["interval_start"] = "2026-01-05T00:00Z"
    response = post(body)
    assert response.status_code == 200
    assert {r["volume_veh_h"] for r in response.json()["demand"]["od"]} == {400}


@pytest.mark.parametrize("stamp", ["0001-01-01T00:00+07:00", "9999-12-31T23:45-07:00"])
def test_interval_outside_calendar_range_is_422(post, stamp: str):
    assert post(counted([stamp])).status_code == 422


def _set(path: str, value):
    def mutate(body: dict) -> None:
        *parents, last = path.split(".")
        target = body
        for key in parents:
            target = target[int(key) if key.isdigit() else key]
        target[last] = value
    return mutate


@pytest.mark.parametrize("mutate", [
    _set("parameters.bpr_beta", 1e4), _set("parameters.bpr_alpha", 1e308),
    _set("demand.peak_hour_factor", 1e-320), _set("demand.volumes.0.volume_veh_h", 1e308),
    _set("network.edges.0.capacity_veh_h", 1e-320), _set("network.edges.0.free_flow_speed_mps", 1e-320),
    _set("network.connections.0.saturation_flow_veh_h", 1e-320), _set("demand.analysis_period_h", 1e-320),
    _set("network.junctions.0.signal.lost_time_per_phase_s", 1e308),
])
@pytest.mark.parametrize("method", ["fixed", "user_equilibrium"])
def test_extreme_numbers_never_give_a_server_error(post, mutate, method: str):
    body = cross([["we"], ["sn"]], 5000, 900)
    body["assignment"] = {"method": method, "max_iterations": 20}
    mutate(body)
    response = post(body)
    assert response.status_code == 422, response.text[:300]
    assert "phạm vi" in response.text or "chu kỳ" in response.text


def test_extreme_numbers_on_overlapping_phases_never_give_a_server_error(post):
    for value in (1e-320, 1e-9, 1e308):
        body = overlap()
        body["network"]["connections"][0]["saturation_flow_veh_h"] = value
        assert post(body).status_code in (200, 422)
        body = overlap()
        body["demand"]["volumes"][0]["volume_veh_h"] = value
        assert post(body).status_code in (200, 422)


# --- 5. Đèn chưa ổn định thì không được báo hội tụ -------------------------------------------------------------
def two_signalled_routes(signal_iterations: int) -> dict:
    """O → D qua A hoặc B, mỗi nút có luồng cắt ngang; định thời đổi theo phân bổ."""
    edges = [("OA", "O", "A", 500), ("AD", "A", "D", 500), ("OB", "O", "B", 550), ("BD", "B", "D", 550),
             ("PA", "P", "A", 200), ("AQ", "A", "Q", 200), ("RB", "R", "B", 200), ("BS", "B", "S", 200)]
    turns = [("oa", "OA", "AD"), ("pa", "PA", "AQ"), ("ob", "OB", "BD"), ("rb", "RB", "BS")]
    signal = {"lost_time_per_phase_s": 4, "min_cycle_s": 30, "max_cycle_s": 120}
    return {
        "network": {
            "revision": "r", "nodes": [{"id": i} for i in "OABDPQRS"],
            "edges": [{"id": i, "from": a, "to": b, "length_m": length, "free_flow_speed_mps": 10,
                       "capacity_veh_h": 2500} for i, a, b, length in edges],
            "connections": [{"id": i, "from": a, "to": b, "saturation_flow_veh_h": 1800} for i, a, b in turns],
            "junctions": [{"id": j, "control": "signal", "signal": signal | {
                "phases": [{"id": "1", "connections": [a]}, {"id": "2", "connections": [b]}]}}
                for j, a, b in (("A", "oa", "pa"), ("B", "ob", "rb"))],
        },
        "demand": {"peak_hour_factor": 1, "analysis_period_h": 1, "volumes": [
            {"entry": a, "exit": b, "volume_veh_h": v} for a, b, v in (("O", "D", 1500), ("P", "Q", 500),
                                                                       ("R", "S", 400))]},
        "parameters": {"bpr_alpha": 0.15, "bpr_beta": 4},
        "assignment": {"method": "user_equilibrium", "relative_gap": 1e-4, "max_iterations": 300,
                       "signal_iterations": signal_iterations},
        "project": {"name": "x", "operations": [
            {"op": "set_edge_capacity", "edge": "OA", "capacity_veh_h": 2600}]},
    }


def test_unstable_signal_timing_is_not_reported_as_converged():
    result = run(two_signalled_routes(1))
    info = result["scenarios"]["existing"]["assignment"]
    assert info["relative_gap"] <= 1e-4, "Riêng phân bổ thì đã hội tụ"
    assert info["signals_stable"] is False and info["converged"] is False
    assert any("Định thời đèn chưa ổn định sau 1 lần" in w for w in result["warnings"])
    assert not any("Frank–Wolfe chưa hội tụ" in w for w in result["warnings"])


def test_signal_loop_that_settles_is_reported_as_converged():
    body = copy.deepcopy(SAMPLE)
    body["assignment"] = {"method": "user_equilibrium", "signal_iterations": 1}
    info = run(body)["scenarios"]["existing"]["assignment"]
    assert info["signals_stable"] is True and info["converged"] is True
