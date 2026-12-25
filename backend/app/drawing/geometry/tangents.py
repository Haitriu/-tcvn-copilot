"""Mô tả bình đồ theo các tiếp tuyến cố định và giải lại đường cong khi đổi bán kính hoặc clothoid.

Bình đồ được tách thành chuỗi: đoạn thẳng – nhóm cong – đoạn thẳng – … – đoạn thẳng. Mỗi nhóm cong
gồm [clothoid vào] + cung tròn + [clothoid ra] nằm giữa hai tiếp tuyến. Giao điểm hai tiếp tuyến (IP)
và góc chuyển hướng được giữ nguyên; khi đổi bán kính hay chiều dài clothoid chỉ tính lại tiếp đầu,
tiếp cuối và chiều dài các đoạn thẳng. Điểm đầu và điểm cuối tuyến không đổi; lý trình sau đoạn đổi
dịch theo chiều dài mới. Tọa độ Đông + i Bắc như `app.drawing.geometry`.
"""

from cmath import exp, phase
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise
from math import isclose, pi, radians, sqrt
from typing import Literal

import numpy as np

from app.drawing.geometry import point_at, tangent_at
from app.drawing.models import Arc, Horizontal, Line, RoadModel, Spiral

# Dấu nội bộ trong `Source.format`: tích phân liên tục, không lấy lại tọa độ đầu đoạn thẳng.
CONTINUOUS = "continuous"
POSITION_TOLERANCE_M = 1e-3
ANGLE_TOLERANCE_RAD = 1e-6


class TangentError(ValueError):
    """Bình đồ không tách được theo tiếp tuyến hoặc phương án hình học không khả thi."""


@dataclass(frozen=True)
class CurveSpec:
    """Nhóm cong giữa hai tiếp tuyến. Chiều dài clothoid bằng 0 nghĩa là không có clothoid."""

    radius: float
    spiral_in: float
    spiral_out: float
    direction: Literal["left", "right"]


@dataclass(frozen=True)
class Joint:
    """Điểm chuyển hướng giữa tiếp tuyến k và k+1. `curve` là None khi hai đoạn thẳng nối thẳng nhau."""

    ip: complex
    deflection: float
    curve: CurveSpec | None


@dataclass(frozen=True)
class TangentFrame:
    start: complex
    end: complex
    directions: tuple[complex, ...]
    joints: tuple[Joint, ...]

    @property
    def curves(self) -> list[CurveSpec | None]:
        return [j.curve for j in self.joints]


@dataclass(frozen=True)
class Junction:
    sta: float
    position_error_m: float
    angle_error_rad: float


def _angle(bearing_deg: float) -> float:
    return radians(90 - bearing_deg)


def _wrap(angle: float) -> float:
    return (angle + pi) % (2 * pi) - pi


def _sign(direction: str) -> int:
    return 1 if direction == "left" else -1


def _state(model: RoadModel, sta: float) -> tuple[complex, float]:
    x, y = point_at(model, sta)
    return complex(x, y), _angle(tangent_at(model, sta))


def _continuous(model: RoadModel) -> RoadModel:
    """Bản sao tích phân liên tục qua mọi đoạn thẳng, không lấy lại tọa độ lưu trong Line."""
    return model.model_copy(update={"source": model.source.model_copy(update={"format": CONTINUOUS})})


def arc_angle(curve: CurveSpec, deflection: float) -> float:
    """Góc ở tâm còn lại cho cung tròn sau khi trừ góc của hai clothoid."""
    return abs(deflection) - (curve.spiral_in + curve.spiral_out) / (2 * curve.radius)


def _group(curve: CurveSpec, deflection: float, sta: float) -> list[Horizontal]:
    if curve.radius <= 0 or curve.spiral_in < 0 or curve.spiral_out < 0:
        raise TangentError("Bán kính phải dương, chiều dài clothoid không âm")
    if _sign(curve.direction) * deflection <= 0:
        raise TangentError("Hướng cong không khớp góc chuyển hướng")
    alpha = arc_angle(curve, deflection)
    if alpha <= 1e-9:
        raise TangentError("Clothoid quá dài so với góc chuyển hướng, cung tròn không còn chiều dài")
    elements: list[Horizontal] = []
    if curve.spiral_in > 0:
        a = sqrt(curve.radius * curve.spiral_in)
        elements.append(Spiral(type="spiral", sta_start=sta, length=curve.spiral_in, A=a))
        sta += curve.spiral_in
    length = curve.radius * alpha
    elements.append(Arc(type="arc", sta_start=sta, length=length, radius=curve.radius, dir=curve.direction))
    sta += length
    if curve.spiral_out > 0:
        a = sqrt(curve.radius * curve.spiral_out)
        elements.append(Spiral(type="spiral", sta_start=sta, length=curve.spiral_out, A=a))
    return elements


def _template(model: RoadModel, horizontal: list[Horizontal]) -> RoadModel:
    alignment = model.alignment.model_copy(update={"horizontal": horizontal, "start_station": 0.0})
    source = model.source.model_copy(update={"format": CONTINUOUS})
    return model.model_copy(update={"alignment": alignment, "source": source})


def tangent_lengths(model: RoadModel, curve: CurveSpec, deflection: float) -> tuple[float, float]:
    """Tiếp đầu T1 (IP về điểm đầu nhóm cong) và tiếp cuối T2 (IP tới điểm cuối nhóm cong).

    Tích phân nhóm cong bằng chính hàm hình học của hệ thống trong hệ trục cục bộ (tiếp tuyến vào
    trùng trục Đông), rồi giải giao của tiếp tuyến ra với tiếp tuyến vào.
    """
    if not 1e-9 < abs(deflection) < pi - 1e-9:
        raise TangentError("Góc chuyển hướng phải nằm trong (0, π)")
    start = Line(type="line", sta_start=0, length=0, start=(0.0, 0.0), bearing_deg=90)
    group = _group(curve, deflection, 0.0)
    end = group[-1].sta_start + group[-1].length
    tail = Line(type="line", sta_start=end, length=1, start=(0.0, 0.0), bearing_deg=90)
    local = _template(model, [start, *group, tail])
    point, angle = _state(local, end)
    if abs(_wrap(angle - deflection)) > ANGLE_TOLERANCE_RAD:
        raise TangentError("Tích phân nhóm cong không khớp góc chuyển hướng")
    t_out = point.imag / np.sin(deflection)
    t_in = point.real - t_out * np.cos(deflection)
    return float(t_in), float(t_out)


def decompose(model: RoadModel) -> TangentFrame:
    """Tách bình đồ thành tiếp tuyến, IP và nhóm cong. Báo lỗi nếu cấu trúc chưa hỗ trợ."""
    elements = model.alignment.horizontal
    if not elements or not isinstance(elements[0], Line) or not isinstance(elements[-1], Line):
        raise TangentError("Bình đồ phải bắt đầu và kết thúc bằng đoạn thẳng")
    lines = [i for i, e in enumerate(elements) if isinstance(e, Line)]
    directions = []
    joints = []
    for k, i in enumerate(lines):
        line = elements[i]
        position, angle = _state(model, line.sta_start)
        directions.append(exp(1j * angle))
        if k == 0:
            continue
        previous = lines[k - 1]
        group = elements[previous + 1 : i]
        deflection = _wrap(angle - phase(directions[k - 1]))
        if not group:
            if abs(deflection) > ANGLE_TOLERANCE_RAD:
                raise TangentError(f"Bình đồ gãy hướng tại lý trình {line.sta_start:g} mà không có đường cong")
            joints.append(Joint(ip=position, deflection=deflection, curve=None))
            continue
        arcs = [e for e in group if isinstance(e, Arc)]
        spirals = [e for e in group if isinstance(e, Spiral)]
        if len(arcs) != 1 or len(group) > 3 or len(spirals) != len(group) - 1:
            raise TangentError(f"Nhóm cong tại lý trình {group[0].sta_start:g} chưa hỗ trợ (cần clothoid–cung–clothoid)")
        arc = arcs[0]
        position_arc = group.index(arc)
        spiral_in = group[0].length if position_arc == 1 else 0.0
        spiral_out = group[-1].length if position_arc == len(group) - 2 else 0.0
        curve = CurveSpec(radius=arc.radius, spiral_in=spiral_in, spiral_out=spiral_out, direction=arc.dir)
        t_in, _ = tangent_lengths(model, curve, deflection)
        start, _ = _state(model, elements[previous].sta_start + elements[previous].length)
        joints.append(Joint(ip=start + t_in * directions[k - 1], deflection=deflection, curve=curve))
    last = elements[-1]
    end, _ = _state(model, last.sta_start + last.length)
    first = elements[0]
    frame = TangentFrame(
        start=complex(*first.start), end=end, directions=tuple(directions), joints=tuple(joints)
    )
    _verify_roundtrip(model, frame)
    return frame


def move_points(frame: TangentFrame, shifts: dict[int, complex]) -> TangentFrame:
    """Dời IP có đường cong (khóa là thứ tự nhóm cong), tính lại hướng và góc. Hai đầu tuyến giữ nguyên.

    Điểm nối hai đoạn thẳng liền nhau giữ tỉ lệ khoảng cách giữa hai IP kề, nên vẫn nằm trên tiếp tuyến mới.
    """
    old = [frame.start, *(j.ip for j in frame.joints), frame.end]
    bends = [0, *(i for i, j in enumerate(frame.joints, 1) if j.curve is not None), len(old) - 1]
    new = list(old)
    for order, i in enumerate(bends[1:-1]):
        new[i] = old[i] + shifts.get(order, 0)
    for a, b in pairwise(bends):
        for i in range(a + 1, b):
            new[i] = new[a] + (new[b] - new[a]) * abs(old[i] - old[a]) / abs(old[b] - old[a])
    steps = [b - a for a, b in pairwise(new)]
    if any(abs(s) < POSITION_TOLERANCE_M for s in steps):
        raise TangentError("Hai điểm chuyển hướng trùng nhau")
    directions = tuple(s / abs(s) for s in steps)
    joints = tuple(
        Joint(ip=new[i], deflection=phase(directions[i] / directions[i - 1]), curve=j.curve)
        for i, j in enumerate(frame.joints, 1)
    )
    return TangentFrame(start=frame.start, end=frame.end, directions=directions, joints=joints)


def _layout(model: RoadModel, frame: TangentFrame, curves: list[CurveSpec | None]) -> list[tuple[float, float, float]]:
    """Mỗi tiếp tuyến: (khoảng cách từ điểm chuyển hướng trước tới đầu đoạn thẳng, chiều dài, T1 kế tiếp)."""
    if len(curves) != len(frame.joints):
        raise TangentError("Số nhóm cong không khớp số điểm chuyển hướng")
    offsets = []
    for joint, curve in zip(frame.joints, curves, strict=True):
        if (curve is None) != (joint.curve is None):
            raise TangentError("Không được thêm hoặc bỏ nhóm cong")
        offsets.append((0.0, 0.0) if curve is None else tangent_lengths(model, curve, joint.deflection))
    points = [frame.start, *(j.ip for j in frame.joints), frame.end]
    layout = []
    for k, u in enumerate(frame.directions):
        before = offsets[k - 1][1] if k else 0.0
        after = offsets[k][0] if k < len(offsets) else 0.0
        chord = points[k + 1] - points[k]
        distance = (chord * u.conjugate()).real
        if abs((chord * u.conjugate()).imag) > POSITION_TOLERANCE_M:
            raise TangentError("Điểm chuyển hướng không nằm trên tiếp tuyến")
        length = distance - before - after
        if length < -1e-9:
            raise TangentError(f"Tiếp tuyến thứ {k + 1} không đủ dài cho hai đường cong liền kề")
        layout.append((before, max(length, 0.0), after))
    return layout


def rebuild(model: RoadModel, frame: TangentFrame, curves: list[CurveSpec | None]) -> list[Horizontal]:
    """Dựng lại các yếu tố bình đồ trên cùng tiếp tuyến và IP với nhóm cong mới."""
    layout = _layout(model, frame, curves)
    sta = model.alignment.start_station
    elements: list[Horizontal] = []
    points = [frame.start, *(j.ip for j in frame.joints)]
    for k, (u, (before, length, _)) in enumerate(zip(frame.directions, layout, strict=True)):
        start = points[k] + before * u
        bearing = (90 - np.degrees(phase(u))) % 360
        elements.append(
            Line(type="line", sta_start=sta, length=length, start=(start.real, start.imag), bearing_deg=float(bearing))
        )
        sta += length
        if k < len(frame.joints):
            joint, curve = frame.joints[k], curves[k]
            if curve is not None:
                group = _group(curve, joint.deflection, sta)
                elements.extend(group)
                sta = group[-1].sta_start + group[-1].length
    return elements


def with_horizontal(model: RoadModel, horizontal: list[Horizontal]) -> RoadModel:
    alignment = model.alignment.model_copy(update={"horizontal": horizontal})
    return model.model_copy(update={"alignment": alignment})


def station_map(
    model: RoadModel,
    frame: TangentFrame,
    old: list[CurveSpec | None],
    new: list[CurveSpec | None],
    moved: TangentFrame | None = None,
) -> Callable[[float], float]:
    """Ánh xạ lý trình gốc sang lý trình mới.

    Điểm nằm trên phần tiếp tuyến chung của hai phương án giữ nguyên vị trí mặt bằng; phần còn lại
    (trong đường cong) nội suy tuyến tính giữa các mốc đó. `moved` là khung sau khi dời IP: điểm trên đoạn
    thẳng giữ khoảng cách tới IP không dời của đoạn đó (tới IP phía trước nếu cả hai cùng dời).
    """
    moved = moved or frame
    before, after = _layout(model, frame, old), _layout(model, moved, new)
    was, now = ([f.start, *(j.ip for j in f.joints), f.end] for f in (frame, moved))
    xs, ys = [], []
    old_sta = new_sta = model.alignment.start_station
    for k, ((b0, l0, _), (b1, l1, _)) in enumerate(zip(before, after, strict=True)):
        from_end = was[k] != now[k] and was[k + 1] == now[k + 1]
        slip = abs(now[k + 1] - now[k]) - abs(was[k + 1] - was[k]) if from_end else 0.0
        lo, hi = max(b0, b1 - slip), min(b0 + l0, b1 + l1 - slip)
        if lo <= hi:
            for d in (lo, hi):
                xs.append(old_sta + d - b0)
                ys.append(new_sta + d + slip - b1)
        old_sta += l0
        new_sta += l1
        if k < len(frame.joints) and old[k] is not None:
            old_sta += _curve_length(old[k], frame.joints[k].deflection)
            new_sta += _curve_length(new[k], moved.joints[k].deflection)
    xs.append(old_sta)
    ys.append(new_sta)
    xp, fp = [], []
    for x, y in zip(xs, ys, strict=True):
        if xp and x <= xp[-1] + 1e-12:
            continue
        xp.append(x)
        fp.append(y)

    def mapping(sta: float) -> float:
        return float(np.interp(sta, xp, fp))

    return mapping


def _curve_length(curve: CurveSpec, deflection: float) -> float:
    return curve.spiral_in + curve.spiral_out + curve.radius * arc_angle(curve, deflection)


def junction_errors(model: RoadModel) -> list[Junction]:
    """Sai lệch vị trí và hướng tại đầu mỗi đoạn thẳng (trừ đoạn đầu) giữa tọa độ lưu và tích phân liên tục."""
    continuous = _continuous(model)
    result = []
    for e in model.alignment.horizontal[1:]:
        if not isinstance(e, Line):
            continue
        position, angle = _state(continuous, e.sta_start)
        result.append(
            Junction(
                sta=e.sta_start,
                position_error_m=abs(position - complex(*e.start)),
                angle_error_rad=abs(_wrap(angle - _angle(e.bearing_deg))),
            )
        )
    return result


def end_point(model: RoadModel) -> complex:
    last = model.alignment.horizontal[-1]
    position, _ = _state(_continuous(model), last.sta_start + last.length)
    return position


def _verify_roundtrip(model: RoadModel, frame: TangentFrame) -> None:
    """Dựng lại với tham số gốc phải trùng bình đồ gốc, nếu không thì chưa tối ưu được bình đồ này."""
    try:
        elements = rebuild(model, frame, frame.curves)
    except TangentError as exc:
        raise TangentError(f"Không dựng lại được bình đồ gốc: {exc}") from exc
    original = model.alignment.horizontal
    if len(elements) != len(original):
        raise TangentError("Dựng lại bình đồ gốc khác số yếu tố")
    for a, b in zip(elements, original, strict=True):
        if a.type != b.type or not isclose(a.length, b.length, abs_tol=POSITION_TOLERANCE_M):
            raise TangentError(f"Dựng lại bình đồ gốc lệch tại lý trình {b.sta_start:g}")
        if isinstance(a, Line) and abs(complex(*a.start) - complex(*b.start)) > POSITION_TOLERANCE_M:
            raise TangentError(f"Đoạn thẳng tại lý trình {b.sta_start:g} không nằm liền với nhóm cong trước")
    rebuilt = with_horizontal(model, elements)
    if any(j.position_error_m > POSITION_TOLERANCE_M for j in junction_errors(rebuilt)):
        raise TangentError("Bình đồ gốc không liên tục tại điểm nối")
    if abs(end_point(rebuilt) - frame.end) > POSITION_TOLERANCE_M:
        raise TangentError("Bình đồ gốc không khép về điểm cuối")
