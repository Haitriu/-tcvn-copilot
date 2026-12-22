"""Phân bổ: tất cả hoặc không (giữ nguyên hướng rẽ) và cân bằng người dùng bằng Frank–Wolfe cho mạng nhỏ."""

import heapq
from collections.abc import Callable
from dataclasses import dataclass

from app.traffic.formulas import TrafficInputError
from app.traffic.limits import LINE_SEARCH_EVALUATIONS, Deadline
from app.traffic.network import Graph

type Costs = dict[str, float]  # khóa: "e:<cạnh>" hoặc "t:<hướng rẽ>", giá trị: giây
type Flows = dict[str, float]
type OD = dict[tuple[str, str], float]


def link_keys(graph: Graph) -> list[str]:
    return [f"e:{e}" for e in graph.edges] + [f"t:{t}" for t in graph.turns]


def shortest_paths(graph: Graph, costs: Costs, origin: str, destinations: set[str]) -> dict[str, list[str]]:
    """Dijkstra trên đồ thị trạng thái-cạnh để tôn trọng hướng rẽ được phép."""
    dist: dict[str, float] = {}
    prev: dict[str, tuple[str, str] | None] = {}
    heap: list[tuple[float, str]] = []
    for eid in graph.edges_from.get(origin, []):
        dist[eid], prev[eid] = costs[f"e:{eid}"], None
        heapq.heappush(heap, (dist[eid], eid))
    done: set[str] = set()
    while heap:
        d, eid = heapq.heappop(heap)
        if eid in done:
            continue
        done.add(eid)
        for tid in graph.out_turns[eid]:
            nxt = graph.turns[tid].to_edge
            nd = d + costs[f"t:{tid}"] + costs[f"e:{nxt}"]
            if nd < dist.get(nxt, float("inf")):
                dist[nxt], prev[nxt] = nd, (eid, tid)
                heapq.heappush(heap, (nd, nxt))
    paths: dict[str, list[str]] = {}
    for dest in destinations:
        ends = [(dist[eid], eid) for eid in graph.edges_to.get(dest, []) if eid in dist]
        if not ends:
            raise TrafficInputError(f"Không có đường đi từ {origin} đến {dest} trong mạng (kiểm hướng rẽ).")
        _, eid = min(ends)
        path = [f"e:{eid}"]
        while prev[eid] is not None:
            before, tid = prev[eid]  # type: ignore[misc]
            path += [f"t:{tid}", f"e:{before}"]
            eid = before
        paths[dest] = path[::-1]
    return paths


def all_or_nothing(graph: Graph, costs: Costs, od: OD, deadline: Deadline | None = None) -> tuple[Flows, float]:
    """Gán toàn bộ nhu cầu lên đường ngắn nhất; trả lưu lượng và tổng chi phí đường ngắn nhất (xe·s/giờ)."""
    flows = dict.fromkeys(link_keys(graph), 0.0)
    total = 0.0
    origins: dict[str, set[str]] = {}
    for o, d in od:
        origins.setdefault(o, set()).add(d)
    for o, dests in origins.items():
        if deadline is not None:
            deadline.check()
        paths = shortest_paths(graph, costs, o, dests)
        for d in dests:
            demand = od[(o, d)]
            for key in paths[d]:
                flows[key] += demand
                total += demand * costs[key]
    return flows, total


@dataclass
class FrankWolfeResult:
    flows: Flows
    iterations: int
    relative_gap: float
    converged: bool


def frank_wolfe(
    graph: Graph, cost_fn: Callable[[Flows], Costs], od: OD, *, max_iterations: int, tolerance: float,
    start: Flows | None = None, deadline: Deadline | None = None,
) -> FrankWolfeResult:
    """Frank–Wolfe với tìm bước bằng chia đôi trên đạo hàm Σ(y−x)·c(x+α(y−x)) = 0.

    Khoảng cách tương đối = (Σx·c(x) − Σ nhu cầu·chi phí ngắn nhất)/Σx·c(x).
    """
    deadline = deadline or Deadline()
    x = start
    if x is None:
        x = all_or_nothing(graph, cost_fn(dict.fromkeys(link_keys(graph), 0.0)), od, deadline)[0]
    gap = float("inf")
    for iteration in range(1, max_iterations + 1):
        costs = cost_fn(x)
        y, shortest = all_or_nothing(graph, costs, od, deadline)
        total = sum(x[k] * costs[k] for k in x)
        gap = (total - shortest) / total if total > 0 else 0.0
        if gap <= tolerance:
            return FrankWolfeResult(x, iteration - 1, max(gap, 0.0), True)
        direction = {k: y[k] - x[k] for k in x}

        def slope(alpha: float, direction=direction, x=x) -> float:
            deadline.check()
            c = cost_fn({k: x[k] + alpha * direction[k] for k in x})
            return sum(direction[k] * c[k] for k in x)

        lo, hi = 0.0, 1.0
        if slope(1.0) <= 0:
            step = 1.0
        else:
            for _ in range(LINE_SEARCH_EVALUATIONS):
                mid = (lo + hi) / 2
                if slope(mid) > 0:
                    hi = mid
                else:
                    lo = mid
            step = (lo + hi) / 2
        x = {k: x[k] + step * direction[k] for k in x}
    costs = cost_fn(x)
    _, shortest = all_or_nothing(graph, costs, od, deadline)
    total = sum(x[k] * costs[k] for k in x)
    gap = (total - shortest) / total if total > 0 else 0.0
    return FrankWolfeResult(x, max_iterations, max(gap, 0.0), gap <= tolerance)
