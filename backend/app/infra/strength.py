"""Ước tính sơ bộ uốn của kết cấu nhịp theo lý thuyết dầm Euler–Bernoulli. **Không phải tính toán kết cấu.**

Tiết diện nguyên lấy từ hình dạng khai báo, vật liệu đàn hồi tuyến tính, gối là điểm ở mỗi mép nhịp. Tải và vật liệu
do người dùng nhập. Không có dự ứng lực, cốt thép, nứt, từ biến, co ngót, cắt, xoắn, mỏi, ổn định, động lực, tải trọng
theo tiêu chuẩn hay phân bố ngang. Vì vậy chỉ trả số đo, không kết luận đạt hay không đạt.
"""

from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from app.infra.bridge import BridgeBuildError, _half, _section_at
from app.infra.models import Bridge, InfraModel, PositiveFinite
from app.infra.shape import ShapeError, girder_rings, section_properties

type NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
_PER_SPAN = 24
_STEPS = 48
NOTES = [
    "Ước tính sơ bộ, không phải tính toán kết cấu và không kết luận đạt hay không đạt.",
    "Chưa xét dự ứng lực, cốt thép, nứt, từ biến, lực cắt, xoắn, phân bố ngang và hệ số tải trọng.",
]


class StrengthInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheme: Literal["simple", "continuous"]
    e_mpa: PositiveFinite = Field(description="Mô đun đàn hồi (MPa).")
    density_kn_m3: NonNegative = Field(description="Trọng lượng riêng (kN/m³).")
    dead_kn_m: NonNegative = Field(0, description="Tĩnh tải thêm: lớp phủ, lan can (kN/m).")
    live_kn_m: NonNegative = Field(0, description="Tải rải đều trên toàn cầu (kN/m).")
    truck_kn: NonNegative = Field(0, description="Tổng tải một xe, coi là lực tập trung chạy dọc cầu (kN).")


class SpanResult(BaseModel):
    index: int
    length: float
    area_m2: float
    inertia_m4: float
    self_weight_kn: float
    deflection_mm: float  # lớn nhất, dương là võng xuống
    ratio: float | None  # chiều dài nhịp chia độ võng
    moment_max_knm: float
    moment_min_knm: float
    tension_mpa: float  # ứng suất kéo lớn nhất


class StrengthResult(BaseModel):
    sta: list[float]
    span: list[int]
    # Bao của mọi vị trí xe, cộng tải tĩnh.
    deflection_mm: list[float]
    moment_max_knm: list[float]
    moment_min_knm: list[float]
    tension_mpa: list[float]
    compression_mpa: list[float]
    reactions_kn: list[float]  # lớn nhất tại mỗi gối, chỉ từ kết cấu nhịp
    truck_sta: list[float]
    truck_deflection_mm: list[list[float]]  # độ võng tổng khi xe ở từng vị trí
    spans: list[SpanResult]
    notes: list[str]


def _stiffness(ei: float, h: float) -> np.ndarray:
    return ei / h**3 * np.array([[12, 6 * h, -12, 6 * h], [6 * h, 4 * h * h, -6 * h, 2 * h * h],
                                 [-12, -6 * h, 12, -6 * h], [6 * h, 2 * h * h, -6 * h, 4 * h * h]])


def _solve(h: np.ndarray, ei: np.ndarray, w: np.ndarray, supports: list[int], points: list[tuple[int, float]]):
    """Dầm liên tục trên các gối. Cột 0 là tải rải `w`, các cột sau là từng lực tập trung (nút, độ lớn).

    Trả độ võng (m, dương xuống) và mô men tại hai đầu mỗi phần tử (kNm, dương khi căng thớ dưới), phản lực gối (kN).
    """
    n = len(h) + 1
    k, f = np.zeros((2 * n, 2 * n)), np.zeros((2 * n, 1 + len(points)))
    for e, (length, stiff, load) in enumerate(zip(h, ei, w, strict=True)):
        dof = slice(2 * e, 2 * e + 4)
        k[dof, dof] += _stiffness(stiff, length)
        f[dof, 0] += load * length * np.array([1 / 2, length / 12, 1 / 2, -length / 12])
    for c, (node, size) in enumerate(points, 1):
        f[2 * node, c] += size
    fixed = [2 * s for s in supports]
    free = np.setdiff1d(np.arange(2 * n), fixed)
    u = np.zeros_like(f)
    u[free] = np.linalg.solve(k[np.ix_(free, free)], f[free])
    reactions = (f - k @ u)[fixed]
    moments = np.zeros((len(h), 2, f.shape[1]))
    for e, (length, stiff, load) in enumerate(zip(h, ei, w, strict=True)):
        ends = _stiffness(stiff, length) @ u[2 * e:2 * e + 4]
        ends[:, 0] -= load * length * np.array([1 / 2, length / 12, 1 / 2, -length / 12])
        moments[e] = np.array([-ends[1], ends[3]])
    return u[::2], -moments, reactions


def estimate(infra: InfraModel, bridge: Bridge, given: StrengthInput) -> StrengthResult:
    road, start = infra.road_view(bridge.alignment_id), bridge.sta_from
    sta, span_of, h, ei, self_weight, c_top, c_bottom, inertia, areas = [start], [], [], [], [], [], [], [], []
    for i, span in enumerate(bridge.spans):
        if span.deck_depth is None:
            raise BridgeBuildError(f"Nhịp {i + 1} thiếu chiều cao kết cấu.")
        for k in range(_PER_SPAN):
            step = span.length / _PER_SPAN
            middle = start + (k + 0.5) * step
            section = _section_at(road, middle)
            try:
                p = section_properties(*girder_rings(
                    span.shape, _half(road, section, middle, "left")[0], _half(road, section, middle, "right")[0], span.deck_depth))
            except ShapeError as exc:
                raise BridgeBuildError(f"Nhịp {i + 1}: {exc}") from exc
            sta.append(start + (k + 1) * step)
            span_of.append(i)
            h.append(step)
            ei.append(given.e_mpa * 1000 * p.inertia)
            self_weight.append(p.area * given.density_kn_m3)
            areas.append(p.area)
            inertia.append(p.inertia)
            c_top.append(p.centroid)
            c_bottom.append(span.deck_depth - p.centroid)
        start += span.length
    count, spans = len(h), len(bridge.spans)
    h_, ei_, w = np.array(h), np.array(ei), np.array(self_weight) + given.dead_kn_m + given.live_kn_m
    stops = sorted({round(i * count / _STEPS) for i in range(_STEPS + 1)}) if given.truck_kn else []
    load = [(node, given.truck_kn) for node in stops]
    cases = 1 + len(load)
    sag, moment, reaction = np.zeros((count + 1, cases)), np.zeros((count, 2, cases)), np.zeros((spans + 1, cases))
    if given.scheme == "continuous":
        sag, moment, reaction = _solve(h_, ei_, w, [i * _PER_SPAN for i in range(spans + 1)], load)
    else:
        for i in range(spans):
            a, b = i * _PER_SPAN, (i + 1) * _PER_SPAN
            # Xe đứng đúng mép nhịp chỉ đè lên gối, tính cho nhịp bên trái để không cộng hai lần.
            local = [(node - a, size if a < node <= b or (i == 0 and node == 0) else 0.0) for node, size in load]
            local = [(min(max(node, 0), _PER_SPAN), size) for node, size in local]
            part, bend, react = _solve(h_[a:b], ei_[a:b], w[a:b], [0, _PER_SPAN], local)
            sag[a:b + 1] += part
            moment[a:b] = bend
            reaction[i:i + 2] += react
    total = sag[:, :1] + sag[:, 1:] if load else sag
    bending = moment[..., :1] + moment[..., 1:] if load else moment
    react = reaction[:, :1] + reaction[:, 1:] if load else reaction
    high, low = bending.max(axis=2), bending.min(axis=2)  # theo phần tử và đầu phần tử
    top, bottom, i_ = np.array(c_top)[:, None], np.array(c_bottom)[:, None], np.array(inertia)[:, None]
    tension = np.maximum(high * bottom, -low * top) / i_ / 1000
    compression = np.maximum(high * top, -low * bottom) / i_ / 1000

    def nodal(values: np.ndarray, pick=np.maximum) -> np.ndarray:
        """Giá trị tại nút là giá trị bất lợi hơn của hai phần tử hai bên."""
        out = np.empty(count + 1)
        out[0], out[-1] = values[0, 0], values[-1, 1]
        out[1:-1] = pick(values[:-1, 1], values[1:, 0])
        return out

    worst = total.max(axis=1)
    results = []
    for i, span in enumerate(bridge.spans):
        a, b = i * _PER_SPAN, (i + 1) * _PER_SPAN
        down = float(worst[a:b + 1].max())
        results.append(SpanResult(
            index=i, length=span.length, area_m2=round(areas[(a + b) // 2], 4), inertia_m4=round(inertia[(a + b) // 2], 5),
            self_weight_kn=round(float(np.dot(self_weight[a:b], h[a:b])), 1), deflection_mm=round(down * 1000, 2),
            ratio=round(span.length / down) if down > 1e-9 else None, moment_max_knm=round(float(high[a:b].max()), 1),
            moment_min_knm=round(float(low[a:b].min()), 1), tension_mpa=round(float(max(tension[a:b].max(), 0)), 2),
        ))
    notes = list(NOTES)
    if any(s.shape is None for s in bridge.spans):
        notes.append("Có nhịp chưa khai báo hình dạng dầm nên tính như khối đặc: nặng và cứng hơn dầm thật.")
    if len(bridge.piers) != spans - 1:
        notes.append("Số trụ khai báo không khớp số nhịp. Phép tính vẫn coi mỗi mép nhịp có một gối.")
    return StrengthResult(
        sta=np.round(sta, 3).tolist(), span=span_of, deflection_mm=np.round(worst * 1000, 3).tolist(),
        moment_max_knm=np.round(nodal(high), 1).tolist(), moment_min_knm=np.round(nodal(low, np.minimum), 1).tolist(),
        tension_mpa=np.round(np.maximum(nodal(tension), 0), 3).tolist(),
        compression_mpa=np.round(np.maximum(nodal(compression), 0), 3).tolist(),
        reactions_kn=np.round(react.max(axis=1), 1).tolist(), truck_sta=[round(sta[n], 3) for n in stops],
        truck_deflection_mm=np.round(total.T * 1000, 3).tolist() if load else [], spans=results, notes=notes,
    )
