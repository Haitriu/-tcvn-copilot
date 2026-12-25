"""Tìm hướng nên làm cầu vượt (CCR-021): đối chiếu từng phương án với `estimate`. Mọi trị số là giả định."""

import copy

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.traffic import TrafficInputError, estimate
from app.traffic.options import find_options
from app.traffic.schemas import EstimateRequest, OptionsRequest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user
from tests.test_traffic_estimate import SAMPLE

BRIDGE = {"length_m": 300, "free_flow_speed_mps": 11, "capacity_veh_h": 1800}


def _body(**network) -> dict:
    body = {k: copy.deepcopy(SAMPLE[k]) for k in ("network", "demand", "parameters")} | {"bridge": dict(BRIDGE)}
    body["network"] |= network
    return body


def _cross(volumes: dict[str, float], capacity: float = 4000) -> dict:
    """Ngã tư N, E, S, W, hai pha; `volumes` theo cặp như "NS"."""
    arms = "NESW"
    moves = [a + b for a in arms for b in arms if a != b]
    edge = {"length_m": 200, "free_flow_speed_mps": 12, "capacity_veh_h": capacity}
    return {
        "network": {
            "revision": "thu", "nodes": [{"id": i} for i in ("J", *arms)],
            "edges": [{"id": f"{a}_in", "from": a, "to": "J", **edge} for a in arms]
            + [{"id": f"{a}_out", "from": "J", "to": a, **edge} for a in arms],
            "connections": [{"id": m, "from": f"{m[0]}_in", "to": f"{m[1]}_out", "saturation_flow_veh_h": 1800} for m in moves],
            "junctions": [{"id": "J", "control": "signal", "signal": {
                "phases": [{"id": "1", "connections": [m for m in moves if m[0] in "NS"]},
                           {"id": "2", "connections": [m for m in moves if m[0] in "EW"]}],
                "lost_time_per_phase_s": 4, "min_cycle_s": 30, "max_cycle_s": 120}}],
        },
        "demand": {"peak_hour_factor": 1, "analysis_period_h": 1,
                   "volumes": [{"entry": m[0], "exit": m[1], "volume_veh_h": v} for m, v in volumes.items()]},
        "parameters": {"bpr_alpha": 0.15, "bpr_beta": 4}, "bridge": dict(BRIDGE),
    }


def _find(body: dict) -> dict:
    return find_options(OptionsRequest.model_validate(body))


def _estimate(body: dict, connections: list[str], scale: float = 1) -> dict:
    body = copy.deepcopy(body)
    bridge = body.pop("bridge")
    for v in body["demand"]["volumes"]:
        v["volume_veh_h"] *= scale
    # Kịch bản hiện trạng cũng cần ít nhất một thao tác, nên thêm một thao tác không đổi gì.
    same = {"op": "set_saturation_flow", "connection": body["network"]["connections"][0]["id"],
            "saturation_flow_veh_h": body["network"]["connections"][0]["saturation_flow_veh_h"]}
    operations = [{"op": "grade_separate", "connection": c, "bridge": bridge} for c in connections]
    body |= {"assignment": {"method": "fixed"}, "project": {"name": "thử", "operations": operations or [same]}}
    return estimate(EstimateRequest.model_validate(body))["scenarios"]["project"]


def _max_vc(scenario: dict) -> float:
    return max([r["vc"] for r in scenario["links"]] + [m["vc"] for j in scenario["junctions"] for m in j["movements"]])


VOLUMES = {"NS": 700, "SN": 650, "EW": 400, "WE": 420, "NE": 90, "SW": 60, "ES": 80, "WN": 50, "SE": 0}


def test_every_option_matches_a_separate_estimate() -> None:
    body = _cross(VOLUMES)
    found = _find(body)
    ids = {o["id"] for o in found["options"]}
    assert {"NS", "SN", "NS+SN", "EW+WE"} <= ids | {"SN+NS", "WE+EW"} and len(ids) == 8 + 2
    assert not any("SE" in o["connections"] for o in found["options"])  # hướng không có xe thì không thử
    for option in [found["existing"], *found["options"]]:
        scenario = _estimate(body, option["connections"])
        assert option["average_delay_s"] == pytest.approx(scenario["totals"]["average_delay_s"], rel=1e-9)
        assert option["max_vc"] == pytest.approx(_max_vc(scenario), rel=1e-9)
        assert option["phases"] == len(scenario["junctions"][0]["phases"])
        # Nhân lưu lượng đúng hệ số chịu tải thì chỗ căng nhất vừa hết năng lực.
        assert _max_vc(_estimate(body, option["connections"], option["capacity_scale"])) == pytest.approx(1, abs=1e-6)
    delays = [o["average_delay_s"] for o in found["options"]]
    assert delays == sorted(delays) and delays[0] < found["existing"]["average_delay_s"]


def test_heaviest_corridor_wins_and_ranking_is_checked_at_other_volumes() -> None:
    found = _find(_cross(VOLUMES))
    best = found["best"]["two_way"]
    assert set(best["id"].split("+")) == {"NS", "SN"}
    assert [r["scale"] for r in best["at_other_volumes"]] == [0.8, 1.2]
    assert {r["id"] for r in best["at_other_volumes"]} == {best["id"]} and best["close"] == []
    turned = _find(_cross({"NS": 400, "SN": 420, "EW": 700, "WE": 650}))
    assert set(turned["best"]["two_way"]["id"].split("+")) == {"EW", "WE"}


def test_ranking_that_changes_with_volume_is_reported() -> None:
    # Hướng NS ít xe nhưng chờ đèn lâu; khi vắng xe hơn thì hướng EW đông xe lại đáng làm cầu hơn.
    volumes = {"NS": 200, "SN": 50, "EW": 600, "WE": 450, "NE": 100, "WN": 750, "ES": 500, "SW": 200}
    best = _find(_cross(volumes))["best"]["two_way"]
    low = _find(_cross({k: v * 0.8 for k, v in volumes.items()}))["best"]["two_way"]
    assert best["id"] == "NS+SN" and low["id"] == "EW+WE"
    assert best["at_other_volumes"] == [{"scale": 0.8, "id": "EW+WE"}, {"scale": 1.2, "id": "NS+SN"}]


def test_nearly_equal_corridors_are_reported_as_close() -> None:
    found = _find(_cross({"NS": 600, "SN": 600, "EW": 598, "WE": 598}))
    best = found["best"]["two_way"]
    delays = {o["id"]: o["average_delay_s"] for o in found["options"]}
    assert best["close"] and best["id"] not in best["close"]
    assert all(delays[i] > delays[best["id"]] for i in best["close"])


def test_road_that_is_already_full_limits_every_option() -> None:
    found = _find(_cross({"NS": 700, "SN": 300, "EW": 200, "WE": 200}, capacity=750))
    top = found["options"][0]
    assert top["capacity_limit_id"] in ("N_in", "S_out") and top["capacity_scale"] == pytest.approx(750 / 700)


def test_retiming_is_an_option_only_when_the_cycle_is_fixed() -> None:
    body = _cross(VOLUMES)
    assert all(o["kind"] != "signal" for o in _find(body)["options"])
    body["network"]["junctions"][0]["signal"]["cycle_s"] = 120
    found = _find(body)
    (retimed,) = [o for o in found["options"] if o["kind"] == "signal"]
    assert retimed["average_delay_s"] < found["existing"]["average_delay_s"] and retimed["cycle_s"] < 120
    assert found["existing"]["capacity_scale"] == pytest.approx(retimed["capacity_scale"])  # chu kỳ tối đa cũng là 120
    # Cầu vẫn được tính với chu kỳ cố định người dùng đã nhập.
    assert all(o["cycle_s"] == 120 for o in found["options"] if o["kind"] != "signal")


def test_all_traffic_on_the_bridge_leaves_no_signal() -> None:
    body = _cross({"NS": 700, "SN": 650})
    connections = body["network"]["connections"] = [c for c in body["network"]["connections"] if c["id"] in ("NS", "SN")]
    assert len(connections) == 2
    body["network"]["junctions"][0]["signal"]["phases"] = [{"id": "1", "connections": ["NS", "SN"]}]
    (both,) = [o for o in _find(body)["options"] if o["kind"] == "two_way"]
    assert both["phases"] == 0 and both["cycle_s"] is None


def test_only_one_signal_junction_is_accepted() -> None:
    body = _cross(VOLUMES)
    body["network"]["junctions"] = [{"id": "J", "control": "uncontrolled"}]
    with pytest.raises(TrafficInputError, match="đúng một nút giao"):
        _find(body)
    second = _cross(VOLUMES)
    second["network"]["nodes"].append({"id": "X"})
    second["network"]["edges"].append({**second["network"]["edges"][0], "id": "x_in", "from": "S", "to": "X"})
    second["network"]["edges"].append({**second["network"]["edges"][0], "id": "x_out", "from": "X", "to": "E"})
    second["network"]["connections"].append({"id": "x", "from": "x_in", "to": "x_out"})
    second["network"]["junctions"].append({"id": "X", "control": "uncontrolled"})
    with pytest.raises(TrafficInputError, match="đúng một nút giao"):
        _find(second)
    empty = _cross({"NS": 0})
    with pytest.raises(TrafficInputError, match="Không có nhu cầu"):
        _find(empty)


def test_endpoint(settings: Settings, db: Session) -> None:
    make_user(db, "xem-cau", "viewer")
    with TestClient(create_app(settings)) as client:
        body = _body()
        assert client.post("/traffic/options", json=body).status_code == 401
        headers = login_headers(client, "xem-cau")
        reply = client.post("/traffic/options", headers=headers, json=body)
        assert reply.status_code == 200, reply.text
        data = reply.json()
        assert data["calibrated"] is False and "chưa hiệu chỉnh" in data["label"]
        assert any("chi phí" in n for n in data["notes"])
        body["bridge"].pop("capacity_veh_h")
        missing = client.post("/traffic/options", headers=headers, json=body)
        assert missing.status_code == 422 and missing.json()["detail"][0]["loc"][-2:] == ["bridge", "capacity_veh_h"]
