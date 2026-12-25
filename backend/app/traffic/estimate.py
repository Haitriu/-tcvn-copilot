"""Ước tính hai kịch bản "hiện trạng" và "có công trình" rồi so sánh trước/sau."""

from collections.abc import Callable, Iterator
from math import isfinite
from typing import Any

from app.traffic.assignment import OD, Costs, Flows, all_or_nothing, frank_wolfe
from app.traffic.formulas import (
    SignalTiming,
    TrafficInputError,
    bpr_time,
    decimal_comma,
    signal_delay,
    webster_timing,
)
from app.traffic.limits import Deadline, check_workload
from app.traffic.network import Graph, build_graph, hourly_volumes
from app.traffic.schemas import EstimateRequest, OptionsRequest

LABEL = (
    "Ước tính sơ bộ, chưa hiệu chỉnh với số đếm thực. Mô hình phân tích (Webster, HCM 2000, BPR), không thay mô "
    "phỏng vi mô; kết quả chỉ để so sánh phương án và cần kỹ sư giao thông kiểm tra."
)
DEFAULT_PERIOD_H = 1.0  # giả định khi người dùng nhập thẳng lưu lượng giờ mà không khai T; chưa duyệt
METHOD_NOTES = [
    "Lưu lượng tính toán v = V/PHF (V: lưu lượng giờ, PHF: hệ số giờ cao điểm do người dùng nhập), áp dụng "
    + "suốt thời đoạn phân tích T.",
    "Nút có đèn: chu kỳ tối ưu Webster C0 = (1,5L + 5)/(1 − Y), chia xanh hữu hiệu theo tỷ số lưu lượng y từng pha. "
    + "Hướng chạy ở nhiều pha được chia lưu lượng cho các pha đó sao cho tổng Y nhỏ nhất.",
    "Độ trễ nút có đèn theo HCM 2000, chương 16: d = d1 + d2, với d1 = 0,5C(1−λ)²/(1 − min(1, x)λ) và "
    + "d2 = 900T[(x−1) + √((x−1)² + 8kIx/(cT))]; x = v/c, c = sλ, k = 0,5 (đèn chu kỳ cố định), I = 1 (nút độc lập). "
    + "Dùng cho cả v/c < 1 và v/c ≥ 1, phụ thuộc T.",
    "Chưa tính hàng chờ có sẵn đầu thời đoạn và ảnh hưởng của phối hợp đèn giữa các nút.",
    "Đoạn đường và cầu vượt: BPR t = t0(1 + α(v/c)^β); α, β do người dùng nhập.",
    "Độ trễ nút không đèn chưa được mô hình (coi bằng 0).",
]


def _scenario_costs(graph: Graph, timings: dict[str, SignalTiming], alpha: float, beta: float, period_h: float):
    def cost_fn(flows: Flows) -> Costs:
        costs: Costs = {}
        for e in graph.edges.values():
            costs[f"e:{e.id}"] = bpr_time(e.t0_s, flows[f"e:{e.id}"], e.capacity, alpha, beta)
        for t in graph.turns.values():
            key = f"t:{t.id}"
            if t.kind == "bridge":
                costs[key] = bpr_time(t.bridge_t0_s, flows[key], t.bridge_capacity, alpha, beta)  # type: ignore[arg-type]
            elif t.kind == "signal":
                timing = timings[t.node]
                # Pha không có nhu cầu được Webster chia 0 s xanh; khi chọn đường coi tối thiểu 1 s/chu kỳ để chi
                # phí hữu hạn, định thời sẽ được tính lại ở vòng ngoài.
                lam = max(timing.green_ratio[t.id], 1 / timing.cycle_s)
                costs[key] = signal_delay(flows[key], t.saturation, timing.cycle_s, lam, period_h)  # type: ignore[arg-type]
            else:
                costs[key] = 0.0
        return costs

    return cost_fn


def _timings(graph: Graph, flows: Flows, deadline: Deadline) -> dict[str, SignalTiming]:
    timings = {}
    for jid, plan in graph.signals.items():
        deadline.check()
        timings[jid] = webster_timing(plan, {c: flows[f"t:{c}"] for c in plan.saturation})
    return timings


def _signals_stable(before: dict[str, SignalTiming], after: dict[str, SignalTiming]) -> bool:
    """Chu kỳ và xanh từng pha đổi dưới 0,5 s so với định thời đã dùng để phân bổ."""
    return all(
        abs(after[j].cycle_s - before[j].cycle_s) < 0.5
        and all(abs(a.green_s - b.green_s) < 0.5 for a, b in zip(after[j].phases, before[j].phases, strict=True))
        for j in before
    )


def _free_flow_costs(graph: Graph) -> Costs:
    costs: Costs = {f"e:{e.id}": e.t0_s for e in graph.edges.values()}
    for t in graph.turns.values():
        costs[f"t:{t.id}"] = t.bridge_t0_s if t.kind == "bridge" else 0.0  # type: ignore[assignment]
    return costs


def run_scenario(
    name: str, graph: Graph, od: OD, request: EstimateRequest | OptionsRequest, period: float, deadline: Deadline
) -> dict[str, Any]:
    alpha, beta = request.parameters.bpr_alpha, request.parameters.bpr_beta
    method = request.assignment
    flows, _ = all_or_nothing(graph, _free_flow_costs(graph), od, deadline)
    timings = _timings(graph, flows, deadline)
    info: dict[str, Any] = {"method": method.method}
    if method.method == "fixed":
        info["note"] = "Giữ nguyên nhu cầu vào–ra/hướng rẽ; mỗi cặp đi theo đường ngắn nhất với thời gian tự do."
    else:
        rounds, result, stable = 0, None, False
        for rounds in range(1, method.signal_iterations + 1):
            result = frank_wolfe(
                graph, _scenario_costs(graph, timings, alpha, beta, period), od,
                max_iterations=method.max_iterations, tolerance=method.relative_gap, start=flows,
                deadline=deadline,
            )
            flows = result.flows
            updated = _timings(graph, flows, deadline)
            stable = _signals_stable(timings, updated)
            timings = updated
            if stable:
                break
        assert result is not None
        info |= {
            "iterations": result.iterations, "relative_gap": result.relative_gap,
            "assignment_converged": result.converged, "signals_stable": stable,
            "converged": result.converged and stable, "signal_iterations": rounds,
            "note": "Cân bằng người dùng (Frank–Wolfe), định thời Webster cập nhật lại sau mỗi vòng phân bổ.",
        }
    return _evaluate(name, graph, flows, timings, od, request, period, info)


def _evaluate(
    name, graph: Graph, flows: Flows, timings, od: OD, request: EstimateRequest | OptionsRequest, period: float, info
) -> dict[str, Any]:
    alpha, beta = request.parameters.bpr_alpha, request.parameters.bpr_beta
    warnings: list[str] = []
    links: list[dict[str, Any]] = []
    travel_s = delay_s = 0.0  # xe·s mỗi giờ tính toán

    def link_row(kind, lid, flow, capacity, t0):
        nonlocal travel_s, delay_s
        t = bpr_time(t0, flow, capacity, alpha, beta)
        vc = flow / capacity
        travel_s += flow * t
        delay_s += flow * (t - t0)
        if vc >= 1:
            warnings.append(
                f"{'Cầu vượt' if kind == 'bridge' else 'Đoạn'} {lid}: v/c = {vc:.2f} ≥ 1, hàm BPR chỉ cho xu hướng, "
                "không mô tả hàng chờ thực."
            )
        links.append({
            "id": lid, "kind": kind, "flow_veh_h": flow, "capacity_veh_h": capacity, "vc": vc,
            "free_flow_time_s": t0, "travel_time_s": t,
            "travel_veh_h": flow * t * period / 3600, "delay_veh_h": flow * (t - t0) * period / 3600,
        })

    for e in graph.edges.values():
        link_row("edge", e.id, flows[f"e:{e.id}"], e.capacity, e.t0_s)
    for t in graph.turns.values():
        if t.kind == "bridge":
            link_row("bridge", t.id, flows[f"t:{t.id}"], t.bridge_capacity, t.bridge_t0_s)

    junctions: list[dict[str, Any]] = []
    for jid, plan in graph.signals.items():
        timing = timings[jid]
        warnings += timing.warnings
        movements = []
        j_flow = j_delay = 0.0
        for cid in sorted(plan.saturation):
            turn = graph.turns[cid]
            flow, sat, lam = flows[f"t:{cid}"], plan.saturation[cid], timing.green_ratio[cid]
            capacity = sat * lam
            vc = flow / capacity if capacity > 0 else 0.0  # capacity = 0 chỉ khi pha không có nhu cầu
            delay = signal_delay(flow, sat, timing.cycle_s, lam, period)
            if vc >= 1:
                warnings.append(
                    f"Nút {jid}, hướng {cid}: v/c = {vc:.2f} ≥ 1, quá bão hòa; độ trễ {delay:.0f} s/xe tính theo HCM "
                    f"2000 cho T = {decimal_comma(period)} giờ, phụ thuộc mạnh vào T."
                )
            j_flow += flow
            j_delay += flow * delay
            movements.append({
                "connection": cid, "from_edge": turn.from_edge, "to_edge": turn.to_edge, "flow_veh_h": flow,
                "saturation_flow_veh_h": sat, "flow_ratio_y": flow / sat, "green_ratio": lam,
                "capacity_veh_h": capacity, "vc": vc, "delay_s": delay, "method": "hcm2000",
                "delay_veh_h": flow * delay * period / 3600,
            })
        travel_s += j_delay
        delay_s += j_delay
        junctions.append({
            "id": jid, "control": "signal", "cycle_s": timing.cycle_s, "cycle_method": timing.cycle_method,
            "lost_time_s": timing.lost_time_s, "sum_critical_y": timing.sum_critical_y,
            "phases": [
                {"id": p.id, "connections": p.connections, "critical_y": p.critical_y,
                 "critical_connection": p.critical_connection, "green_s": p.green_s}
                for p in timing.phases
            ],
            "movements": movements,
            "average_delay_s": j_delay / j_flow if j_flow > 0 else 0.0,
            "delay_veh_h": j_delay * period / 3600,
            "max_vc": max((m["vc"] for m in movements), default=0.0),
        })
    for jid in graph.uncontrolled:
        warnings.append(f"Nút {jid} không đèn: chưa mô hình độ trễ nhường đường (coi bằng 0).")

    trips_h = sum(od.values())
    trips = trips_h * period
    links_max = max(links, key=lambda r: r["vc"], default=None)
    junction_max = max(junctions, key=lambda r: r["max_vc"], default=None)
    totals = {
        "trips_veh": trips,
        "total_travel_time_veh_h": travel_s * period / 3600,
        "total_delay_veh_h": delay_s * period / 3600,
        "average_travel_time_s": travel_s / trips_h if trips_h > 0 else 0.0,
        "average_delay_s": delay_s / trips_h if trips_h > 0 else 0.0,
        "max_vc_link": links_max["vc"] if links_max else None,
        "max_vc_link_id": links_max["id"] if links_max else None,
        "max_vc_junction": junction_max["max_vc"] if junction_max else None,
        "max_vc_junction_id": junction_max["id"] if junction_max else None,
    }
    if info.get("signals_stable") is False:
        warnings.append(
            f"Định thời đèn chưa ổn định sau {info['signal_iterations']} lần tính lại: lưu lượng phân bổ và định thời "
            "chưa khớp nhau, độ trễ có thể lệch nhiều. Hãy tăng signal_iterations hoặc nhập chu kỳ cố định."
        )
    if info.get("assignment_converged") is False:
        warnings.append(
            f"Frank–Wolfe chưa hội tụ sau {info['iterations']} vòng (khoảng cách tương đối "
            f"{info['relative_gap']:.2e}); kết quả phân bổ chưa cân bằng."
        )
    return {
        "name": name, "totals": totals, "junctions": junctions, "links": links,
        "assignment": info, "modifications": graph.notes, "warnings": warnings,
    }


def _change(before: float | None, after: float | None) -> dict[str, float | None]:
    if before is None or after is None:
        return {"existing": before, "project": after, "change": None, "change_pct": None}
    pct = (after - before) / before * 100 if before else None
    return {"existing": before, "project": after, "change": after - before, "change_pct": pct}


def compare(existing: dict[str, Any], project: dict[str, Any]) -> dict[str, Any]:
    metrics = ["total_travel_time_veh_h", "total_delay_veh_h", "average_travel_time_s", "average_delay_s",
               "max_vc_link", "max_vc_junction"]
    totals = {m: _change(existing["totals"][m], project["totals"][m]) for m in metrics}
    before_j = {j["id"]: j for j in existing["junctions"]}
    after_j = {j["id"]: j for j in project["junctions"]}
    junctions = [
        {
            "id": jid,
            "max_vc": _change(before_j[jid]["max_vc"] if jid in before_j else None,
                              after_j[jid]["max_vc"] if jid in after_j else None),
            "average_delay_s": _change(before_j[jid]["average_delay_s"] if jid in before_j else None,
                                       after_j[jid]["average_delay_s"] if jid in after_j else None),
            "phases": {"existing": len(before_j[jid]["phases"]) if jid in before_j else 0,
                       "project": len(after_j[jid]["phases"]) if jid in after_j else 0},
        }
        for jid in sorted(before_j.keys() | after_j.keys())
    ]
    before_l = {(r["kind"], r["id"]): r for r in existing["links"]}
    after_l = {(r["kind"], r["id"]): r for r in project["links"]}
    links = [
        {"id": lid, "kind": kind,
         "vc": _change(before_l[(kind, lid)]["vc"] if (kind, lid) in before_l else None,
                       after_l[(kind, lid)]["vc"] if (kind, lid) in after_l else None)}
        for kind, lid in sorted(before_l.keys() | after_l.keys())
    ]
    return {"totals": totals, "junctions": junctions, "links": links}


def _numbers(value: Any) -> Iterator[float]:
    if isinstance(value, dict):
        value = value.values()
    if isinstance(value, float):
        yield value
    elif not isinstance(value, (str, int, type(None))):
        for item in value:
            yield from _numbers(item)


def estimate(request: EstimateRequest) -> dict[str, Any]:
    """Chạy hai kịch bản; ném `TrafficInputError` nếu dữ liệu thiếu, mâu thuẫn, quá nặng hoặc vượt phạm vi số."""
    return finite(lambda: _estimate(request))


def finite(run: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        result = run()
    except (OverflowError, ZeroDivisionError):
        result = None
    if result is None or not all(isfinite(v) for v in _numbers(result)):
        raise TrafficInputError(
            "Số liệu vượt phạm vi số tính được (quá lớn hoặc quá gần 0); kiểm lại lưu lượng, năng lực, dòng bão hòa, "
            "chiều dài, tốc độ, PHF và thời đoạn."
        )
    return result


def _analysis_period(request: EstimateRequest | OptionsRequest, counted_h: float | None) -> tuple[float, list[str]]:
    """Thời đoạn T: số người dùng nhập, nếu trống thì tổng thời gian đã đếm, cuối cùng mới là giả định."""
    if request.demand.analysis_period_h is not None:
        return request.demand.analysis_period_h, []
    if counted_h is None:
        return DEFAULT_PERIOD_H, [(
            f"Chưa nhập thời đoạn phân tích: giả định T = {decimal_comma(DEFAULT_PERIOD_H)} giờ vì lưu lượng cho theo "
            "giờ (giả định chưa duyệt). Khi v/c gần hoặc trên 1, độ trễ phụ thuộc mạnh vào T."
        )]
    if counted_h > 24:
        raise TrafficInputError("Số đếm dài hơn 24 giờ: hãy nhập thời đoạn phân tích (analysis_period_h).")
    return counted_h, [f"Chưa nhập thời đoạn phân tích: lấy T = {decimal_comma(counted_h)} giờ, bằng tổng thời gian số đếm."]


def read_demand(request: EstimateRequest | OptionsRequest) -> tuple[dict[tuple[str, str], float], OD, float, list[str]]:
    """Lưu lượng giờ đã nhập, lưu lượng tính toán sau PHF, thời đoạn phân tích và ghi chú."""
    volumes, notes, counted_h = hourly_volumes(request.demand, request.network.revision)
    nodes = {n.id for n in request.network.nodes}
    for o, d in volumes:
        if o not in nodes or d not in nodes:
            raise TrafficInputError(f"Cặp vào–ra {o} → {d} tham chiếu nút không có trong mạng.")
        if o == d:
            raise TrafficInputError(f"Cặp vào–ra {o} → {d}: quay đầu chưa được hỗ trợ.")
    phf = request.demand.peak_hour_factor
    od = {key: v / phf for key, v in volumes.items() if v > 0}
    if not od:
        raise TrafficInputError("Không có nhu cầu đi lại dương nào để ước tính.")
    period, period_notes = _analysis_period(request, counted_h)
    return volumes, od, period, notes + period_notes


def _estimate(request: EstimateRequest) -> dict[str, Any]:
    deadline = Deadline()
    base = build_graph(request.network)
    after = build_graph(request.network, request.project.operations)
    volumes, od, period, notes = read_demand(request)
    phf = request.demand.peak_hour_factor
    method = request.assignment
    if method.method == "user_equilibrium":
        # Không có đèn thì vòng ngoài dừng ngay sau lần phân bổ đầu.
        rounds = method.signal_iterations if base.signals or after.signals else 1
        check_workload([len(g.edges) + len(g.turns) for g in (base, after)], len({o for o, _ in od}),
                       method.max_iterations, rounds)
    existing = run_scenario("Hiện trạng", base, od, request, period, deadline)
    project = run_scenario(f"Có công trình: {request.project.name}", after, od, request, period, deadline)
    for scenario in (existing, project):
        scenario["warnings"] = list(dict.fromkeys(scenario["warnings"]))
    all_warnings = [f"[{s['name']}] {w}" for s in (existing, project) for w in s["warnings"]]
    return {
        "label": LABEL,
        "calibrated": False,
        "network_revision": request.network.revision,
        "demand": {
            "peak_hour_factor": phf, "analysis_period_h": period, "notes": notes,
            "od": [
                {"entry": o, "exit": d, "volume_veh_h": volumes[(o, d)], "flow_rate_veh_h": rate}
                for (o, d), rate in sorted(od.items())
            ],
        },
        "scenarios": {"existing": existing, "project": project},
        "comparison": compare(existing, project),
        "warnings": all_warnings,
        "method_notes": METHOD_NOTES,
    }
