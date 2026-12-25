"""Hợp đồng JSON cho POST /traffic/estimate.

Mạng dùng lại cách mô tả nút/cạnh/hướng rẽ của mẫu G4-01 (PlainXML: `from`, `to`, `numLanes`, `speed`) và
số đếm theo dòng của mẫu G4-02 (`interval_start`, `entry`, `exit`, `vehicle_class`, `count`). Mọi tham số kỹ
thuật (dòng bão hòa, thời gian tổn thất, hệ số giờ cao điểm, năng lực, α, β) là bắt buộc, không có mặc định. Riêng
thời đoạn phân tích T để trống được: lấy tổng thời gian đã đếm, hoặc giả định 1 giờ và ghi rõ trong kết quả.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

type Ident = Annotated[str, Field(min_length=1, max_length=100)]
type Positive = Annotated[FiniteFloat, Field(gt=0)]
type NonNegative = Annotated[FiniteFloat, Field(ge=0)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Node(_Strict):
    id: Ident
    x: FiniteFloat | None = None
    y: FiniteFloat | None = None


class Edge(_Strict):
    id: Ident
    from_: Ident = Field(alias="from")
    to: Ident
    num_lanes: Annotated[int, Field(ge=1, le=20)] | None = Field(default=None, description="Chỉ để tham khảo")
    length_m: Positive
    free_flow_speed_mps: Positive
    capacity_veh_h: Positive = Field(description="Năng lực đoạn (xe/giờ), bắt buộc, không suy từ số làn")


class Connection(_Strict):
    id: Ident | None = Field(default=None, description="Mặc định '<from>-><to>'")
    from_: Ident = Field(alias="from")
    to: Ident
    saturation_flow_veh_h: Positive | None = Field(
        default=None, description="Dòng bão hòa nhóm làn (xe/giờ xanh); bắt buộc nếu thuộc nút có đèn"
    )


class Phase(_Strict):
    id: Ident
    connections: list[Ident] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def _unique(self) -> "Phase":
        repeated = sorted({c for c in self.connections if self.connections.count(c) > 1})
        if repeated:
            raise ValueError(f"Pha {self.id} liệt kê hướng rẽ {', '.join(repeated)} nhiều lần")
        return self


class SignalPlan(_Strict):
    phases: list[Phase] = Field(min_length=1, max_length=12)
    lost_time_per_phase_s: NonNegative
    min_cycle_s: Positive
    max_cycle_s: Positive
    cycle_s: Positive | None = Field(default=None, description="Chu kỳ cố định; bỏ trống để dùng tối ưu Webster")

    @model_validator(mode="after")
    def _bounds(self) -> "SignalPlan":
        if self.max_cycle_s < self.min_cycle_s:
            raise ValueError("max_cycle_s phải lớn hơn hoặc bằng min_cycle_s")
        if len({p.id for p in self.phases}) != len(self.phases):
            raise ValueError("Mã pha bị trùng")
        return self


class Junction(_Strict):
    id: Ident
    control: Literal["signal", "uncontrolled"]
    signal: SignalPlan | None = None

    @model_validator(mode="after")
    def _signal(self) -> "Junction":
        if self.control == "signal" and self.signal is None:
            raise ValueError(f"Nút {self.id} có đèn nhưng thiếu signal (pha, thời gian tổn thất, chu kỳ)")
        if self.control == "uncontrolled" and self.signal is not None:
            raise ValueError(f"Nút {self.id} không đèn nhưng có signal")
        return self


class Network(_Strict):
    revision: Ident
    nodes: list[Node] = Field(min_length=2, max_length=1000)
    edges: list[Edge] = Field(min_length=1, max_length=2000)
    connections: list[Connection] = Field(default_factory=list, max_length=5000)
    junctions: list[Junction] = Field(default_factory=list, max_length=500)


class Volume(_Strict):
    entry: Ident
    exit: Ident
    volume_veh_h: NonNegative


class CountRow(_Strict):
    network_revision: Ident | None = None
    interval_start: str = Field(max_length=40)
    entry: Ident
    exit: Ident
    vehicle_class: Ident
    count: Annotated[int, Field(ge=0)] | None


class Demand(_Strict):
    peak_hour_factor: Annotated[FiniteFloat, Field(gt=0, le=1)]
    analysis_period_h: Annotated[FiniteFloat, Field(gt=0, le=24)] | None = Field(
        default=None,
        description="Thời đoạn phân tích T (giờ). Để trống: tổng thời gian đã đếm nếu dùng counts, nếu không thì giả "
        "định 1 giờ (chưa duyệt)",
    )
    volumes: list[Volume] | None = Field(default=None, max_length=5000)
    counts: list[CountRow] | None = Field(default=None, max_length=50000)
    pcu_factors: dict[Ident, Positive] | None = Field(default=None, description="Hệ số quy đổi theo loại xe")

    @model_validator(mode="after")
    def _source(self) -> "Demand":
        if (self.volumes is None) == (self.counts is None):
            raise ValueError("Cần đúng một trong hai: volumes (xe/giờ) hoặc counts (số đếm 15 phút)")
        if self.counts is not None and not self.pcu_factors:
            raise ValueError("Dùng counts thì phải khai báo pcu_factors cho từng loại xe")
        return self


class BprParameters(_Strict):
    bpr_alpha: NonNegative
    bpr_beta: Positive


class Assignment(_Strict):
    method: Literal["fixed", "user_equilibrium"]
    max_iterations: Annotated[int, Field(ge=1, le=5000)] = 500
    relative_gap: Annotated[FiniteFloat, Field(gt=0, lt=1)] = 1e-5
    signal_iterations: Annotated[int, Field(ge=1, le=50)] = 10


class BridgeLink(_Strict):
    length_m: Positive
    free_flow_speed_mps: Positive
    capacity_veh_h: Positive


class GradeSeparate(_Strict):
    op: Literal["grade_separate"]
    connection: Ident
    bridge: BridgeLink


class RemovePhase(_Strict):
    op: Literal["remove_phase"]
    junction: Ident
    phase: Ident


class SetEdgeCapacity(_Strict):
    op: Literal["set_edge_capacity"]
    edge: Ident
    capacity_veh_h: Positive


class SetSaturationFlow(_Strict):
    op: Literal["set_saturation_flow"]
    connection: Ident
    saturation_flow_veh_h: Positive


type Operation = Annotated[
    GradeSeparate | RemovePhase | SetEdgeCapacity | SetSaturationFlow, Field(discriminator="op")
]


class Project(_Strict):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    operations: list[Operation] = Field(min_length=1, max_length=200)


class EstimateRequest(_Strict):
    note: Annotated[str, Field(max_length=2000)] | None = None
    network: Network
    demand: Demand
    parameters: BprParameters
    assignment: Assignment
    project: Project


class OptionsRequest(_Strict):
    """Tìm hướng nên làm cầu vượt: cùng mạng và lưu lượng, thử lần lượt từng hướng với một loại cầu."""

    note: Annotated[str, Field(max_length=2000)] | None = None
    network: Network
    demand: Demand
    parameters: BprParameters
    bridge: BridgeLink = Field(description="Cầu dùng chung cho mọi phương án; năng lực tính cho một chiều")

    @property
    def assignment(self) -> Assignment:
        return Assignment(method="fixed")
