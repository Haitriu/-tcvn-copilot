"""Dựng đồ thị phân tích từ mạng JSON và áp thay đổi của công trình; đổi số đếm thành lưu lượng giờ."""

import copy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from app.traffic.formulas import SignalPlanSpec, TrafficInputError, decimal_comma, free_flow_time
from app.traffic.limits import check_turn_count
from app.traffic.schemas import (
    CountRow,
    Demand,
    GradeSeparate,
    Network,
    Operation,
    RemovePhase,
    SetEdgeCapacity,
    SetSaturationFlow,
)

type TurnKind = Literal["signal", "uncontrolled", "free", "bridge"]


@dataclass
class EdgeSpec:
    id: str
    from_node: str
    to_node: str
    t0_s: float
    capacity: float


@dataclass
class TurnSpec:
    id: str
    from_edge: str
    to_edge: str
    node: str
    kind: TurnKind
    saturation: float | None = None
    bridge_t0_s: float | None = None
    bridge_capacity: float | None = None


@dataclass
class Graph:
    revision: str
    edges: dict[str, EdgeSpec]
    turns: dict[str, TurnSpec]
    out_turns: dict[str, list[str]]
    signals: dict[str, SignalPlanSpec]
    uncontrolled: list[str]
    edges_from: dict[str, list[str]]
    edges_to: dict[str, list[str]]
    notes: list[str] = field(default_factory=list)


def connection_id(conn) -> str:
    return conn.id or f"{conn.from_}->{conn.to}"


def build_graph(network: Network, operations: list[Operation] | None = None) -> Graph:
    """Kiểm mạng rồi dựng đồ thị; `operations` mô tả công trình (None = hiện trạng)."""
    network = copy.deepcopy(network)
    node_ids = {n.id for n in network.nodes}
    if len(node_ids) != len(network.nodes):
        raise TrafficInputError("Mã nút bị trùng.")
    edges: dict[str, EdgeSpec] = {}
    for e in network.edges:
        if e.id in edges:
            raise TrafficInputError(f"Mã cạnh {e.id} bị trùng.")
        for end in (e.from_, e.to):
            if end not in node_ids:
                raise TrafficInputError(f"Cạnh {e.id} tham chiếu nút không có: {end}.")
        if e.from_ == e.to:
            raise TrafficInputError(f"Cạnh {e.id} có hai đầu trùng nhau.")
        edges[e.id] = EdgeSpec(
            e.id, e.from_, e.to, free_flow_time(e.length_m, e.free_flow_speed_mps, f"Cạnh {e.id}"), e.capacity_veh_h
        )

    junctions = {j.id: j for j in network.junctions}
    if len(junctions) != len(network.junctions):
        raise TrafficInputError("Mã nút giao (junctions) bị trùng.")
    for jid in junctions:
        if jid not in node_ids:
            raise TrafficInputError(f"Nút giao {jid} không có trong danh sách nút.")

    turns: dict[str, TurnSpec] = {}
    explicit_nodes: set[str] = set()
    for conn in network.connections:
        cid = connection_id(conn)
        if cid in turns:
            raise TrafficInputError(f"Mã hướng rẽ {cid} bị trùng.")
        if conn.from_ not in edges or conn.to not in edges:
            raise TrafficInputError(f"Hướng rẽ {cid} tham chiếu cạnh không có.")
        a, b = edges[conn.from_], edges[conn.to]
        if a.to_node != b.from_node:
            raise TrafficInputError(f"Hướng rẽ {cid}: cạnh vào không kết thúc tại nút bắt đầu cạnh ra.")
        node = a.to_node
        explicit_nodes.add(node)
        kind: TurnKind = "free"
        if node in junctions:
            kind = "signal" if junctions[node].control == "signal" else "uncontrolled"
        turns[cid] = TurnSpec(cid, a.id, b.id, node, kind, conn.saturation_flow_veh_h)
    for jid in junctions:
        if jid not in explicit_nodes:
            raise TrafficInputError(f"Nút giao {jid} chưa khai báo hướng rẽ nào (connections).")
    # Nút không khai báo hướng rẽ: cho mọi hướng đi tiếp trừ quay đầu, không có độ trễ nút.
    edges_from: dict[str, list[str]] = {}
    edges_to: dict[str, list[str]] = {}
    for e in edges.values():
        edges_from.setdefault(e.from_node, []).append(e.id)
        edges_to.setdefault(e.to_node, []).append(e.id)
    check_turn_count(len(turns) + sum(
        len(ids) * len(edges_from.get(node, [])) for node, ids in edges_to.items() if node not in explicit_nodes
    ))
    for a in edges.values():
        if a.to_node in explicit_nodes:
            continue
        for b in (edges[eid] for eid in edges_from.get(a.to_node, [])):
            if b.to_node != a.from_node:
                tid = f"{a.id}->{b.id}"
                turns.setdefault(tid, TurnSpec(tid, a.id, b.id, a.to_node, "free"))

    phases: dict[str, list[tuple[str, list[str]]]] = {}
    for jid, j in junctions.items():
        if j.signal is not None:
            phases[jid] = [(p.id, list(p.connections)) for p in j.signal.phases]
            for pid, members in phases[jid]:
                for cid in members:
                    if cid not in turns or turns[cid].node != jid:
                        raise TrafficInputError(f"Pha {pid} của nút {jid} chứa hướng rẽ {cid} không thuộc nút này.")

    notes: list[str] = []
    for op in operations or []:
        notes.extend(_apply(op, edges, turns, phases))

    signals: dict[str, SignalPlanSpec] = {}
    signal_turns: dict[str, list[TurnSpec]] = {}
    for t in turns.values():
        if t.kind == "signal":
            signal_turns.setdefault(t.node, []).append(t)
    for jid, plan in phases.items():
        plan = [(pid, members) for pid, members in plan if members]
        signalized = signal_turns.get(jid, [])
        if not plan:
            if signalized:
                raise TrafficInputError(f"Nút {jid} không còn pha nào nhưng vẫn còn hướng rẽ mặt đất có đèn.")
            notes.append(f"Nút {jid}: mọi hướng rẽ đã tách khỏi đèn, nút không còn điều khiển đèn.")
            continue
        in_phase = {c for _, members in plan for c in members}
        for t in signalized:
            if t.id not in in_phase:
                raise TrafficInputError(
                    f"Hướng rẽ {t.id} tại nút có đèn {jid} không thuộc pha nào: cần thêm vào pha, chuyển lên cầu "
                    "hoặc bỏ khỏi mạng."
                )
            if t.saturation is None:
                raise TrafficInputError(
                    f"Thiếu dòng bão hòa (saturation_flow_veh_h) cho hướng rẽ {t.id} thuộc nút có đèn {jid}."
                )
        sig = junctions[jid].signal
        assert sig is not None
        signals[jid] = SignalPlanSpec(
            jid, plan, sig.lost_time_per_phase_s, sig.min_cycle_s, sig.max_cycle_s, sig.cycle_s,
            {t.id: t.saturation for t in signalized if t.saturation is not None},
        )
    uncontrolled = [jid for jid, j in junctions.items() if j.control == "uncontrolled"]
    out_turns: dict[str, list[str]] = {eid: [] for eid in edges}
    for t in turns.values():
        out_turns[t.from_edge].append(t.id)
    return Graph(network.revision, edges, turns, out_turns, signals, uncontrolled, edges_from, edges_to, notes)


def _apply(op: Operation, edges, turns, phases) -> list[str]:
    if isinstance(op, GradeSeparate):
        turn = turns.get(op.connection)
        if turn is None or turn.kind not in ("signal", "uncontrolled"):
            raise TrafficInputError(f"Không tách được hướng rẽ {op.connection}: không phải hướng rẽ tại nút giao.")
        turn.kind = "bridge"
        turn.bridge_t0_s = free_flow_time(op.bridge.length_m, op.bridge.free_flow_speed_mps, f"Cầu vượt {turn.id}")
        turn.bridge_capacity = op.bridge.capacity_veh_h
        notes = [f"Hướng rẽ {turn.id} chuyển lên cầu vượt: không xung đột, bỏ khỏi pha đèn."]
        for pid, members in phases.get(turn.node, []):
            if turn.id in members:
                members.remove(turn.id)
                if not members:
                    notes.append(f"Nút {turn.node}: pha {pid} không còn hướng rẽ nào, bỏ pha.")
        return notes
    if isinstance(op, RemovePhase):
        plan = phases.get(op.junction)
        if plan is None:
            raise TrafficInputError(f"Nút {op.junction} không có đèn để bỏ pha.")
        for i, (pid, _) in enumerate(plan):
            if pid == op.phase:
                del plan[i]
                return [f"Nút {op.junction}: bỏ pha {op.phase}."]
        raise TrafficInputError(f"Nút {op.junction} không có pha {op.phase}.")
    if isinstance(op, SetEdgeCapacity):
        if op.edge not in edges:
            raise TrafficInputError(f"Không có cạnh {op.edge} để đổi năng lực.")
        old = edges[op.edge].capacity
        edges[op.edge].capacity = op.capacity_veh_h
        return [f"Cạnh {op.edge}: năng lực {old:g} → {op.capacity_veh_h:g} xe/giờ."]
    if isinstance(op, SetSaturationFlow):
        turn = turns.get(op.connection)
        if turn is None:
            raise TrafficInputError(f"Không có hướng rẽ {op.connection} để đổi dòng bão hòa.")
        turn.saturation = op.saturation_flow_veh_h
        return [f"Hướng rẽ {op.connection}: dòng bão hòa {op.saturation_flow_veh_h:g} xe/giờ xanh."]
    raise TrafficInputError("Thao tác công trình không hỗ trợ.")  # pragma: no cover


def hourly_volumes(demand: Demand, revision: str) -> tuple[dict[tuple[str, str], float], list[str], float | None]:
    """Lưu lượng giờ theo cặp vào–ra (xe hoặc xe quy đổi/giờ), trước khi chia hệ số giờ cao điểm.

    Trả kèm ghi chú và tổng thời gian đã đếm (giờ), None khi người dùng nhập thẳng lưu lượng giờ.
    """
    notes: list[str] = []
    volumes: dict[tuple[str, str], float] = {}
    if demand.volumes is not None:
        for v in demand.volumes:
            key = (v.entry, v.exit)
            if key in volumes:
                raise TrafficInputError(f"Cặp vào–ra {v.entry} → {v.exit} bị khai báo hai lần.")
            volumes[key] = v.volume_veh_h
        return volumes, notes, None
    assert demand.counts is not None and demand.pcu_factors is not None
    return _volumes_from_counts(demand.counts, demand.pcu_factors, revision)


def _volumes_from_counts(rows: list[CountRow], pcu: dict[str, float], revision: str):
    seen: set[tuple[datetime, str, str, str]] = set()
    sums: dict[tuple[str, str], float] = {}
    intervals: dict[tuple[str, str], set[datetime]] = {}
    for line, row in enumerate(rows, 1):
        if row.network_revision is not None and row.network_revision != revision:
            raise TrafficInputError(f"Số đếm dòng {line}: sai phiên bản mạng ({row.network_revision}).")
        try:
            stamp = datetime.fromisoformat(row.interval_start)
            # Quy về UTC để cùng một khoảng giờ viết khác kiểu hoặc khác múi giờ vẫn nhận ra là trùng.
            start = stamp.astimezone(UTC) if stamp.utcoffset() is not None else None
        except (ValueError, OverflowError) as error:
            raise TrafficInputError(f"Số đếm dòng {line}: khoảng giờ không hợp lệ.") from error
        if start is None or start.minute % 15 or start.second or start.microsecond:
            raise TrafficInputError(f"Số đếm dòng {line}: khoảng giờ phải ở mốc 15 phút và có múi giờ.")
        key = (start, row.entry, row.exit, row.vehicle_class)
        if key in seen:
            raise TrafficInputError(f"Số đếm dòng {line}: trùng khóa khoảng giờ, hướng và loại xe với dòng trước.")
        seen.add(key)
        if row.count is None:
            raise TrafficInputError(
                f"Số đếm dòng {line} ({row.entry} → {row.exit}, {row.vehicle_class}) để trống: không tự coi là 0, "
                "cần bổ sung hoặc bỏ khoảng giờ đó."
            )
        if row.vehicle_class not in pcu:
            raise TrafficInputError(f"Thiếu hệ số quy đổi pcu_factors cho loại xe {row.vehicle_class}.")
        od = (row.entry, row.exit)
        sums[od] = sums.get(od, 0.0) + row.count * pcu[row.vehicle_class]
        intervals.setdefault(od, set()).add(start)
    windows = {frozenset(v) for v in intervals.values()}
    if len(windows) != 1:
        raise TrafficInputError("Các cặp vào–ra không có cùng tập khoảng giờ đếm; không gộp được thành một giờ.")
    n = len(next(iter(windows)))
    hours = n * 0.25
    notes = [f"Lưu lượng giờ quy đổi từ {n} khoảng 15 phút (tổng {decimal_comma(hours)} giờ đếm)."]
    return {od: total / hours for od, total in sums.items()}, notes, hours
