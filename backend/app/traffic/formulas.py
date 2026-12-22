"""Công thức phân tích thuần: Webster cho nút có đèn, BPR cho đoạn đường.

Không có trị số mặc định nào ở đây: dòng bão hòa, thời gian tổn thất, giới hạn chu kỳ, α, β và thời đoạn phân
tích đều do người gọi truyền vào.
"""

from dataclasses import dataclass, field
from math import isfinite


class TrafficInputError(ValueError):
    """Dữ liệu đầu vào thiếu hoặc mâu thuẫn; thông điệp tiếng Việt hiển thị cho người dùng."""


def bpr_time(t0_s: float, flow: float, capacity: float, alpha: float, beta: float) -> float:
    """Thời gian chạy BPR t = t0·(1 + α·(v/c)^β), đơn vị theo t0."""
    if capacity <= 0:
        raise TrafficInputError("Năng lực đoạn đường phải lớn hơn 0.")
    return t0_s * (1.0 + alpha * (max(flow, 0.0) / capacity) ** beta)


def webster_optimal_cycle(lost_time_s: float, sum_critical_y: float) -> float:
    """Chu kỳ tối ưu Webster C0 = (1,5·L + 5)/(1 − Y); chỉ xác định khi Y < 1."""
    if sum_critical_y >= 1:
        raise TrafficInputError("Tổng tỷ số lưu lượng tới hạn Y ≥ 1: không có chu kỳ tối ưu Webster.")
    return (1.5 * lost_time_s + 5.0) / (1.0 - sum_critical_y)


def webster_delay(flow_veh_h: float, saturation_veh_h: float, cycle_s: float, green_ratio: float) -> float:
    """Độ trễ trung bình Webster (s/xe), ba số hạng; chỉ dùng khi v/c < 1.

    d = C(1−λ)²/(2(1−λx)) + x²/(2q(1−x)) − 0,65·(C/q²)^(1/3)·x^(2+5λ), q tính bằng xe/giây.
    """
    capacity = saturation_veh_h * green_ratio
    uniform_zero = cycle_s * (1 - green_ratio) ** 2 / 2
    if flow_veh_h <= 0:
        return uniform_zero
    x = flow_veh_h / capacity
    if x >= 1:
        raise TrafficInputError("Webster chỉ áp dụng khi v/c < 1.")
    q = flow_veh_h / 3600.0
    uniform = cycle_s * (1 - green_ratio) ** 2 / (2 * (1 - green_ratio * x))
    random = x**2 / (2 * q * (1 - x))
    correction = 0.65 * (cycle_s / q**2) ** (1 / 3) * x ** (2 + 5 * green_ratio)
    return max(uniform + random - correction, 0.0)


def oversaturated_delay(vc: float, cycle_s: float, green_ratio: float, period_h: float) -> float:
    """Xấp xỉ hàng chờ tất định khi v/c ≥ 1 (Webster không còn đúng).

    d = C(1−λ)/2 + T(x−1)/2: số hạng đều tại x = 1 cộng trễ trung bình do hàng chờ tăng tuyến tính trong
    thời đoạn T (giây); giả thiết hàng chờ được giải tỏa sau thời đoạn.
    """
    return cycle_s * (1 - green_ratio) / 2 + period_h * 3600.0 * max(vc - 1, 0.0) / 2


def route_choice_delay(vc: float, cycle_s: float, green_ratio: float, period_h: float) -> float:
    """Chi phí độ trễ dùng khi chọn đường (Frank–Wolfe), định thời giữ cố định.

    Số hạng đều Webster (x chặn ở 1) cộng trễ quá bão hòa tất định: liên tục, không giảm theo lưu lượng.
    Bỏ số hạng ngẫu nhiên của Webster vì nó tiến ra vô cùng khi x → 1.
    """
    x = min(max(vc, 0.0), 1.0)
    uniform = cycle_s * (1 - green_ratio) ** 2 / (2 * (1 - green_ratio * x))
    return uniform + period_h * 3600.0 * max(vc - 1, 0.0) / 2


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


def webster_timing(plan: SignalPlanSpec, flows: dict[str, float]) -> SignalTiming:
    """Định thời theo Webster: chu kỳ tối ưu (chặn trong [Cmin, Cmax]) và chia xanh hữu hiệu theo Y_j/Y."""
    warnings: list[str] = []
    lost = plan.lost_time_per_phase_s * len(plan.phases)
    critical: list[tuple[float, str | None]] = []
    for _phase_id, members in plan.phases:
        ratios = [(flows.get(c, 0.0) / plan.saturation[c], c) for c in members]
        critical.append(max(ratios))
    total_y = sum(y for y, _ in critical)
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
    for (phase_id, members), (y, conn) in zip(plan.phases, critical, strict=True):
        share = y / total_y if total_y > 0 else 1 / len(plan.phases)
        phases.append(PhaseTiming(phase_id, list(members), y, conn if y > 0 else None, effective_green * share))
    green_ratio: dict[str, float] = {}
    for phase in phases:
        for conn in phase.connections:
            green_ratio[conn] = green_ratio.get(conn, 0.0) + phase.green_s / cycle
    return SignalTiming(cycle, method, lost, total_y, phases, green_ratio, warnings)
