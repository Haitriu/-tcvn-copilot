"""Ước tính sơ bộ uốn của kết cấu nhịp theo lý thuyết dầm Euler–Bernoulli. **Không phải tính toán kết cấu.**

Tiết diện nguyên lấy từ hình dạng khai báo, vật liệu đàn hồi tuyến tính, gối là điểm ở mỗi mép nhịp. Tải và vật liệu
do người dùng nhập. Không có dự ứng lực, cốt thép, nứt, từ biến, co ngót, cắt, xoắn, mỏi, ổn định, động lực, tải trọng
theo tiêu chuẩn hay phân bố ngang. Vì vậy chỉ trả số đo, không kết luận đạt hay không đạt.
"""

from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.linalg import cho_solve_banded, cholesky_banded

from app.infra.bridge import BridgeBuildError, _half, _section_at
from app.infra.models import Bridge, InfraModel, PositiveFinite
from app.infra.shape import ShapeError, girder_rings, section_properties

type NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
_PER_SPAN = 24
_FRAMES = 120  # số vị trí xe trả về để vẽ; bao nội lực vẫn tính trên mọi vị trí
_BLOCK = 96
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


class _Beam:
    """Dầm liên tục trên các gối `supports` (chỉ số nút). Ma trận dải nên bộ nhớ chỉ tăng theo số phần tử."""

    def __init__(self, h: np.ndarray, ei: np.ndarray, supports: list[int]) -> None:
        self.n, self.h, self.fixed = len(h) + 1, h, np.array(supports) * 2
        self.k = np.stack([_stiffness(stiff, length) for length, stiff in zip(h, ei, strict=True)])
        band = np.zeros((4, 2 * self.n))  # band[3 + i - j, j] = K[i, j] với i <= j
        for i in range(4):
            for j in range(i, 4):
                np.add.at(band, (3 + i - j, 2 * np.arange(len(h)) + j), self.k[:, i, j])
        for d in self.fixed:
            band[:3, d] = 0
            for away in range(1, 4):
                if d + away < 2 * self.n:
                    band[3 - away, d + away] = 0
        self.factor = cholesky_banded(band)

    def solve(self, w: np.ndarray, points: list[tuple[int, float]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Mỗi cột là một trường hợp tải: tải rải `w` cộng một lực tập trung (nút, độ lớn).

        Trả độ võng (m, dương xuống), mô men tại hai đầu phần tử (kNm, dương khi căng thớ dưới), phản lực gối (kN).
        """
        even = (w * self.h)[:, None] * np.stack([np.full_like(self.h, 1 / 2), self.h / 12, np.full_like(self.h, 1 / 2), -self.h / 12], axis=1)
        dof = 2 * np.arange(len(self.h))[:, None] + np.arange(4)
        f = np.zeros((2 * self.n, len(points)))
        np.add.at(f, dof, even[:, :, None])
        for case, (node, size) in enumerate(points):
            f[2 * node, case] += size
        load = f.copy()
        f[self.fixed] = 0
        u = cho_solve_banded((self.factor, False), f)
        ends = np.einsum("eij,ejc->eic", self.k, u[dof])
        reaction = load[self.fixed].copy()
        inner = np.zeros_like(f)
        np.add.at(inner, dof, ends)
        reaction -= inner[self.fixed]
        ends -= even[:, :, None]
        return u[::2], np.stack([ends[:, 1], -ends[:, 3]], axis=1), reaction


def _frames(count: int, stride: int) -> list[int]:
    """Vị trí xe trả về để vẽ. Bước không chia hết cho số phần tử mỗi nhịp, nếu không xe chỉ đứng trên gối."""
    most = max(24, min(_FRAMES, 120_000 // (count + 1)))
    step = max(1, -(-(count // stride) // most))
    while step > 1 and step * stride % _PER_SPAN == 0:
        step += 1
    return sorted({*range(0, count + 1, stride * step), count})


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
    joints = [i * _PER_SPAN for i in range(spans + 1)]
    # Nhịp rời thì mỗi nhịp là một dầm riêng. Xe đứng tại mọi nút (cầu dài: cách một nút, vẫn có giữa mỗi nhịp).
    beams = [joints] if given.scheme == "continuous" else [joints[i:i + 2] for i in range(spans)]
    stride = 1 if count <= 480 else 2
    frames = _frames(count, stride) if given.truck_kn else []
    worst, still, moving = np.zeros(count + 1), np.zeros(spans + 1), np.zeros(spans + 1)
    high, low = np.zeros((count, 2)), np.zeros((count, 2))  # theo phần tử và đầu phần tử
    shown = np.zeros((len(frames), count + 1))
    row = {node: i for i, node in enumerate(frames)}
    for supports in beams:
        a, b = supports[0], supports[-1]
        beam = _Beam(h_[a:b], ei_[a:b], [s - a for s in supports])
        cases = [(node - a, given.truck_kn) for node in range(a, b + 1, stride)] if given.truck_kn else [(0, 0.0)]
        alone, top_react = np.zeros(len(supports)), np.full(len(supports), -np.inf)
        for k in range(0, len(cases), _BLOCK):
            block = cases[k:k + _BLOCK]
            sag, moment, react = beam.solve(w[a:b], block)
            if k == 0:  # xe đứng trên gối đầu tiên: dầm như không có xe
                alone = react[:, 0].copy()
                alone[0] -= block[0][1]
                high[a:b], low[a:b] = moment[..., 0], moment[..., 0]
                shown[:, a:b + 1] = sag[:, 0]
            np.maximum(worst[a:b + 1], sag.max(axis=1), out=worst[a:b + 1])
            np.maximum(high[a:b], moment.max(axis=2), out=high[a:b])
            np.minimum(low[a:b], moment.min(axis=2), out=low[a:b])
            np.maximum(top_react, react.max(axis=1), out=top_react)
            for case, (node, _) in enumerate(block):
                if node + a in row and 0 < node < b - a:
                    shown[row[node + a], a:b + 1] = sag[:, case]
        first = supports[0] // _PER_SPAN
        at = slice(first, first + len(supports))
        still[at] += alone
        moving[at] = np.maximum(moving[at], top_react - alone)  # hai dầm rời chung một gối: xe chỉ ở một bên
    top, bottom, i_ = np.array(c_top)[:, None], np.array(c_bottom)[:, None], np.array(inertia)[:, None]
    tension = np.maximum(high * bottom, -low * top) / i_ / 1000
    compression = np.maximum(high * top, -low * bottom) / i_ / 1000

    def nodal(values: np.ndarray, pick=np.maximum) -> np.ndarray:
        """Giá trị tại nút là giá trị bất lợi hơn của hai phần tử hai bên."""
        out = np.empty(count + 1)
        out[0], out[-1] = values[0, 0], values[-1, 1]
        out[1:-1] = pick(values[:-1, 1], values[1:, 0])
        return out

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
        reactions_kn=np.round(still + moving, 1).tolist(), truck_sta=[round(sta[n], 3) for n in frames],
        truck_deflection_mm=np.round(shown * 1000, 3).tolist() if frames else [], spans=results, notes=notes,
    )
