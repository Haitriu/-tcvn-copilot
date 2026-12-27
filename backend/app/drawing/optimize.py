"""Đề xuất biến thể tuyến làm giảm vi phạm của bộ luật hiện có. Không tự quyết, không ghi đè thiết kế gốc.

Biến thiết kế: bán kính cung tròn, chiều dài clothoid (giữ IP và góc chuyển hướng, giải lại tiếp đầu/tiếp
cuối), cao độ PVI và chiều dài đường cong đứng. Khi người dùng cho phép (`ip_shift_max_m`), IP cũng được dời, nhưng
chỉ sau khi các biến kia không giảm thêm được vi phạm. Cấp đường, tốc độ thiết kế, mặt cắt ngang, điểm đầu và điểm
cuối tuyến không đổi.

Mục tiêu so sánh theo thứ tự: (1) tổng trọng số vi phạm `fail` theo mức độ, (2) số nhà bị chạm, (3) chi phí, (4) độ
lệch chuẩn hóa so với thiết kế gốc. Số nhà và chi phí chỉ tham gia khi người gọi truyền `houses`, `cost`; không
truyền thì khối lượng đào đắp chỉ được ước tính riêng trong `earthwork.py`.

Tìm kiếm: coordinate descent tất định trên lưới ứng viên, mỗi lần chạy bộ luật tính một đơn vị `budget`.
Ứng viên lấy từ bội số của giá trị hiện tại và từ chính ngưỡng của bộ luật đang dùng (chỉ đọc, không đặt
ngưỡng mới). Các trọng số và thang chuẩn hóa độ lệch là giả định minh họa, chưa duyệt.
"""

from cmath import exp, phase
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from math import ceil, floor, isfinite, log, pi
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    NonNegativeFloat,
    PositiveFloat,
    model_validator,
)

from app.drawing.checks import Evaluation, evaluate
from app.drawing.corridor import edges_at
from app.drawing.geometry import elev_at, point_at
from app.drawing.geometry.tangents import (
    ANGLE_TOLERANCE_RAD,
    POSITION_TOLERANCE_M,
    CurveSpec,
    TangentError,
    TangentFrame,
    decompose,
    end_point,
    junction_errors,
    move_points,
    rebuild,
    station_map,
    with_horizontal,
)
from app.drawing.models import (
    Arc,
    Measurement,
    Requirement,
    RoadModel,
    RuleMode,
    Severity,
    Spiral,
    Superelevation,
    VerticalPoint,
    Violation,
)
from app.drawing.rules import Rule

LABEL = "Đề xuất dựa trên bộ luật demo chưa duyệt; cần kỹ sư quyết định."
EARTHWORK_NOTE = (
    "Khối lượng đào đắp không tham gia xếp hạng phương án, chỉ được ước tính riêng để tham khảo."
)
COST_NOTE = (
    "Khi số vi phạm và số nhà phải chạm như nhau, hệ thống chọn phương án rẻ hơn theo đơn giá bạn nhập. Khối lượng tính "
    "trên mô hình bề mặt khoảng 30 m (gồm cả nhà và cây). Chưa xét mực nước lũ, thoát nước, nền đất yếu, tĩnh không và công trình bên dưới."
)
GEO_NOTE = "Luật địa lý G-* (ranh giới, giao cắt, đào đắp) không được chạy lại cho biến thể; cần chạy xử lý lại."
# Trọng số xếp hạng theo mức độ: giả định minh họa, chưa duyệt.
WEIGHTS: dict[Severity, float] = {"high": 100.0, "medium": 10.0, "low": 1.0, "info": 0.0}
# Thang chuẩn hóa độ lệch (giả định minh họa): bán kính theo tỷ lệ, chiều dài theo max(gốc, 100 m), cao độ theo 1 m.
_LENGTH_SCALE_M = 100.0
_ELEV_SCALE_M = 1.0
_RADIUS_FACTORS = (0.5, 0.75, 0.9, 1.1, 1.25, 1.5, 2.0, 3.0)
_LENGTH_FACTORS = (0.5, 1.5, 2.0, 3.0)
_ELEV_STEPS = (0.25, 0.5, 1.0, 2.0, 5.0)
# Chỉ đổi thiết kế để lấy phần rẻ hơn từ 1% trở lên, vì khối lượng trên địa hình 30 m không chính xác hơn mức đó (giả định).
_COST_MIN_GAIN = 0.01
_COST_ELEV_STEPS = (*_ELEV_STEPS, 10.0)

# Dời IP: thử theo tỉ lệ của khoảng cho phép, tám hướng quanh phân giác; 50 m tính là một đơn vị độ lệch.
_SHIFT_STEPS = (0.1, 0.25, 0.5, 1.0)
_SHIFT_SHRINK = (0.5, 0.75, 0.9)
# Nhích quanh chỗ đã dời để tránh nhà (m).
_SHIFT_NUDGE_M = (10.0, 25.0, 50.0)
_SHIFT_SCALE_M = 50.0
SHIFT_NOTE = (
    "Phương án dời đỉnh tuyến làm đổi vị trí đường. Chưa xét nhà cửa, đất đai, công trình ngầm và chi phí giải phóng "
    "mặt bằng dọc vị trí mới."
)
HOUSES_NOTE = (
    "Khi số vi phạm như nhau, hệ thống chọn phương án chạm ít nhà hơn theo OpenStreetMap. Dữ liệu này còn thiếu nhiều "
    "nhà. Chưa xét đất đai, công trình ngầm và chi phí giải phóng mặt bằng."
)
_COMPASS = ("Đông", "Đông Bắc", "Bắc", "Tây Bắc", "Tây", "Tây Nam", "Nam", "Đông Nam")

type Parameter = Literal["radius", "spiral", "spiral_in", "spiral_out", "pvi_elev", "vertical_curve", "ip_shift"]


class Bounds(BaseModel):
    """Giới hạn do người dùng đặt cho không gian tìm kiếm. Điểm đầu, điểm cuối tuyến luôn giữ nguyên."""

    model_config = ConfigDict(extra="forbid")

    horizontal: bool = Field(True, description="Cho phép đổi bình đồ (bán kính, clothoid).")
    vertical: bool = Field(True, description="Cho phép đổi trắc dọc (cao độ PVI, chiều dài cong đứng).")
    radius_ratio: tuple[PositiveFloat, PositiveFloat] = Field(
        (0.5, 4.0), description="Bán kính mới / bán kính gốc phải nằm trong khoảng này."
    )
    radius_min_m: PositiveFloat | None = None
    radius_max_m: PositiveFloat | None = None
    spiral_max_m: NonNegativeFloat | None = Field(None, description="Chiều dài clothoid tối đa (m).")
    allow_add_spiral: bool = Field(True, description="Cho phép thêm clothoid ở đầu cung chưa có.")
    allow_remove_spiral: bool = Field(False, description="Cho phép bỏ clothoid đang có.")
    ip_shift_max_m: FiniteFloat = Field(
        0, ge=0, le=500, description="Khoảng dời tối đa của mỗi đỉnh tuyến (m). 0 là giữ nguyên mọi đỉnh."
    )
    pvi_elev_delta_max_m: NonNegativeFloat = Field(15.0, description="Độ thay đổi cao độ PVI tối đa (m).")
    curve_length_ratio: tuple[PositiveFloat, PositiveFloat] = Field(
        (0.5, 10.0), description="Chiều dài cong đứng mới / gốc phải nằm trong khoảng này."
    )
    curve_length_max_m: PositiveFloat | None = None
    fixed_stations: list[FiniteFloat] = Field(
        default_factory=list,
        description="Lý trình gốc phải giữ nguyên vị trí mặt bằng và cao độ, vd giao với đường hiện hữu.",
    )
    fixed_tolerance_m: PositiveFloat = 0.01
    frozen: list[str] = Field(default_factory=list, description="Mã biến không được đổi, vd 'h0.radius', 'v1.elev'.")

    @model_validator(mode="after")
    def _ordered(self) -> "Bounds":
        for lo, hi in (self.radius_ratio, self.curve_length_ratio):
            if lo > hi:
                raise ValueError("Cận dưới phải không lớn hơn cận trên")
        if self.radius_min_m and self.radius_max_m and self.radius_min_m > self.radius_max_m:
            raise ValueError("radius_min_m phải không lớn hơn radius_max_m")
        return self


class Change(BaseModel):
    variable: str
    parameter: Parameter
    target: str
    sta: float
    before: float
    after: float
    unit: str


class ViolationRef(BaseModel):
    rule_id: str
    title: str
    severity: Severity
    sta_from: float
    sta_to: float
    measured: Measurement
    required: Requirement

    @classmethod
    def of(cls, v: Violation) -> "ViolationRef":
        return cls(
            rule_id=v.rule_id,
            title=v.title,
            severity=v.severity,
            sta_from=v.sta_from,
            sta_to=v.sta_to,
            measured=v.measured,
            required=v.required,
        )


class Variant(BaseModel):
    rank: int
    label: str = LABEL
    changes: list[Change]
    fail_count_before: int
    fail_count_after: int
    score_before: float
    score_after: float
    deviation: float
    houses_before: int | None = None  # nhà chạm mặt đường; None khi không xét nhà
    houses_after: int | None = None
    length_before_m: float
    length_after_m: float
    resolved: list[ViolationRef]
    remaining: list[ViolationRef]
    new: list[ViolationRef]
    explanation: str
    model: RoadModel


class Proposal(BaseModel):
    label: str = LABEL
    found: bool
    message: str
    budget: int
    runs: int
    fail_count: int
    score: float
    baseline: list[ViolationRef]
    variants: list[Variant]
    notes: list[str]


@dataclass(frozen=True)
class _Var:
    id: str
    parameter: Parameter
    index: int
    sta: float
    original: float
    unit: str
    target: str


@dataclass
class _Scored:
    state: dict[str, float]
    model: RoadModel
    evaluation: Evaluation
    score: float
    deviation: float
    mapping: Callable[[float], float]
    houses: int = 0
    cost: float = 0.0

    @property
    def key(self) -> tuple[float, int, float, float]:
        return (round(self.score, 9), self.houses, round(self.cost), round(self.deviation, 9))


@dataclass
class _Search:
    model: RoadModel
    rules: list[Rule]
    bounds: Bounds
    mode: RuleMode
    budget: int
    frame: TangentFrame | None
    variables: list[_Var]
    notes: list[str]
    houses: Callable[[RoadModel], int | None] | None = None
    base_houses: int = 0
    cost: Callable[[RoadModel], float | None] | None = None
    runs: int = 0
    statuses: dict[str, str] = field(default_factory=dict)


def _km(sta: float) -> str:
    km, metre = divmod(round(sta, 2), 1000)
    text = f"{metre:06.2f}".rstrip("0").rstrip(".") if metre % 1 else f"{int(metre):03d}"
    return f"Km{int(km)}+{text}"


def _fmt(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _limits(model: RoadModel, rules: Sequence[Rule], mode: RuleMode) -> dict[str, list]:
    """Đọc ngưỡng của bộ luật đang dùng cho tốc độ dự án, chỉ để sinh ứng viên."""
    speed = str(model.project.design_speed_kmh)
    found: dict[str, list] = {}
    for rule in rules:
        if mode == "verified" and not rule.verified_by:
            continue
        if any(getattr(model.project, k, None) != v for k, v in rule.applies_to.items()):
            continue
        value = rule.thresholds.get(speed)
        if value is not None:
            found.setdefault(rule.check, []).append(value)
    return found


def _variables(model: RoadModel, frame: TangentFrame | None, bounds: Bounds) -> list[_Var]:
    result = []
    if frame is not None and bounds.horizontal:
        elements = model.alignment.horizontal
        arcs = [e for e in elements if e.type == "arc"]
        curves = [c for c in frame.curves if c is not None]
        for index, (arc, curve) in enumerate(zip(arcs, curves, strict=True)):
            side = "trái" if curve.direction == "left" else "phải"
            where = f"cung tròn {side} tại {_km(arc.sta_start)}"
            result.append(_Var(f"h{index}.radius", "radius", index, arc.sta_start, curve.radius, "m", where))
            if curve.spiral_in == curve.spiral_out:
                result.append(
                    _Var(f"h{index}.spiral", "spiral", index, arc.sta_start, curve.spiral_in, "m", where)
                )
            else:
                for name, value in (("spiral_in", curve.spiral_in), ("spiral_out", curve.spiral_out)):
                    result.append(_Var(f"h{index}.{name}", name, index, arc.sta_start, value, "m", where))
    if bounds.vertical:
        points = model.alignment.vertical
        for i, p in enumerate(points[1:-1], 1):
            where = f"PVI tại {_km(p.sta)}"
            result.append(_Var(f"v{i}.elev", "pvi_elev", i, p.sta, p.elev, "m", where))
            if p.curve_length:
                result.append(_Var(f"v{i}.curve", "vertical_curve", i, p.sta, p.curve_length, "m", where))
    return [v for v in result if v.id not in bounds.frozen]


def _allowed(var: _Var, value: float, bounds: Bounds) -> bool:
    if not isfinite(value):
        return False
    if var.parameter == "radius":
        lo, hi = bounds.radius_ratio
        return (
            value > 0
            and lo * var.original - 1e-9 <= value <= hi * var.original + 1e-9
            and (bounds.radius_min_m is None or value >= bounds.radius_min_m)
            and (bounds.radius_max_m is None or value <= bounds.radius_max_m)
        )
    if var.parameter in ("spiral", "spiral_in", "spiral_out"):
        if value < 0 or (bounds.spiral_max_m is not None and value > bounds.spiral_max_m + 1e-9):
            return False
        if var.original == 0 and value > 0 and not bounds.allow_add_spiral:
            return False
        return not (var.original > 0 and value == 0 and not bounds.allow_remove_spiral)
    if var.parameter == "pvi_elev":
        return abs(value - var.original) <= bounds.pvi_elev_delta_max_m + 1e-9
    lo, hi = bounds.curve_length_ratio
    return (
        value > 0
        and lo * var.original - 1e-9 <= value <= hi * var.original + 1e-9
        and (bounds.curve_length_max_m is None or value <= bounds.curve_length_max_m)
    )


def _shifts(state: dict[str, float]) -> dict[int, complex]:
    """Độ dời (Đông + i Bắc, mét) của từng IP đã dời, lưu trong trạng thái dưới khóa `ip<k>.e` và `ip<k>.n`."""
    order = sorted(int(k[2:-2]) for k in state if k.startswith("ip") and k.endswith(".e"))
    found = {i: complex(state[f"ip{i}.e"], state[f"ip{i}.n"]) for i in order}
    return {i: d for i, d in found.items() if d}


def _frame(search: _Search, state: dict[str, float]) -> TangentFrame:
    assert search.frame is not None
    shifts = _shifts(state)
    return move_points(search.frame, shifts) if shifts else search.frame


def _deviation(variables: list[_Var], state: dict[str, float]) -> float:
    total = sum(abs(d) for d in _shifts(state).values()) / _SHIFT_SCALE_M
    for var in variables:
        value = state[var.id]
        if value == var.original:
            continue
        if var.parameter == "radius":
            total += abs(log(value / var.original))
        elif var.parameter == "pvi_elev":
            total += abs(value - var.original) / _ELEV_SCALE_M
        else:
            total += abs(value - var.original) / max(var.original, _LENGTH_SCALE_M)
    return total


def _curves(search: _Search, state: dict[str, float]) -> list[CurveSpec | None]:
    """Nhóm cong theo trạng thái biến; None ở điểm hai đoạn thẳng nối thẳng nhau."""
    assert search.frame is not None
    curves: list[CurveSpec | None] = []
    index = 0
    for curve in search.frame.curves:
        if curve is None:
            curves.append(None)
            continue
        prefix = f"h{index}."

        def get(name: str, default: float, prefix: str = prefix) -> float:
            return state.get(prefix + name, default)

        symmetric = state.get(prefix + "spiral")
        curves.append(
            CurveSpec(
                radius=get("radius", curve.radius),
                spiral_in=symmetric if symmetric is not None else get("spiral_in", curve.spiral_in),
                spiral_out=symmetric if symmetric is not None else get("spiral_out", curve.spiral_out),
                direction=curve.direction,
            )
        )
        index += 1
    return curves


def _vertical_fits(points: list[VerticalPoint]) -> bool:
    for a, b in pairwise(points):
        if b.sta <= a.sta or (a.curve_length or 0) / 2 + (b.curve_length or 0) / 2 > b.sta - a.sta + 1e-9:
            return False
    return not (points and (points[0].curve_length or points[-1].curve_length))


def _curve_edges(model: RoadModel) -> list[tuple[float, float, float, float]]:
    """Mỗi đường cong: đầu chuyển tiếp vào, đầu cung, cuối cung, cuối chuyển tiếp ra."""
    elements = model.alignment.horizontal
    edges = []
    for i, arc in enumerate(elements):
        if isinstance(arc, Arc):
            before = elements[i - 1].length if i and isinstance(elements[i - 1], Spiral) else 0
            after = elements[i + 1].length if i + 1 < len(elements) and isinstance(elements[i + 1], Spiral) else 0
            end = arc.sta_start + arc.length
            edges.append((arc.sta_start - before, arc.sta_start, end, end + after))
    return edges


def _move_superelevation(old: RoadModel, new: RoadModel, mapping: Callable[[float], float]) -> list[Superelevation]:
    """Dời bảng siêu cao theo đường cong mới: giữ khoảng cách tới đầu và cuối cung, không giãn theo tuyến."""
    rows = old.alignment.superelevation
    pairs = list(zip(_curve_edges(old), _curve_edges(new), strict=True))

    def reach(i: int, way: int) -> int:
        """Chỉ số điểm gần nhất nằm trong một đường cong, hoặc điểm mà sau đó độ nghiêng không đổi."""
        while 0 <= i + way < len(rows) and not any(was[0] <= rows[i].sta <= was[3] for was, _ in pairs):
            a, b = rows[i], rows[i + way]
            if (a.left_pct, a.right_pct) == (b.left_pct, b.right_pct):
                break
            i += way
        return i

    def moved(i: int) -> float:
        sta = rows[i].sta
        for was, now in pairs:
            for a, b in zip(was, now, strict=True):
                if abs(sta - a) < 1e-6:
                    return b
            if was[1] < sta < was[2]:
                return sta + (now[1] - was[1] if sta - was[1] < was[2] - sta else now[2] - was[2])
            # Điểm ngoài đường cong đi theo cung khi mặt đường còn đang xoay liên tục từ điểm đó tới đường cong.
            if (sta < was[0] and was[0] <= rows[reach(i, 1)].sta <= was[3]) or (
                sta > was[3] and was[0] <= rows[reach(i, -1)].sta <= was[3]
            ):
                return sta + (now[0] - was[0] if sta < was[0] else now[3] - was[3])
        return mapping(sta)

    return [r.model_copy(update={"sta": moved(i)}) for i, r in enumerate(rows)]


def _build(search: _Search, state: dict[str, float]) -> tuple[RoadModel, Callable[[float], float]] | None:
    """Dựng mô hình biến thể; trả None nếu không khả thi hình học hoặc vi phạm giới hạn cố định."""
    model = search.model

    def mapping(sta: float) -> float:
        return sta

    horizontal_changed = _shifts(state) or any(state[v.id] != v.original for v in search.variables if v.id.startswith("h"))
    if horizontal_changed and search.frame is not None:
        try:
            curves = _curves(search, state)
            frame = _frame(search, state)
            elements = rebuild(model, frame, curves)
            inner = station_map(model, search.frame, search.frame.curves, curves, frame)
        except TangentError:
            return None
        model = with_horizontal(model, elements)
        mapping = _to_ends(inner, search.model, model)
        if not _continuous_ok(model, search.frame):
            return None
    alignment = model.alignment
    vertical = []
    for i, p in enumerate(alignment.vertical):
        vertical.append(
            p.model_copy(
                update={
                    "sta": mapping(p.sta),
                    "elev": state.get(f"v{i}.elev", p.elev),
                    "curve_length": state.get(f"v{i}.curve", p.curve_length),
                }
            )
        )
    if not _vertical_fits(vertical):
        return None
    superelevation = _move_superelevation(search.model, model, mapping)
    last = model.alignment.horizontal[-1]
    ends = [alignment.start_station - 1e-6, *(r.sta for r in superelevation), last.sta_start + last.length + 1e-6]
    if superelevation and any(b <= a for a, b in pairwise(ends)):
        return None  # đường cong mới không còn đủ chỗ cho đoạn nối siêu cao
    sections = [
        s.model_copy(update={"sta_from": mapping(s.sta_from), "sta_to": mapping(s.sta_to)})
        for s in model.typical_sections
    ]
    alignment = alignment.model_copy(update={"vertical": vertical, "superelevation": superelevation})
    model = model.model_copy(update={"alignment": alignment, "typical_sections": sections})
    if not _fixed_ok(search, model, mapping):
        return None
    return model, mapping


def _to_ends(inner: Callable[[float], float], old: RoadModel, new: RoadModel) -> Callable[[float], float]:
    """Hai đầu tuyến ánh xạ đúng vào hai đầu mới, vì hụt 1e-9 m cũng làm điểm cuối thiếu trắc dọc và mặt cắt.

    Phần trắc dọc vẽ vượt quá tuyến giữ nguyên khoảng cách tới đầu tuyến.
    """
    (a, b), (c, d) = ((m.alignment.start_station, m.alignment.start_station + _length(m)) for m in (old, new))

    def mapping(sta: float) -> float:
        if sta <= a + 1e-6:
            return c if abs(sta - a) <= 1e-6 else c + sta - a
        if sta >= b - 1e-6:
            return d if abs(sta - b) <= 1e-6 else d + sta - b
        return inner(sta)

    return mapping


def _continuous_ok(model: RoadModel, frame: TangentFrame) -> bool:
    if abs(complex(*model.alignment.horizontal[0].start) - frame.start) > POSITION_TOLERANCE_M:
        return False
    if abs(end_point(model) - frame.end) > POSITION_TOLERANCE_M:
        return False
    return all(
        j.position_error_m <= POSITION_TOLERANCE_M and j.angle_error_rad <= ANGLE_TOLERANCE_RAD
        for j in junction_errors(model)
    )


def _fixed_ok(search: _Search, model: RoadModel, mapping: Callable[[float], float]) -> bool:
    original = search.model
    has_profile = len(original.alignment.vertical) >= 2
    tolerance = search.bounds.fixed_tolerance_m
    for sta in search.bounds.fixed_stations:
        new = mapping(sta)
        try:
            x0, y0 = point_at(original, sta)
            x1, y1 = point_at(model, new)
            if abs(complex(x1 - x0, y1 - y0)) > tolerance:
                return False
            rise = elev_at(model, new) - elev_at(original, sta) if has_profile else 0.0
            if abs(rise) > tolerance:
                return False
            # Siêu cao hoặc đoạn vuốt nối dời theo đường cong kề có thể làm nghiêng, nới mặt đường ở đây.
            was, now = edges_at(original, sta), edges_at(model, new)
            if (was is None) != (now is None):
                return False
            for (w0, d0), (w1, d1) in zip(was or [], now or [], strict=True):
                if max(abs(w1 - w0), abs(rise + d1 - d0)) > tolerance:
                    return False
        except ValueError:
            return False
    return True


def _score(evaluation: Evaluation) -> float:
    return sum(WEIGHTS[v.severity] for v in evaluation.violations)


def _run(search: _Search, state: dict[str, float], current: _Scored) -> _Scored | None:
    """None khi trạng thái không dựng được, hoặc chắc chắn không hơn `current` (khỏi tính chi phí)."""
    built = _build(search, state)
    if built is None:
        return None
    model, mapping = built
    # Chỉ đổi trắc dọc thì mặt đường trên mặt bằng giữ nguyên, khỏi đếm lại.
    same = model.alignment.horizontal is search.model.alignment.horizontal
    houses = search.houses(model) if search.houses and not same else search.base_houses
    if houses is None:
        return None
    search.runs += 1
    evaluation = evaluate(model, search.rules, mode=search.mode)
    # Biến thể không được làm một luật đang đánh giá được trở thành thiếu dữ liệu hay lỗi (che vi phạm).
    for outcome in evaluation.outcomes:
        before = search.statuses.get(outcome.rule_id)
        if before in ("pass", "fail") and outcome.status not in ("pass", "fail"):
            return None
    scored = _Scored(state, model, evaluation, _score(evaluation), _deviation(search.variables, state), mapping, houses)
    if search.cost:
        if scored.key[:2] > current.key[:2]:
            return None
        cost = search.cost(model)
        if cost is None:
            return None
        scored.cost = cost
        # Rẻ hơn không đáng kể thì không đổi thiết kế.
        if scored.key[:2] == current.key[:2] and 0 < current.cost - cost < _COST_MIN_GAIN * current.cost:
            return None
    return scored


def _ceil(value: float, step: float) -> float:
    return ceil(round(value / step, 9)) * step


def _floor(value: float, step: float) -> float:
    return floor(round(value / step, 9)) * step


def _grades(points: list[VerticalPoint], i: int) -> tuple[float, float]:
    a, p, b = points[i - 1], points[i], points[i + 1]
    return (p.elev - a.elev) / (p.sta - a.sta) * 100, (b.elev - p.elev) / (b.sta - p.sta) * 100


def _candidates(search: _Search, var: _Var, state: dict[str, float], current: _Scored) -> list[float]:
    limits = _limits(search.model, search.rules, search.mode)
    value = state[var.id]
    raw: list[float] = [var.original]
    if var.parameter == "radius":
        for limit in limits.get("horizontal_radius_min", []):
            raw.append(_ceil(limit, 1))
        for spec in limits.get("spiral_requirement", []):
            raw.append(_ceil(spec["radius_below"], 1))
        raw.extend(round(var.original * f) for f in _RADIUS_FACTORS)
    elif var.parameter in ("spiral", "spiral_in", "spiral_out"):
        for spec in limits.get("spiral_requirement", []):
            raw.append(_ceil(spec["length_min"], 1))
        base = var.original or value
        raw.extend(round(base * f) for f in _LENGTH_FACTORS if base)
        curve = [c for c in _curves(search, state) if c is not None][var.index]
        joint = [j for j in _frame(search, state).joints if j.curve is not None][var.index]
        # Cung tròn phải còn chiều dài dương: tổng góc hai clothoid nhỏ hơn góc chuyển hướng.
        total = 2 * curve.radius * abs(joint.deflection)
        other = curve.spiral_out if var.parameter == "spiral_in" else curve.spiral_in
        raw.append(_floor((total / 2 if var.parameter == "spiral" else total - other) - 1, 1))
        if search.bounds.allow_remove_spiral:
            raw.append(0.0)
    elif var.parameter == "pvi_elev":
        points = current.model.alignment.vertical
        a, b = points[var.index - 1], points[var.index + 1]
        sta = points[var.index].sta
        for grade in limits.get("grade_max", []):
            for g in (grade, -grade):
                for target in (a.elev + g / 100 * (sta - a.sta), b.elev - g / 100 * (b.sta - sta)):
                    raw.extend((_floor(target, 0.01), _ceil(target, 0.01)))
        raw.extend(var.original + s * d for d in _ELEV_STEPS for s in (1, -1))
        if search.cost:
            raw.extend(value + s * d for d in _COST_ELEV_STEPS for s in (1, -1))
    else:
        points = current.model.alignment.vertical
        before, after = _grades(points, var.index)
        change = after - before
        checks = ("crest_radius_min",) if change < 0 else ("sag_radius_min",)
        for check in checks:
            for limit in limits.get(check, []):
                if change:
                    raw.append(_ceil(limit * abs(change) / 100, 1))
        raw.extend(_ceil(limit, 1) for limit in limits.get("vertical_curve_length_min", []))
        raw.extend(round(value * f) for f in _LENGTH_FACTORS)
        a, p, b = points[var.index - 1], points[var.index], points[var.index + 1]
        room = 2 * min(p.sta - a.sta - (a.curve_length or 0) / 2, b.sta - p.sta - (b.curve_length or 0) / 2)
        raw.append(_floor(room, 1))
    unique = sorted({round(c, 6) for c in raw if c != value and _allowed(var, round(c, 6), search.bounds)})
    return sorted(unique, key=lambda c: (abs(c - var.original), c))


def _moves(search: _Search) -> list[tuple[_Var, _Var | None]]:
    """Thứ tự bước: từng biến, rồi cặp bán kính + clothoid của cùng một cung (khi hai biến cần đổi cùng lúc)."""
    by_id = {v.id: v for v in search.variables}
    moves: list[tuple[_Var, _Var | None]] = []
    for var in search.variables:
        moves.append((var, None))
        spiral = by_id.get(f"h{var.index}.spiral") if var.parameter == "radius" else None
        if spiral is not None:
            moves.append((var, spiral))
    return moves


def _states(search: _Search, move: tuple[_Var, _Var | None], current: _Scored) -> list[dict[str, float]]:
    """Trạng thái ứng viên của một bước, sinh từ trạng thái hiện tại (đã gồm mọi thay đổi được nhận trước đó)."""
    var, spiral = move
    state = current.state
    if spiral is None:
        return [{**state, var.id: c} for c in _candidates(search, var, state, current)]
    return _curve_pairs(search, var, spiral, state)


def _curve_pairs(search: _Search, var: _Var, spiral: _Var, state: dict[str, float]) -> list[dict[str, float]]:
    """Bán kính và clothoid cùng lấy ngay ngưỡng của bộ luật."""
    limits = _limits(search.model, search.rules, search.mode)
    pairs = []
    for spec in limits.get("spiral_requirement", []):
        length = _ceil(spec["length_min"], 1)
        for limit in limits.get("horizontal_radius_min", []):
            radius = _ceil(limit, 1)
            if (
                (radius, length) != (state[var.id], state[spiral.id])
                and _allowed(var, radius, search.bounds)
                and _allowed(spiral, length, search.bounds)
            ):
                pairs.append({**state, var.id: radius, spiral.id: length})
    return pairs


def _shift_states(search: _Search, index: int, current: _Scored) -> list[dict[str, float]]:
    """Dời một IP, giữ đường cong hoặc đổi cùng lúc bán kính và clothoid tới ngưỡng của bộ luật."""
    assert search.frame is not None
    state, limit = current.state, search.bounds.ip_shift_max_m
    joints = search.frame.joints
    k = [i for i, j in enumerate(joints) if j.curve is not None][index]
    inward = search.frame.directions[k + 1] - search.frame.directions[k]
    inward /= abs(inward)
    here = _shifts(state).get(index, 0j)
    moves = [0j] if here else []
    moves += [here * f for f in _SHIFT_SHRINK if here]
    if here and current.houses:
        nudges = [here + r * inward * exp(1j * pi / 4 * turn) for r in _SHIFT_NUDGE_M for turn in range(8)]
        moves += [m for m in nudges if abs(m) <= limit]
    moves += [limit * f * inward * exp(1j * pi / 4 * turn) for f in _SHIFT_STEPS for turn in range(8)]
    by_id = {v.id: v for v in search.variables}
    radius, spiral = by_id.get(f"h{index}.radius"), by_id.get(f"h{index}.spiral")
    curves = [state]
    if radius:
        for value in _limits(search.model, search.rules, search.mode).get("horizontal_radius_min", []):
            if _allowed(radius, _ceil(value, 1), search.bounds):
                curves.append({**state, radius.id: _ceil(value, 1)})
        if spiral:
            curves += _curve_pairs(search, radius, spiral, state)
    result = []
    for move in sorted(moves, key=abs):
        # Làm tròn về phía 0 tới 0,1 m để không vượt khoảng cho phép.
        east, north = (int(round(v * 10, 6)) / 10 for v in (move.real, move.imag))
        if complex(east, north) != here:
            result += [{**c, f"ip{index}.e": east, f"ip{index}.n": north} for c in curves]
    return result


def _match(
    baseline: list[Violation], found: list[Violation], mapping: Callable[[float], float]
) -> tuple[list[Violation], list[Violation], list[Violation]]:
    """Ghép vi phạm theo mã luật và khoảng lý trình (đã ánh xạ). Trả (đã hết, còn lại, mới phát sinh)."""
    unused = list(range(len(found)))
    remaining, resolved = [], []
    for old in baseline:
        lo, hi = mapping(old.sta_from) - 1, mapping(old.sta_to) + 1
        match = next(
            (i for i in unused if found[i].rule_id == old.rule_id and found[i].sta_from <= hi and found[i].sta_to >= lo),
            None,
        )
        if match is None:
            resolved.append(old)
        else:
            unused.remove(match)
            remaining.append(found[match])
    return resolved, remaining, [found[i] for i in unused]


def _length(model: RoadModel) -> float:
    last = model.alignment.horizontal[-1]
    return last.sta_start + last.length - model.alignment.start_station


def _change_text(change: Change) -> str:
    if change.parameter == "ip_shift":
        return f"Dời {change.target} {_fmt(change.after)} m"
    label = {
        "radius": "Bán kính {}",
        "spiral": "Chiều dài clothoid hai đầu {}",
        "spiral_in": "Chiều dài clothoid đầu vào {}",
        "spiral_out": "Chiều dài clothoid đầu ra {}",
        "pvi_elev": "Cao độ {}",
        "vertical_curve": "Chiều dài đường cong đứng ở {}",
    }[change.parameter].format(change.target)
    spiral = change.parameter.startswith("spiral")
    before = "không có" if spiral and change.before == 0 else f"{_fmt(change.before)} m"
    after = "bỏ" if spiral and change.after == 0 else f"{_fmt(change.after)} m"
    return f"{label}: {before} → {after}"


def _grade_text(original: RoadModel, variant: RoadModel, index: int) -> str:
    before = _grades(original.alignment.vertical, index)
    after = _grades(variant.alignment.vertical, index)
    return (
        f"độ dốc hai phía PVI {_km(original.alignment.vertical[index].sta)}: "
        f"{before[0]:.2f}% / {before[1]:.2f}% → {after[0]:.2f}% / {after[1]:.2f}%"
    )


def _rules_text(items: list[Violation]) -> str:
    return ", ".join(f"{v.rule_id} ({_km(v.sta_from)})" for v in items) or "không"


def _variant(search: _Search, rank: int, base: _Scored, best: _Scored) -> Variant:
    changes = [
        Change(
            variable=v.id,
            parameter=v.parameter,
            target=v.target,
            sta=v.sta,
            before=v.original,
            after=best.state[v.id],
            unit=v.unit,
        )
        for v in search.variables
        if best.state[v.id] != v.original
    ]
    arcs = [e for e in search.model.alignment.horizontal if isinstance(e, Arc)]
    shifts = _shifts(best.state)
    for i, d in shifts.items():
        side = _COMPASS[round(phase(d) / (pi / 4)) % 8]
        changes.append(Change(variable=f"ip{i}", parameter="ip_shift", target=f"đỉnh tuyến tại {_km(arcs[i].sta_start)} về phía {side}",
                              sta=arcs[i].sta_start, before=0, after=round(abs(d), 2), unit="m"))
    resolved, remaining, new = _match(base.evaluation.violations, best.evaluation.violations, best.mapping)
    before_n, after_n = len(base.evaluation.violations), len(best.evaluation.violations)
    length0, length1 = _length(search.model), _length(best.model)
    parts = [f"Phương án {rank}: " + "; ".join(_change_text(c) for c in changes) + "."]
    pvis = sorted({c.variable for c in changes if c.parameter == "pvi_elev"})
    if pvis:
        texts = [_grade_text(search.model, best.model, int(v[1:].split(".")[0])) for v in pvis]
        parts.append("Thay đổi " + "; ".join(texts) + ".")
    if abs(length1 - length0) > 1e-3:
        kept = "điểm đầu và điểm cuối" if shifts else "IP, góc chuyển hướng, điểm đầu và điểm cuối"
        parts.append(
            f"Giữ nguyên {kept}; chiều dài tuyến {_fmt(length0)} m → "
            f"{_fmt(length1)} m, lý trình phía sau dịch theo."
        )
    parts.append(
        f"Số vi phạm (không gồm luật địa lý G-*): {before_n} → {after_n}, điểm có trọng số "
        f"{base.score:g} → {best.score:g}."
    )
    parts.append(f"Hết vi phạm: {_rules_text(resolved)}. Còn lại: {_rules_text(remaining)}.")
    parts.append(f"Vi phạm mới phát sinh: {_rules_text(new)}.")
    if search.houses:
        parts.append(f"Số nhà trên bản đồ chạm mặt đường: {base.houses} → {best.houses}.")
    if search.cost and base.cost and round(base.cost) != round(best.cost):
        percent = abs(best.cost - base.cost) / base.cost * 100
        parts.append(f"Chi phí các khoản đã nhập {'giảm' if best.cost < base.cost else 'tăng'} khoảng {percent:.0f}%.")
    if shifts:
        ends = [text for i, text in ((0, "đầu"), (len(arcs) - 1, "cuối")) if i in shifts]
        if ends:
            parts.append(f"Hướng tuyến tại điểm {' và điểm '.join(ends)} thay đổi, cần kiểm lại chỗ nối với đường hiện có.")
        parts.append(HOUSES_NOTE if search.houses else SHIFT_NOTE)
    if any(c.parameter in ("radius", "spiral", "spiral_in", "spiral_out", "ip_shift") for c in changes) and (
        search.model.alignment.superelevation
    ):
        parts.append("Siêu cao giữ nguyên trị số và dời theo đường cong mới, chưa thiết kế lại theo bán kính mới.")
    parts.append(LABEL)
    return Variant(
        rank=rank,
        changes=changes,
        fail_count_before=before_n,
        fail_count_after=after_n,
        score_before=base.score,
        score_after=best.score,
        deviation=round(best.deviation, 6),
        houses_before=base.houses if search.houses else None,
        houses_after=best.houses if search.houses else None,
        length_before_m=length0,
        length_after_m=length1,
        resolved=[ViolationRef.of(v) for v in resolved],
        remaining=[ViolationRef.of(v) for v in remaining],
        new=[ViolationRef.of(v) for v in new],
        explanation=" ".join(parts),
        model=best.model,
    )


def _reprice(found: list[_Scored], cost: Callable[[RoadModel], float | None]) -> list[_Scored]:
    """Tính lại chi phí bằng phép đo kỹ; bỏ phương án chỉ rẻ hơn nhờ sai số của phép đo thưa. Bản gốc đứng đầu."""
    priced = []
    for item in found:
        value = cost(item.model)
        if value is not None:
            priced.append(replace(item, cost=value))
        elif item is found[0]:
            return found[:1]
    kept = priced[:1]
    for item in priced[1:]:
        rivals = [p for p in priced if p.key[:2] == item.key[:2] and p.deviation < item.deviation - 1e-12]
        if all(p.cost - item.cost >= _COST_MIN_GAIN * p.cost for p in rivals):
            kept.append(item)
    return kept


def search(
    model: RoadModel,
    rules: Sequence[Rule],
    *,
    budget: int,
    bounds: Bounds | None = None,
    mode: RuleMode = "demo",
    max_variants: int = 3,
    houses: Callable[[RoadModel], int | None] | None = None,
    cost: Callable[[RoadModel], float | None] | None = None,
    fine_cost: Callable[[RoadModel], float | None] | None = None,
) -> Proposal:
    """Tìm biến thể theo coordinate descent tất định; mỗi lần chạy bộ luật tính một đơn vị `budget`.

    `houses` đếm nhà chạm mặt đường của một mô hình; chỉ dùng để phân hạng khi điểm vi phạm bằng nhau.
    `cost` ước tính chi phí; chỉ dùng để phân hạng khi điểm vi phạm và số nhà bằng nhau.
    `fine_cost` tính kỹ hơn nhưng chậm, dùng để xếp lại các phương án cuối cùng.
    """
    if budget < 1:
        raise ValueError("budget phải ít nhất 1 lần chạy kiểm")
    bounds = bounds or Bounds()
    notes = [GEO_NOTE, COST_NOTE if cost else EARTHWORK_NOTE]
    frame = None
    if bounds.horizontal:
        try:
            frame = decompose(model)
        except TangentError as exc:
            notes.append(f"Không tối ưu bình đồ: {exc}.")
    checked = [r for r in rules if not r.id.startswith("G-")]
    run = _Search(model, checked, bounds, mode, budget, frame, [], notes, houses, cost=cost)
    run.variables = _variables(model, frame, bounds)
    state = {v.id: v.original for v in run.variables}
    run.runs = 1
    base_eval = evaluate(model, checked, mode=mode)
    run.statuses = {o.rule_id: o.status for o in base_eval.outcomes}
    base = _Scored(state, model, base_eval, _score(base_eval), 0.0, lambda s: s)
    if houses:
        counted = houses(model)
        if counted is None:
            raise ValueError("Vùng nhà đã lấy không phủ hết mặt đường hiện tại")
        base.houses = run.base_houses = counted
    if cost:
        priced = cost(model)
        if priced is None:
            raise ValueError("chưa tính được khối lượng trên toàn tuyến, nên chưa chọn được theo chi phí")
        base.cost = priced
    current = base
    accepted = [base]
    movable = range(sum(c is not None for c in frame.curves)) if frame and bounds.ip_shift_max_m else range(0)

    improved = bool(run.variables or movable) and (base.score > 0 or base.houses > 0 or base.cost > 0)

    def step(candidates: list[dict[str, float]]) -> bool:
        """Nhận ứng viên tốt nhất nếu hơn phương án đang có."""
        nonlocal current
        best = None
        for candidate in candidates:
            if run.runs >= budget:
                break
            scored = _run(run, candidate, current)
            if scored is not None and scored.key < (best or current).key:
                best = scored
        if best is not None:
            current = best
            accepted.append(best)
        return best is not None

    while improved and run.runs < budget:
        improved = False
        for move in _moves(run):
            improved |= step(_states(run, move, current))
        if not improved and (current.score > 0 or current.houses > 0 or _shifts(current.state)):
            for index in movable:
                improved |= step(_shift_states(run, index, current))
    # Giữ các phương án không bị trội theo (điểm vi phạm, số nhà, chi phí, độ lệch), tốt nhất trước.
    if fine_cost and len(accepted) > 1:
        accepted = _reprice(accepted, fine_cost)
        base = accepted[0]
    better = [s for s in accepted[1:] if s.key[:3] < base.key[:3]]
    frontier = []
    for s in sorted(better, key=lambda s: s.key):
        if all(s.houses < f.houses or round(s.cost) < round(f.cost) or s.deviation < f.deviation - 1e-12 for f in frontier):
            frontier.append(s)
    variants = [_variant(run, rank, base, s) for rank, s in enumerate(frontier[:max_variants], 1)]
    if not {"pass", "fail"} & set(run.statuses.values()):
        message = "Chưa kiểm được luật nào cho thiết kế này, nên không biết có vi phạm hay không và chưa có gì để tối ưu."
    elif base.score == 0 and not variants:
        message = "Thiết kế gốc không có vi phạm theo bộ luật đang dùng; không đề xuất thay đổi."
        if base.houses:
            message = "Thiết kế gốc không có vi phạm. Chưa tìm được phương án chạm ít nhà hơn mà không gây vi phạm."
        elif cost:
            message = "Thiết kế gốc không có vi phạm. Chưa tìm được phương án rẻ hơn đáng kể mà không gây vi phạm."
    elif not run.variables and not movable:
        message = "Không có biến thiết kế nào được phép thay đổi trong giới hạn đã cho."
    elif not variants:
        message = "Không tìm được biến thể nào giảm vi phạm trong giới hạn và số lần chạy kiểm đã cho."
    else:
        goals = ["vi phạm", *(["số nhà phải chạm"] if houses else []), *(["chi phí"] if cost else [])]
        message = f"Tìm được {len(variants)} biến thể giảm {' hoặc '.join(goals)}. {LABEL}"
    if variants and frame is not None:
        h_before = sum(v.rule_id.startswith("H-") for v in base.evaluation.violations)
        h_after = sum(r.rule_id.startswith("H-") for r in variants[0].remaining + variants[0].new)
        if h_before and h_after >= h_before:
            notes.append(
                "Chưa giảm được vi phạm bình đồ dù đã thử dời đỉnh tuyến trong khoảng cho phép; cần kỹ sư xem lại hướng tuyến."
                if movable else
                "Chưa giảm được vi phạm bình đồ khi giữ nguyên IP và góc chuyển hướng; có thể cần dời IP, "
                "việc này do kỹ sư quyết định."
            )
        if any(c.parameter == "ip_shift" for v in variants for c in v.changes):
            notes.append(HOUSES_NOTE if houses else SHIFT_NOTE)
    if any(v.rule_id.startswith("X-") for v in base.evaluation.violations):
        notes.append("Vi phạm mặt cắt ngang (X-*) không thuộc biến thiết kế của bước này, cần kỹ sư xử lý riêng.")
    return Proposal(
        found=bool(variants),
        message=message,
        budget=budget,
        runs=run.runs,
        fail_count=len(base.evaluation.violations),
        score=base.score,
        baseline=[ViolationRef.of(v) for v in base.evaluation.violations],
        variants=variants,
        notes=notes,
    )


def propose_variants(
    model: RoadModel, rules: Sequence[Rule], *, budget: int, bounds: Bounds | None = None
) -> list[Variant]:
    """Danh sách biến thể giảm vi phạm, tốt nhất trước; rỗng nếu không tìm được."""
    return search(model, rules, budget=budget, bounds=bounds).variants
