"""Công thức phân tích thuần: Webster cho định thời, HCM 2000 cho độ trễ nút có đèn, BPR cho đoạn đường.

Dòng bão hòa, thời gian tổn thất, giới hạn chu kỳ, α, β và thời đoạn phân tích đều do người gọi truyền vào. Chỉ hai
hệ số k và I của công thức độ trễ là hằng số, ghi nguồn và điều kiện áp dụng ở bên dưới.
"""

from dataclasses import dataclass, field
from math import isfinite, sqrt

# HCM 2000 (Highway Capacity Manual, TRB), chương 16 "Signalized Intersections", số hạng trễ tăng thêm d2:
# k = 0,5 cho đèn chu kỳ cố định; I = 1,0 cho nút độc lập, không xét nút có đèn phía trước.
INCREMENTAL_DELAY_K = 0.5
UPSTREAM_FILTERING_I = 1.0


class TrafficInputError(ValueError):
    """Dữ liệu đầu vào thiếu hoặc mâu thuẫn; thông điệp tiếng Việt hiển thị cho người dùng."""


def decimal_comma(value: float) -> str:
    return f"{value:g}".replace(".", ",")


def free_flow_time(length_m: float, speed_mps: float, where: str) -> float:
    time = length_m / speed_mps
    if not isfinite(time):
        raise TrafficInputError(f"{where}: thời gian chạy tự do vượt phạm vi số tính được; kiểm chiều dài và tốc độ.")
    return time


def bpr_time(t0_s: float, flow: float, capacity: float, alpha: float, beta: float) -> float:
    """Thời gian chạy BPR t = t0·(1 + α·(v/c)^β), đơn vị theo t0."""
    if capacity <= 0:
        raise TrafficInputError("Năng lực đoạn đường phải lớn hơn 0.")
    try:
        time = t0_s * (1.0 + alpha * (max(flow, 0.0) / capacity) ** beta)
    except OverflowError:
        time = float("inf")
    if not isfinite(time):
        raise TrafficInputError(
            f"Hàm BPR vượt phạm vi số tính được (α = {alpha:g}, β = {beta:g}, v/c = {flow / capacity:.3g}); kiểm lại "
            "bpr_alpha, bpr_beta, lưu lượng và năng lực."
        )
    return time


def webster_optimal_cycle(lost_time_s: float, sum_critical_y: float) -> float:
    """Chu kỳ tối ưu Webster C0 = (1,5·L + 5)/(1 − Y); chỉ xác định khi Y < 1."""
    if sum_critical_y >= 1:
        raise TrafficInputError("Tổng tỷ số lưu lượng tới hạn Y ≥ 1: không có chu kỳ tối ưu Webster.")
    return (1.5 * lost_time_s + 5.0) / (1.0 - sum_critical_y)


def signal_delay(
    flow_veh_h: float, saturation_veh_h: float, cycle_s: float, green_ratio: float, period_h: float,
    k: float = INCREMENTAL_DELAY_K, upstream_i: float = UPSTREAM_FILTERING_I,
) -> float:
    """Độ trễ trung bình (s/xe) tại nút có đèn theo HCM 2000, chương 16: d = d1 + d2.

    d1 = 0,5·C·(1−λ)²/(1 − min(1, x)·λ): trễ đều.
    d2 = 900·T·[(x−1) + √((x−1)² + 8·k·I·x/(c·T))]: trễ tăng thêm do dòng xe đến ngẫu nhiên và do quá bão hòa.
    x = v/c, c = s·λ (xe/giờ), T tính bằng giờ. Liên tục và tăng theo lưu lượng, kể cả qua x = 1.
    Bỏ hệ số phối hợp đèn (PF = 1) và trễ do hàng chờ có sẵn đầu thời đoạn (d3 = 0).
    """
    if flow_veh_h <= 0:
        return 0.5 * cycle_s * (1 - green_ratio) ** 2
    capacity = saturation_veh_h * green_ratio
    x = flow_veh_h / capacity
    uniform = 0.5 * cycle_s * (1 - green_ratio) ** 2 / (1 - min(x, 1.0) * green_ratio)
    root = sqrt((x - 1) ** 2 + 8 * k * upstream_i * x / (capacity * period_h))
    delay = uniform + max(900.0 * period_h * ((x - 1) + root), 0.0)
    if not isfinite(delay):
        raise TrafficInputError(
            "Độ trễ nút có đèn vượt phạm vi số tính được; kiểm lại lưu lượng, dòng bão hòa, chu kỳ và thời đoạn."
        )
    return delay


@dataclass
class SignalPlanSpec:
    junction: str
    phases: list[tuple[str, list[str]]]
    lost_time_per_phase_s: float
    min_cycle_s: float
    max_cycle_s: float
    fixed_cycle_s: float | None
    saturation: dict[str, float]


@dataclass
class PhaseTiming:
    id: str
    connections: list[str]
    critical_y: float
    critical_connection: str | None
    green_s: float


@dataclass
class SignalTiming:
    cycle_s: float
    cycle_method: str
    lost_time_s: float
    sum_critical_y: float
    phases: list[PhaseTiming]
    green_ratio: dict[str, float]
    warnings: list[str] = field(default_factory=list)


def phase_flow_ratios(plan: SignalPlanSpec, flows: dict[str, float]) -> list[float]:
    """Tỷ số lưu lượng y_j của từng pha: Σ y_j nhỏ nhất sao cho mỗi hướng đủ xanh trên các pha của nó.

    Quy hoạch tuyến tính: min Σ y_j, với Σ_{j chứa i} y_j ≥ v_i/s_i cho mọi hướng i và y_j ≥ 0. Khi mỗi hướng chỉ ở
    một pha, nghiệm là tỷ số lớn nhất trong pha như Webster. Nếu nhiều nghiệm cùng tối ưu thì lấy nghiệm có Σ y_j²
    nhỏ nhất: chia đều nhất có thể, không pha nào bị bỏ đói vô cớ và thay đổi liên tục theo lưu lượng.
    """
    need: dict[tuple[int, ...], float] = {}
    for conn, saturation in plan.saturation.items():
        members = tuple(j for j, (_, conns) in enumerate(plan.phases) if conn in conns)
        need[members] = max(need.get(members, 0.0), flows.get(conn, 0.0) / saturation)
    top = max(need.values(), default=0.0)
    if not isfinite(top):
        raise TrafficInputError(f"Nút {plan.junction}: tỷ số lưu lượng/dòng bão hòa vượt phạm vi số tính được.")
    base = [need.get((j,), 0.0) for j in range(len(plan.phases))]
    shared = {members: y for members, y in need.items() if sum(base[j] for j in members) < y}
    if not shared:
        return base
    return [y * top for y in _split_shared([y / top for y in base], {m: y / top for m, y in shared.items()})]


def _split_shared(base: list[float], shared: dict[tuple[int, ...], float]) -> list[float]:
    import numpy as np
    from scipy.optimize import linprog, nnls

    n = len(base)
    cover = np.array([[float(j in members) for j in range(n)] for members in shared])
    ratios = np.array(list(shared.values()))
    solution = linprog(np.ones(n), A_ub=-cover, b_ub=-ratios, bounds=[(y, None) for y in base], method="highs")
    if not solution.success:  # pragma: no cover - bài toán luôn có nghiệm và bị chặn dưới
        raise TrafficInputError("Không chia được tỷ số lưu lượng cho các pha đèn; kiểm lại pha và lưu lượng.")
    # Nghiệm Σ y² nhỏ nhất trong các nghiệm tối ưu: bài toán khoảng cách nhỏ nhất Lawson–Hanson, giải bằng NNLS.
    limits = np.vstack([cover, np.eye(n), -np.ones((1, n))])
    bounds = np.concatenate([ratios, base, [-solution.fun * (1 + 1e-9)]])
    system, target = np.vstack([limits.T, bounds]), np.eye(n + 1)[n]
    try:
        weights, _ = nnls(system, target)
    except RuntimeError:  # không hội tụ: vẫn dùng được nghiệm quy hoạch tuyến tính
        return [float(y) for y in solution.x]
    residual = system @ weights - target
    even = -residual[:n] / residual[n] if residual[n] else solution.x
    return [float(y) for y in (even if (limits @ even >= bounds - 1e-7).all() else solution.x)]


def _critical_connection(members: list[str], phase: int, plan: SignalPlanSpec, ratios: list[float], flows) -> str | None:
    """Hướng quyết định xanh của pha: tỷ số lớn nhất trong các hướng vừa đủ xanh trên các pha của nó."""
    tight = []
    for conn in members:
        y = flows.get(conn, 0.0) / plan.saturation[conn]
        served = sum(r for r, (_, conns) in zip(ratios, plan.phases, strict=True) if conn in conns)
        if y > 0 and served <= y * (1 + 1e-6):
            tight.append((y, conn))
    return max(tight)[1] if tight and ratios[phase] > 0 else None


def webster_timing(plan: SignalPlanSpec, flows: dict[str, float]) -> SignalTiming:
    """Định thời theo Webster: chu kỳ tối ưu (chặn trong [Cmin, Cmax]) và chia xanh hữu hiệu theo y_j/Y."""
    warnings: list[str] = []
    lost = plan.lost_time_per_phase_s * len(plan.phases)
    ratios = phase_flow_ratios(plan, flows)
    total_y = sum(ratios)
    if plan.fixed_cycle_s is not None:
        cycle, method = plan.fixed_cycle_s, "co_dinh"
    elif total_y < 1:
        optimum = webster_optimal_cycle(lost, total_y)
        cycle = min(max(optimum, plan.min_cycle_s), plan.max_cycle_s)
        method = "webster_toi_uu"
        if cycle != optimum:
            method = "webster_bi_chan"
            warnings.append(
                f"Nút {plan.junction}: chu kỳ tối ưu Webster {optimum:.1f} s nằm ngoài [{plan.min_cycle_s:g}, "
                f"{plan.max_cycle_s:g}] s; dùng {cycle:.1f} s."
            )
    else:
        cycle, method = plan.max_cycle_s, "y_vuot_1"
        warnings.append(
            f"Nút {plan.junction}: tổng tỷ số lưu lượng tới hạn Y = {total_y:.3f} ≥ 1, không tồn tại chu kỳ tối "
            f"ưu Webster; tạm dùng chu kỳ tối đa {cycle:g} s. Nút quá tải ở mọi định thời."
        )
    effective_green = cycle - lost
    if effective_green <= 0 or not isfinite(effective_green):
        raise TrafficInputError(
            f"Nút {plan.junction}: chu kỳ {cycle:g} s không lớn hơn tổng thời gian tổn thất {lost:g} s."
        )
    phases = []
    for j, ((phase_id, members), y) in enumerate(zip(plan.phases, ratios, strict=True)):
        share = y / total_y if total_y > 0 else 1 / len(plan.phases)
        conn = _critical_connection(members, j, plan, ratios, flows)
        phases.append(PhaseTiming(phase_id, list(members), y, conn, effective_green * share))
    green_ratio: dict[str, float] = {}
    for phase in phases:
        for conn in phase.connections:
            green_ratio[conn] = green_ratio.get(conn, 0.0) + phase.green_s / cycle
    return SignalTiming(cycle, method, lost, total_y, phases, green_ratio, warnings)
