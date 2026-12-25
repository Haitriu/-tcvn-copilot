"""Thử cầu vượt ở từng hướng của một nút có đèn rồi xếp theo tổng độ trễ (CCR-021).

Mọi phương án dùng chung số liệu nút, lưu lượng và loại cầu do người dùng nhập, nên khác nhau chỉ ở hướng được đưa
lên cầu. Xe giữ nguyên hướng đi. Xếp theo độ trễ chứ không theo tổng thời gian đi lại: cầu thay cho một phần đường
đang có, mà mô hình không biết phần đó dài bao nhiêu.
"""

from typing import Any, Literal

from app.traffic.assignment import OD
from app.traffic.estimate import LABEL, finite, read_demand, run_scenario
from app.traffic.formulas import TrafficInputError
from app.traffic.limits import Deadline
from app.traffic.network import Graph, build_graph
from app.traffic.schemas import GradeSeparate, OptionsRequest

type Kind = Literal["none", "signal", "one_way", "two_way"]

SCALES = (0.8, 1.2)  # lưu lượng thấp và cao hơn 20%, để xem thứ hạng có đổi không (giả định)
CLOSE = 0.05  # chênh nhỏ hơn mức này thì coi là ngang nhau (giả định)
NOTES = [
    ("Xếp theo tổng độ trễ của mọi xe qua nút. Chưa tính quãng đường dài thêm khi đi cầu, chi phí, đất phải thu hồi, "
    "đường ngang gần nút và khả năng đủ chỗ đặt cầu."),
    ("Coi toàn bộ xe của hướng được chọn đều đi cầu, kể cả xe máy và xe tải. Coi trụ cầu và đường dẫn không lấy bớt làn "
    "dưới đất."),
    ("Hệ số chịu tải là số lần lưu lượng mọi hướng cùng tăng tới khi có một chỗ dùng hết năng lực. Tại nút có đèn: "
    "(1 − L/C)/Y, với C là chu kỳ tối đa (hoặc chu kỳ cố định đã nhập), L là tổng thời gian tổn thất."),
]


def _candidates(graph: Graph, junction: str, od: OD) -> list[tuple[Kind, list[str]]]:
    """Từng hướng đơn và từng cặp hai chiều ngược nhau, chỉ gồm hướng có xe."""
    moves = {
        (graph.edges[t.from_edge].from_node, graph.edges[t.to_edge].to_node): t.id
        for t in graph.turns.values() if t.node == junction and t.kind == "signal"
    }
    used = {ends: cid for ends, cid in moves.items() if od.get(ends, 0) > 0}
    found: list[tuple[Kind, list[str]]] = [("one_way", [cid]) for cid in used.values()]
    found += [("two_way", [cid, used[b, a]]) for (a, b), cid in used.items() if a < b and (b, a) in used]
    return found


def _capacity_scale(scenario: dict[str, Any], graph: Graph) -> tuple[float, str]:
    """Lưu lượng nhân lên bao nhiêu lần thì có một chỗ vừa hết năng lực, và chỗ đó ở đâu."""
    limits = [(r["capacity_veh_h"] / r["flow_veh_h"], r["id"]) for r in scenario["links"] if r["flow_veh_h"] > 0]
    for j in scenario["junctions"]:
        plan = graph.signals[j["id"]]
        cycle = plan.fixed_cycle_s or plan.max_cycle_s
        if j["sum_critical_y"] > 0:
            limits.append(((1 - j["lost_time_s"] / cycle) / j["sum_critical_y"], j["id"]))
    return min(limits)


def _row(kind: Kind, connections: list[str], scenario: dict[str, Any], graph: Graph) -> dict[str, Any]:
    totals = scenario["totals"]
    where = [(r["vc"], r["id"]) for r in scenario["links"]]
    where += [(m["vc"], m["connection"]) for j in scenario["junctions"] for m in j["movements"]]
    max_vc, max_vc_at = max(where)
    scale, limit = _capacity_scale(scenario, graph)
    signal = scenario["junctions"][0] if scenario["junctions"] else None
    return {
        "id": "+".join(connections) or kind, "kind": kind, "connections": connections,
        "average_delay_s": totals["average_delay_s"], "total_delay_veh_h": totals["total_delay_veh_h"],
        "max_vc": max_vc, "max_vc_id": max_vc_at, "capacity_scale": scale, "capacity_limit_id": limit,
        "cycle_s": signal and signal["cycle_s"], "phases": len(signal["phases"]) if signal else 0,
    }


def _order(row: dict[str, Any]) -> tuple[float, str]:
    return row["average_delay_s"], row["id"]


def _find(request: OptionsRequest) -> dict[str, Any]:
    deadline = Deadline()
    base = build_graph(request.network)
    if len(base.signals) != 1 or base.uncontrolled:
        raise TrafficInputError("Tìm hướng làm cầu chỉ dùng được cho mạng có đúng một nút giao, và nút đó có đèn.")
    (junction,) = base.signals
    _, od, period, notes = read_demand(request)

    variants: list[tuple[Kind, list[str], Graph]] = [("none", [], base)]
    if base.signals[junction].fixed_cycle_s is not None:
        free = request.network.model_copy(deep=True)
        for j in free.junctions:
            if j.signal:
                j.signal.cycle_s = None
        variants.append(("signal", [], build_graph(free)))
    for kind, connections in _candidates(base, junction, od):
        operations = [GradeSeparate(op="grade_separate", connection=c, bridge=request.bridge) for c in connections]
        variants.append((kind, connections, build_graph(request.network, operations)))

    def rows(scale: float) -> list[dict[str, Any]]:
        demand = {ends: flow * scale for ends, flow in od.items()}
        found = []
        for kind, connections, graph in variants:
            deadline.check()
            scenario = run_scenario(kind, graph, demand, request, period, deadline)
            found.append(_row(kind, connections, scenario, graph))
        return found

    def best(found: list[dict[str, Any]], kind: Kind) -> str | None:
        return min((r for r in found if r["kind"] == kind), key=_order, default={"id": None})["id"]

    def close(found: list[dict[str, Any]], kind: Kind) -> list[str]:
        """Phương án cùng loại kém phương án tốt nhất không quá 5% phần độ trễ giảm được."""
        ranked = sorted((r for r in found if r["kind"] == kind), key=_order)
        top = ranked[0]["average_delay_s"]
        limit = top + CLOSE * max(0.0, found[0]["average_delay_s"] - top)
        return [r["id"] for r in ranked[1:] if r["average_delay_s"] <= limit]

    now = rows(1)
    other = [(scale, rows(scale)) for scale in SCALES]
    return {
        "label": LABEL, "calibrated": False, "analysis_period_h": period,
        "existing": now[0],
        "options": sorted(now[1:], key=_order),
        "best": {
            kind: {
                "id": best(now, kind),
                "close": close(now, kind),
                "at_other_volumes": [{"scale": scale, "id": best(found, kind)} for scale, found in other],
            }
            for kind in ("one_way", "two_way") if best(now, kind)
        },
        "notes": [*notes, *NOTES],
    }


def find_options(request: OptionsRequest) -> dict[str, Any]:
    """Ném `TrafficInputError` khi dữ liệu thiếu, mâu thuẫn hoặc mạng không phải một nút có đèn."""
    return finite(lambda: _find(request))
