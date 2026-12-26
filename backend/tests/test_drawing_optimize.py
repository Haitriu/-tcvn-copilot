"""Kiểm thử G5: hình học giữ tiếp tuyến và bộ tìm biến thể tuyến."""

from cmath import exp
from datetime import UTC, datetime
from math import cos, log, pi, radians, sin, sqrt, tan
from pathlib import Path

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing import optimize, pipeline
from app.drawing.geometry import elev_at, point_at
from app.drawing.geometry.tangents import (
    CurveSpec,
    TangentError,
    decompose,
    end_point,
    junction_errors,
    move_points,
    rebuild,
    station_map,
    tangent_lengths,
    with_horizontal,
)
from app.drawing.models import Arc, Line, RoadModel, Spiral, VerticalPoint
from app.drawing.optimize import LABEL, Bounds, propose_variants, search
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.pipeline import LocalStorage, create
from app.drawing.rules import load_rules
from app.drawing.samples import DEFAULT_DIR
from app.drawing.variants_router import Prices, _bridge_warnings, _cost
from app.infra import store as infra_store
from app.infra.declare import BridgeForm, BridgeRecord, declare
from app.infra.hold import HeldBridge, held_bridges
from app.infra.models import InfraModel
from app.infra.placement import Placement, apply_placement
from fastapi.testclient import TestClient
from scipy.integrate import quad
from scipy.special import fresnel
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

RULES = load_rules(allow_unverified=True)


BRIDGE = DEFAULT_DIR / "s2-05-ngatu-so" / "bridge.infra.json"


def _sample(name: str = "tuyen_mau.xml") -> RoadModel:
    return parse_landxml(DEFAULT_DIR / name)


def _synthetic() -> RoadModel:
    """Tuyến có cung trái R = 300 m thiếu clothoid và cung phải R = 3000 m thiếu clothoid, tiếp tuyến dài."""
    model = _sample("tuyen_sach.xml")
    first = model.alignment.horizontal[0].model_copy(update={"length": 1000})
    model.alignment.horizontal = [first]
    elements = model.alignment.horizontal
    elements.append(Arc(type="arc", sta_start=1000, length=180, radius=300, dir="left"))
    elements.append(_line(model, 1180, 1500))
    elements.append(Arc(type="arc", sta_start=2680, length=600, radius=3000, dir="right"))
    elements.append(_line(model, 3280, 1720))
    return model


def _line(model: RoadModel, sta: float, length: float) -> Line:
    from app.drawing.geometry import tangent_at

    return Line(type="line", sta_start=sta, length=length, start=point_at(model, sta), bearing_deg=tangent_at(model, sta))


def _wrap(angle: float) -> float:
    return (angle + pi) % (2 * pi) - pi


def _walk(model: RoadModel) -> list[tuple[float, complex, float]]:
    """Tích phân độc lập (scipy.quad trên góc giải tích) trạng thái đầu mỗi yếu tố và cuối tuyến."""
    elements = model.alignment.horizontal
    first = elements[0]
    position, angle = complex(*first.start), radians(90 - first.bearing_deg)
    states = []
    for i, e in enumerate(elements):
        states.append((e.sta_start, position, angle))
        if isinstance(e, Line):
            k0 = k1 = 0.0
        elif isinstance(e, Arc):
            k0 = k1 = (1 if e.dir == "left" else -1) / e.radius
        else:
            before, after = elements[i - 1], elements[i + 1]
            if isinstance(before, Arc):
                k0, k1 = (1 if before.dir == "left" else -1) / before.radius, 0.0
            else:
                k0, k1 = 0.0, (1 if after.dir == "left" else -1) / after.radius
        length = e.length

        def theta(s: float, a: float = angle, k0: float = k0, k1: float = k1, n: float = length) -> float:
            return a + k0 * s + (k1 - k0) * s * s / (2 * n) if n else a

        if length:
            dx = quad(lambda s: cos(theta(s)), 0, length, epsabs=1e-11, epsrel=1e-13, limit=200)[0]
            dy = quad(lambda s: sin(theta(s)), 0, length, epsabs=1e-11, epsrel=1e-13, limit=200)[0]
            position += complex(dx, dy)
        angle = theta(length)
    last = elements[-1]
    states.append((last.sta_start + last.length, position, angle))
    return states


def _assert_continuous(model: RoadModel) -> None:
    """Mọi điểm nối: sai vị trí < 1 mm, sai hướng < 1e-6 rad (so với tích phân độc lập)."""
    states = _walk(model)
    for (sta, position, angle), e in zip(states, model.alignment.horizontal, strict=False):
        assert sta == e.sta_start
        x, y = point_at(model, sta)
        assert abs(complex(x, y) - position) < 1e-3
        if isinstance(e, Line):
            assert abs(complex(*e.start) - position) < 1e-3
            assert abs(_wrap(radians(90 - e.bearing_deg) - angle)) < 1e-6
    for j in junction_errors(model):
        assert j.position_error_m < 1e-3 and j.angle_error_rad < 1e-6
    for a, b in zip(model.alignment.horizontal, model.alignment.horizontal[1:], strict=False):
        assert b.sta_start == pytest.approx(a.sta_start + a.length, abs=1e-9)


def _lines(model: RoadModel) -> list[Line]:
    return [e for e in model.alignment.horizontal if isinstance(e, Line)]


def _assert_same_tangents(original: RoadModel, variant: RoadModel) -> None:
    """Đoạn thẳng của biến thể nằm trên đúng tiếp tuyến gốc, cùng hướng; đầu và cuối tuyến giữ nguyên."""
    before, after = _lines(original), _lines(variant)
    assert len(before) == len(after)
    for a, b in zip(before, after, strict=True):
        u = exp(1j * radians(90 - a.bearing_deg))
        offset = (complex(*b.start) - complex(*a.start)) * u.conjugate()
        assert abs(offset.imag) < 1e-3
        assert abs(_wrap(radians(a.bearing_deg - b.bearing_deg))) < 1e-6
    assert abs(complex(*after[0].start) - complex(*before[0].start)) < 1e-9
    assert abs(_walk(variant)[-1][1] - _walk(original)[-1][1]) < 1e-3
    assert abs(end_point(variant) - end_point(original)) < 1e-3


# --- Hình học tiếp tuyến ---------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["tuyen_mau.xml", "tuyen_sach.xml"])
def test_rebuild_with_original_curves_reproduces_alignment(name: str) -> None:
    model = _sample(name)
    _assert_continuous(model)
    frame = decompose(model)
    elements = rebuild(model, frame, frame.curves)
    assert [e.type for e in elements] == [e.type for e in model.alignment.horizontal]
    for a, b in zip(elements, model.alignment.horizontal, strict=True):
        assert a.sta_start == pytest.approx(b.sta_start, abs=1e-6)
        assert a.length == pytest.approx(b.length, abs=1e-6)
        if isinstance(a, Line):
            assert abs(complex(*a.start) - complex(*b.start)) < 1e-6
            assert a.bearing_deg == pytest.approx(b.bearing_deg, abs=1e-9)
    mapping = station_map(model, frame, frame.curves, frame.curves)
    for sta in (0, 400, 800, 1000, 2500, 5000):
        assert mapping(sta) == pytest.approx(sta, abs=1e-9)


@pytest.mark.parametrize("delta", [0.05, 0.5, 1.2, -0.8, 2.5])
def test_tangent_lengths_match_closed_forms(delta: float) -> None:
    model = _sample()
    direction = "left" if delta > 0 else "right"
    arc = CurveSpec(radius=600, spiral_in=0, spiral_out=0, direction=direction)
    t_in, t_out = tangent_lengths(model, arc, delta)
    assert t_in == pytest.approx(600 * tan(abs(delta) / 2), abs=1e-6)
    assert t_out == pytest.approx(t_in, abs=1e-6)

    radius, length = 900.0, 150.0
    if length / radius >= abs(delta):
        return
    # Clothoid đối xứng: T = (R + p)·tan(Δ/2) + k, tọa độ cuối clothoid theo tích phân Fresnel của scipy.
    scale = sqrt(pi * radius * length)
    s_value, c_value = fresnel(length / scale)
    x, y = scale * c_value, scale * s_value
    tau = length / (2 * radius)
    p = y - radius * (1 - cos(tau))
    k = x - radius * sin(tau)
    spiral = CurveSpec(radius=radius, spiral_in=length, spiral_out=length, direction=direction)
    t_in, t_out = tangent_lengths(model, spiral, delta)
    expected = (radius + p) * tan(abs(delta) / 2) + k
    assert t_in == pytest.approx(expected, abs=1e-6)
    assert t_out == pytest.approx(expected, abs=1e-6)


def test_asymmetric_spirals_meet_the_same_ip() -> None:
    model = _synthetic()
    frame = decompose(model)
    curves = list(frame.curves)
    curves[0] = CurveSpec(radius=450, spiral_in=210, spiral_out=120, direction="left")
    variant = with_horizontal(model, rebuild(model, frame, curves))
    _assert_continuous(variant)
    _assert_same_tangents(model, variant)
    t_in, t_out = tangent_lengths(model, curves[0], frame.joints[0].deflection)
    assert t_in != pytest.approx(t_out, abs=1)
    lines = _lines(variant)
    ip = frame.joints[0].ip
    end_in = complex(*lines[0].start) + lines[0].length * exp(1j * radians(90 - lines[0].bearing_deg))
    assert abs(ip - end_in) == pytest.approx(t_in, abs=1e-6)
    assert abs(complex(*lines[1].start) - ip) == pytest.approx(t_out, abs=1e-6)


def test_radius_change_keeps_ip_and_continuity() -> None:
    model = _sample()
    frame = decompose(model)
    curves = list(frame.curves)
    curves[2] = CurveSpec(radius=1500, spiral_in=250, spiral_out=250, direction="right")
    elements = rebuild(model, frame, curves)
    variant = with_horizontal(model, elements)
    _assert_continuous(variant)
    _assert_same_tangents(model, variant)
    new_frame = decompose(variant)
    for a, b in zip(frame.joints, new_frame.joints, strict=True):
        assert abs(a.ip - b.ip) < 1e-6
        assert a.deflection == pytest.approx(b.deflection, abs=1e-9)
    mapping = station_map(model, frame, frame.curves, curves)
    # Điểm trên phần tiếp tuyến chung giữ nguyên vị trí mặt bằng sau khi đổi lý trình.
    for sta in (100, 1400, 2500, 3600, 4999):
        old = complex(*point_at(model, sta))
        new = complex(*point_at(variant, mapping(sta)))
        assert abs(old - new) < 1e-3
    assert mapping(5000) == pytest.approx(elements[-1].sta_start + elements[-1].length, abs=1e-6)
    stations = [mapping(s) for s in range(0, 5001, 50)]
    assert stations == sorted(stations)


def test_infeasible_curves_are_rejected() -> None:
    model = _sample()
    frame = decompose(model)
    curves = list(frame.curves)
    curves[0] = CurveSpec(radius=450, spiral_in=0, spiral_out=0, direction="left")
    with pytest.raises(TangentError, match="không đủ dài"):
        rebuild(model, frame, curves)
    curves[0] = CurveSpec(radius=180, spiral_in=100, spiral_out=100, direction="left")
    with pytest.raises(TangentError, match="Clothoid quá dài"):
        rebuild(model, frame, curves)
    curves[0] = CurveSpec(radius=180, spiral_in=0, spiral_out=0, direction="right")
    with pytest.raises(TangentError, match="Hướng cong"):
        rebuild(model, frame, curves)


def test_unsupported_structure_is_reported() -> None:
    model = _sample()
    compound = model.alignment.horizontal[:2] + [
        Arc(type="arc", sta_start=890, length=15, radius=900, dir="left"),
        *model.alignment.horizontal[3:],
    ]
    with pytest.raises(TangentError, match="chưa hỗ trợ"):
        decompose(with_horizontal(model, compound))
    with pytest.raises(TangentError, match="bắt đầu và kết thúc"):
        decompose(with_horizontal(model, model.alignment.horizontal[:-1]))


# --- Bộ tìm biến thể ----------------------------------------------------------------------------------------


def _within(bounds: Bounds, variant: optimize.Variant) -> None:
    for c in variant.changes:
        assert c.variable not in bounds.frozen
        if c.parameter == "radius":
            lo, hi = bounds.radius_ratio
            assert lo * c.before - 1e-9 <= c.after <= hi * c.before + 1e-9
        elif c.parameter == "pvi_elev":
            assert abs(c.after - c.before) <= bounds.pvi_elev_delta_max_m + 1e-9
        elif c.parameter == "vertical_curve":
            lo, hi = bounds.curve_length_ratio
            assert lo * c.before - 1e-9 <= c.after <= hi * c.before + 1e-9
        else:
            assert bounds.spiral_max_m is None or c.after <= bounds.spiral_max_m
            assert bounds.allow_add_spiral or c.before > 0


def test_sample_variant_reduces_failures_without_touching_original() -> None:
    model = _sample()
    snapshot = model.model_dump()
    proposal = search(model, RULES, budget=300)
    assert model.model_dump() == snapshot
    assert proposal.found and proposal.variants
    assert proposal.runs <= 300
    assert proposal.fail_count == 8
    best = proposal.variants[0]
    assert best.fail_count_after < best.fail_count_before == 8
    assert best.score_after < best.score_before
    assert [v.rank for v in proposal.variants] == list(range(1, len(proposal.variants) + 1))
    assert [v.score_after for v in proposal.variants] == sorted(v.score_after for v in proposal.variants)
    for variant in proposal.variants:
        assert variant.label == LABEL and variant.explanation.endswith(LABEL)
        assert variant.changes and all(c.before != c.after and c.unit == "m" for c in variant.changes)
        assert "→" in variant.explanation
        assert len(variant.remaining) + len(variant.new) == variant.fail_count_after
        assert len(variant.resolved) + len(variant.remaining) == variant.fail_count_before
        _within(Bounds(), variant)
        _assert_continuous(variant.model)
        _assert_same_tangents(model, variant.model)
        points, original = variant.model.alignment.vertical, model.alignment.vertical
        assert (points[0].sta, points[0].elev) == (original[0].sta, original[0].elev)
        assert points[-1].elev == original[-1].elev
        assert variant.model.project == model.project
        assert variant.model.typical_sections == model.typical_sections
    resolved = {r.rule_id for r in best.resolved}
    assert {"V-GMAX", "V-RCREST"} <= resolved
    assert not best.new
    # Bình đồ mẫu không cải thiện được khi giữ IP: ghi chú rõ để kỹ sư quyết định.
    assert any("dời IP" in n for n in proposal.notes)
    assert any("đào đắp" in n for n in proposal.notes)


def test_search_is_deterministic() -> None:
    first = search(_sample(), RULES, budget=120).model_dump()
    second = search(_sample(), RULES, budget=120).model_dump()
    assert first == second


@pytest.mark.parametrize("budget", [1, 2, 7, 25, 60])
def test_budget_is_respected(budget: int, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    real = optimize.evaluate

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(optimize, "evaluate", counting)
    proposal = search(_sample(), RULES, budget=budget)
    assert proposal.runs == len(calls) <= budget
    if budget == 1:
        assert not proposal.found and proposal.variants == []
    with pytest.raises(ValueError):
        search(_sample(), RULES, budget=0)


def test_clean_alignment_proposes_nothing() -> None:
    proposal = search(_sample("tuyen_sach.xml"), RULES, budget=200)
    assert proposal.fail_count == 0 and proposal.variants == [] and not proposal.found
    assert "không đề xuất" in proposal.message
    assert propose_variants(_sample("tuyen_sach.xml"), RULES, budget=200) == []


def test_tight_bounds_find_nothing() -> None:
    bounds = Bounds(
        radius_ratio=(1, 1),
        allow_add_spiral=False,
        pvi_elev_delta_max_m=0,
        curve_length_ratio=(1, 1),
    )
    proposal = search(_sample(), RULES, budget=300, bounds=bounds)
    assert not proposal.found and proposal.variants == []
    assert "Không tìm được" in proposal.message
    locked = search(_sample(), RULES, budget=300, bounds=Bounds(horizontal=False, vertical=False))
    assert not locked.found and "Không có biến" in locked.message


def test_partial_bounds_are_never_exceeded() -> None:
    bounds = Bounds(pvi_elev_delta_max_m=3, frozen=["v1.curve"], radius_ratio=(0.9, 1.2), spiral_max_m=150)
    proposal = search(_sample(), RULES, budget=300, bounds=bounds)
    for variant in proposal.variants:
        _within(bounds, variant)
    fixed = Bounds(fixed_stations=[400])
    model = _sample()
    proposal = search(model, RULES, budget=300, bounds=fixed)
    for variant in proposal.variants:
        assert abs(elev_at(variant.model, 400) - elev_at(model, 400)) <= fixed.fixed_tolerance_m
        assert all(c.variable != "v1.elev" for c in variant.changes)


def test_horizontal_variant_on_synthetic_alignment() -> None:
    model = _synthetic()
    proposal = search(model, RULES, budget=300)
    best = proposal.variants[0]
    assert best.fail_count_before == 3 and best.fail_count_after == 0
    assert {c.variable: c.after for c in best.changes} == {"h0.radius": 450, "h0.spiral": 210, "h1.radius": 4000}
    _assert_continuous(best.model)
    _assert_same_tangents(model, best.model)
    spirals = [e for e in best.model.alignment.horizontal if isinstance(e, Spiral)]
    assert [s.length for s in spirals] == [210, 210]
    assert all(s.A == pytest.approx(sqrt(450 * 210)) for s in spirals)
    frame, new = decompose(model), decompose(best.model)
    for a, b in zip(frame.joints, new.joints, strict=True):
        assert abs(a.ip - b.ip) < 1e-6
    assert best.length_after_m < best.length_before_m
    # Trắc dọc và mặt cắt dời theo lý trình mới, điểm cuối vẫn ở cuối tuyến.
    assert best.model.alignment.vertical[-1].sta == pytest.approx(best.length_after_m, abs=1e-6)
    assert best.model.typical_sections[-1].sta_to == pytest.approx(best.length_after_m, abs=1e-6)
    assert "IP" in best.explanation


def test_variant_change_directions_are_consistent() -> None:
    best = search(_sample(), RULES, budget=300).variants[0]
    pvi = next(c for c in best.changes if c.variable == "v1.elev")
    assert pvi.before == 44 and pvi.after <= 32 + 1e-9


def test_moving_corners_fixes_what_curves_alone_cannot() -> None:
    model = _sample()
    kept = search(model, RULES, budget=400)
    moved = search(model, RULES, budget=400, bounds=Bounds(ip_shift_max_m=150))
    best = moved.variants[0]
    assert best.fail_count_after == 3 < kept.variants[0].fail_count_after == 6
    assert {r.rule_id[0] for r in best.remaining + best.new} == {"X"}, "chỉ còn lỗi mặt cắt ngang"
    assert not any(c.parameter == "ip_shift" for v in kept.variants for c in v.changes), "mặc định không dời đỉnh"
    _assert_continuous(best.model)
    frame, new = decompose(model), decompose(best.model)
    assert abs(new.start - frame.start) < 1e-6 and abs(new.end - frame.end) < 1e-3
    shifts = [b.ip - a.ip for a, b in zip(frame.joints, new.joints, strict=True)]
    changes = {c.variable: c for c in best.changes if c.parameter == "ip_shift"}
    assert list(changes) == ["ip0"] and max(map(abs, shifts[1:])) < 1e-3
    assert 0 < abs(shifts[0]) <= 150 and changes["ip0"].after == pytest.approx(abs(shifts[0]), abs=0.01)
    assert shifts[0].real < -140 and abs(shifts[0].imag) < 60 and changes["ip0"].target.endswith("về phía Tây")
    # Khoảng dời tính vào độ lệch: 50 m là một đơn vị, cộng với bán kính, chuyển tiếp và phần trắc dọc như cũ.
    curves = log(450 / 180) + 210 / optimize._LENGTH_SCALE_M
    assert best.deviation == pytest.approx(kept.variants[0].deviation + curves + abs(shifts[0]) / 50, abs=0.01)
    # Đỉnh trắc dọc trên đoạn thẳng đầu vẫn cách điểm đầu 400 m, không bị co theo đoạn thẳng ngắn đi.
    assert best.model.alignment.vertical[1].sta == pytest.approx(400)
    assert best.model.alignment.vertical[-1].sta == pytest.approx(best.length_after_m, abs=1e-6)
    assert optimize.SHIFT_NOTE in moved.notes and optimize.SHIFT_NOTE in best.explanation
    assert "Hướng tuyến tại điểm đầu thay đổi" in best.explanation and "Giữ nguyên IP" not in best.explanation


@pytest.mark.parametrize("limit", [5, 20, 60, 300])
def test_corner_shift_limit_is_respected(limit: float) -> None:
    model = _sample()
    frame = decompose(model)
    for variant in search(model, RULES, budget=300, bounds=Bounds(ip_shift_max_m=limit)).variants:
        _assert_continuous(variant.model)
        for a, b in zip(frame.joints, decompose(variant.model).joints, strict=True):
            assert abs(b.ip - a.ip) <= limit + 1e-3


def test_every_tried_shift_is_within_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    tried = []
    real = optimize._run
    monkeypatch.setattr(optimize, "_run", lambda run, state, best: tried.append(state) or real(run, state, best))
    search(_sample(), RULES, budget=300, bounds=Bounds(ip_shift_max_m=5))
    sizes = [abs(d) for state in tried for d in optimize._shifts(state).values()]
    assert 4.8 < max(sizes) <= 5


def test_corners_stay_when_curves_are_enough() -> None:
    model = _synthetic()
    kept, moved = (search(model, RULES, budget=300, bounds=Bounds(ip_shift_max_m=d)) for d in (0, 200))
    assert moved.variants == kept.variants
    locked = search(_sample(), RULES, budget=300, bounds=Bounds(horizontal=False, ip_shift_max_m=200))
    assert not any(c.parameter == "ip_shift" for v in locked.variants for c in v.changes)


def test_points_keep_their_distance_to_the_corner_that_stays() -> None:
    model = _synthetic()
    frame = decompose(model)
    moved = move_points(frame, {0: 60 + 80j})
    variant = with_horizontal(model, rebuild(model, moved, moved.curves))
    _assert_continuous(variant)
    mapping = station_map(model, frame, frame.curves, frame.curves, moved)
    at = lambda m, s: complex(*point_at(m, s))
    assert mapping(300) == pytest.approx(300)  # đầu tuyến không dời
    for sta in (1600, 2300):  # đoạn giữa: đỉnh trước dời, đỉnh sau đứng yên
        assert abs(at(variant, mapping(sta)) - moved.joints[1].ip) == pytest.approx(abs(at(model, sta) - frame.joints[1].ip), abs=1e-3)
    for sta in (3700, 4900):  # đoạn cuối không đổi vị trí
        assert abs(at(variant, mapping(sta)) - at(model, sta)) < 1e-3
    stations = [mapping(s) for s in range(0, 5001, 25)]
    assert stations == sorted(stations)


def test_split_straight_stays_straight_after_a_shift() -> None:
    model = _synthetic()
    first, *rest = model.alignment.horizontal
    halves = [first.model_copy(update={"length": 400}), first.model_copy(update={"sta_start": 400, "length": 600, "start": point_at(model, 400)})]
    split = with_horizontal(model, [*halves, *rest])
    frame = decompose(split)
    moved = move_points(frame, {0: 100j})
    assert abs(moved.joints[0].deflection) < 1e-9 and moved.joints[1].ip == frame.joints[1].ip + 100j
    _assert_continuous(with_horizontal(split, rebuild(split, moved, moved.curves)))


# --- API ------------------------------------------------------------------------------------------------------


def _fill_cost(model: RoadModel) -> float:
    """Chi phí giả: cao độ thiết kế trung bình trên mặt đất phẳng ở cao độ 0."""
    end = model.alignment.vertical[-1].sta
    return sum(abs(elev_at(model, end * i / 50)) for i in range(51)) * 1e6


def test_cheaper_variant_only_when_prices_are_given() -> None:
    model, rules = _sample("tuyen_sach.xml"), load_rules(allow_unverified=True)
    assert search(model, rules, budget=300).variants == []
    found = search(model, rules, budget=300, cost=_fill_cost)
    best = found.variants[0]
    assert best.fail_count_after == 0 and not best.new
    assert _fill_cost(best.model) < 0.99 * _fill_cost(model)
    costs = [_fill_cost(v.model) for v in found.variants]
    assert costs == sorted(costs)
    assert "Chi phí các khoản đã nhập giảm khoảng" in best.explanation
    assert optimize.COST_NOTE in found.notes and optimize.EARTHWORK_NOTE not in found.notes
    ends = model.alignment.vertical
    assert [best.model.alignment.vertical[i].elev for i in (0, -1)] == [ends[0].elev, ends[-1].elev]


def test_violations_still_come_before_cost() -> None:
    model, rules = _sample(), load_rules(allow_unverified=True)
    plain = search(model, rules, budget=400).variants[0]
    # Chi phí giả khiến mọi thay đổi đều đắt hơn: vẫn phải giảm vi phạm như khi không xét chi phí.
    dear = search(model, rules, budget=400, cost=lambda m: 1e9 if m is model else 2e9).variants[0]
    assert dear.score_after == plain.score_after < dear.score_before
    assert "Chi phí các khoản đã nhập tăng khoảng 100%" in dear.explanation


def test_small_savings_do_not_change_the_design() -> None:
    model, rules = _sample("tuyen_sach.xml"), load_rules(allow_unverified=True)
    base = _fill_cost(model)
    found = search(model, rules, budget=300, cost=lambda m: 1e9 + 5e6 * _fill_cost(m) / base)
    assert not found.found and "rẻ hơn đáng kể" in found.message


def test_unknown_cost_is_rejected() -> None:
    model, rules = _sample("tuyen_sach.xml"), load_rules(allow_unverified=True)
    with pytest.raises(ValueError, match="chưa tính được khối lượng"):
        search(model, rules, budget=10, cost=lambda m: None)
    # Phương án không tính được chi phí thì bị loại, không coi là miễn phí.
    assert search(model, rules, budget=100, cost=lambda m: 1e9 if m is model else None).variants == []


def test_prices_endpoint(settings: Settings, db: Session) -> None:
    make_user(db, "designer-gia", "contributor")
    prices = {"cut": 80_000, "fill": 120_000}
    with TestClient(create_app(settings)) as client:
        headers = login_headers(client, "designer-gia")
        key = client.post("/drawing/projects", headers=headers, json=_sample().project.model_dump()).json()["id"]
        root = f"/drawing/projects/{key}"
        data = (DEFAULT_DIR / "tuyen_sach.xml").read_bytes()
        client.post(f"{root}/files", headers=headers, files={"file": ("tuyen_sach.xml", data)})
        request = {"budget": 60, "prices": prices, "bounds": {"pvi_elev_delta_max_m": 3}}
        found = client.post(f"{root}/variants", headers=headers, json=request).json()
        volumes = [found["earthwork"], found["variant_earthworks"][0]]
        spent = [v["cut_m3"] * prices["cut"] + v["fill_m3"] * prices["fill"] for v in volumes]
        assert spent[1] < spent[0] and found["variants"][0]["fail_count_after"] == 0
        assert all(abs(c["after"] - c["before"]) <= 3 for c in found["variants"][0]["changes"] if c["parameter"] == "pvi_elev")
        for bad in ({"cut": 1}, {"cut": 0, "fill": 0}, {"cut": -1, "fill": 1}, {**prices, "house": 1}):
            assert client.post(f"{root}/variants", headers=headers, json={"prices": bad}).status_code == 422
        applied = client.post(f"{root}/variants/apply", headers=headers, json={"revision": found["revision"], "rank": 1, "request": request})
        assert applied.status_code == 201, applied.text
        store = LocalStorage(settings.data_dir / "drawing")
        infra_store.save_design(store, key, InfraModel.model_validate_json(BRIDGE.read_bytes()))
        refused = client.post(f"{root}/variants", headers=headers, json=request)
        assert refused.status_code == 422 and "không khớp với tuyến" in refused.json()["detail"]
        request.pop("prices")
        plain = client.post(f"{root}/variants", headers=headers, json=request)
        assert plain.status_code == 200 and any("chưa kiểm được phương án" in n for n in plain.json()["notes"])


WAVES = [(0, 12, None), (700, 19, 200), (1300, 15, 200), (1800, 20, 250), (2600, 13, 200), (3800, 11, 200), (5000, 2, None)]


def _wavy() -> RoadModel:
    """Tuyến sạch với trắc dọc nhiều đỉnh, để còn chỗ hạ đường ngoài phạm vi cầu."""
    model = _sample("tuyen_sach.xml")
    model.alignment.vertical = [VerticalPoint(sta=s, elev=z, curve_length=c) for s, z, c in WAVES]
    return model


def _wavy_xml() -> bytes:
    text = (DEFAULT_DIR / "tuyen_sach.xml").read_text(encoding="utf-8")
    first, last = text.index("<PVI>"), text.index("</ProfAlign>")
    rows = [f'<ParaCurve length="{c}">{s} {z}</ParaCurve>' if c else f"<PVI>{s} {z}</PVI>" for s, z, c in WAVES]
    return (text[:first] + "".join(rows) + text[last:]).encode()


FORM = {
    "id": "C1", "sta_from": 1740, "spans": [{"length": 40, "girder_type": "I", "deck_depth": 2}] * 3,
    "approach_start": {"type": "tuong_chan", "length": 20},
}


def _bridge_on(model: RoadModel) -> HeldBridge:
    return HeldBridge("C1", model, 1740, 1720, 1860)


def test_held_bridge_reports_where_it_ends_up() -> None:
    model = _wavy()
    bridge = _bridge_on(model)
    assert bridge.stations()[0] == 1720 and max(bridge.stations()) == 1860 and 1740 in bridge.stations()
    assert bridge.drift(model) == pytest.approx((0, 0), abs=1e-6)
    lower = model.model_copy(deep=True)
    lower.alignment.vertical[3].elev -= 3
    plan, height = bridge.drift(lower)
    assert plan == pytest.approx(0, abs=1e-6)
    assert height == pytest.approx(max(abs(elev_at(model, s) - elev_at(lower, s)) for s in bridge.stations()), abs=1e-6)
    # Bán kính đổi ở phía trước làm lý trình đầu cầu dịch, còn cầu vẫn nằm yên trên mặt bằng.
    frame = decompose(model)
    curves = [CurveSpec(1200, 220, 220, frame.curves[0].direction), *frame.curves[1:]]
    moved = with_horizontal(model, rebuild(model, frame, curves))
    mapping = station_map(model, frame, frame.curves, curves)
    assert abs(mapping(1740) - 1740) > 1
    assert bridge.station_on(moved, 1740) == pytest.approx(mapping(1740), abs=1e-3)
    assert bridge.stretch_on(moved) == pytest.approx((mapping(1720), mapping(1860)), abs=1e-3)
    plan, height = bridge.drift(moved)
    assert plan < 1e-3
    # Cao độ so tại cùng một chỗ trên mặt đất, không phải tại cùng con số lý trình.
    assert height == pytest.approx(max(abs(elev_at(moved, mapping(s)) - elev_at(model, s)) for s in bridge.stations()), abs=1e-3)
    assert height > 1e-3
    assert any(f"từ 1740,00 thành {mapping(1740):.2f} m".replace(".", ",", 1) in t for t in _bridge_warnings([bridge], moved))


def test_cheaper_variant_keeps_the_bridge_in_place(settings: Settings, db: Session) -> None:
    make_user(db, "designer-cau", "contributor")
    prices = {"cut": 80_000, "fill": 120_000}
    model = _wavy()
    with TestClient(create_app(settings)) as client:
        headers = login_headers(client, "designer-cau")
        key = client.post("/drawing/projects", headers=headers, json=model.project.model_dump()).json()["id"]
        root = f"/drawing/projects/{key}"
        client.post(f"{root}/files", headers=headers, files={"file": ("tuyen.xml", _wavy_xml())})
        store = LocalStorage(settings.data_dir / "drawing")
        pipeline.process_project(store, key, pipeline.current(store, key))
        free = {"budget": 200, "prices": prices, "bounds": {"pvi_elev_delta_max_m": 5}}
        without = client.post(f"{root}/variants", headers=headers, json=free).json()
        assert without["bridge_revision"] is None and without["variant_bridge_warnings"][0] == []
        declared = client.post(f"{root}/infra/bridge", headers=headers, json=FORM)
        assert declared.status_code == 200, declared.text

        found = client.post(f"{root}/variants", headers=headers, json=free).json()
        assert found["variants"], found["message"]
        assert found["bridge_revision"] == declared.json()["revision"]
        bridge = _bridge_on(model)
        for v in found["variants"]:
            assert max(bridge.drift(RoadModel.model_validate(v["model"]))) < 0.02
        assert all(w == [] for w in found["variant_bridge_warnings"])
        assert any("Giữ nguyên vị trí và cao độ của cầu C1" in n for n in found["notes"])
        # Không có cầu thì bộ tìm hạ luôn đoạn đó, nên phép giữ ở trên thật sự có tác dụng.
        assert bridge.drift(RoadModel.model_validate(without["variants"][0]["model"]))[1] > 1
        # Đất dưới cầu không được tính, nhưng khối lượng vẫn coi là đủ toàn tuyến.
        assert found["earthwork"]["fill_m3"] < without["earthwork"]["fill_m3"]
        assert found["earthwork"]["covered_m"] == pytest.approx(found["earthwork"]["length_m"])

        # Cầu dựng lại sau khi tìm thì thứ hạng cũ không còn dùng được.
        body = {"revision": found["revision"], "rank": 1, "request": free}
        assert client.post(f"{root}/variants/apply", headers=headers, json=body).status_code == 409
        body["bridge_revision"] = found["bridge_revision"]
        applied = client.post(f"{root}/variants/apply", headers=headers, json=body)
        assert applied.status_code == 201, applied.text
        # Tuyến đã thành bản mới: chưa dựng lại cầu thì không tìm tiếp theo chi phí.
        again = client.post(f"{root}/variants", headers=headers, json=free)
        assert again.status_code == 422 and "Hãy dựng lại cầu" in again.json()["detail"]


def test_cost_leaves_out_the_ground_under_the_bridge(settings: Settings) -> None:
    model = _wavy()
    prices = Prices(cut=1, fill=1)
    whole, held = (_cost(settings, model, prices, bridges)(model) for bridges in ([], [_bridge_on(model)]))
    assert 0 < held < whole


def test_bridge_placed_elsewhere_is_not_held(tmp_path: Path) -> None:
    model = _wavy()
    store = LocalStorage(tmp_path)
    key = create(store, model.project)
    form = BridgeForm.model_validate(FORM)
    infra, _ = declare(model, form, note="thử")
    record = BridgeRecord(form=form, declared_by="a", declared_at=datetime.now(UTC), road_revision="r1", road_file="t.xml")
    same = apply_placement(infra, Placement(infra.project.crs, 0.0, (0.0, 0.0)))
    revision = infra_store.save_design(store, key, infra, record=record, placement=(b"{}", same))
    assert held_bridges(store, key, "r1", model) == (revision, [_bridge_on(model)])
    assert held_bridges(store, key, "r2", model) == (revision, [])
    moved = apply_placement(infra, Placement(infra.project.crs, 0.0, (30.0, 0.0)))
    infra_store.save_placement(store, key, revision, b"{}", moved)
    assert held_bridges(store, key, "r1", model) == (revision, [])
    assert held_bridges(store, "khac", "r1", model) == (None, [])


def test_variant_that_moves_the_bridge_is_reported() -> None:
    model = _wavy()
    lower = model.model_copy(deep=True)
    lower.alignment.vertical[3].elev -= 3
    bridge = _bridge_on(model)
    assert _bridge_warnings([bridge], model) == []
    (text,) = _bridge_warnings([bridge], lower)
    assert "cầu C1 lệch tới 0,00 m trên mặt bằng" in text and "dựng lại cầu" in text


def test_variants_endpoint(settings: Settings, db: Session) -> None:
    make_user(db, "designer-g5", "contributor")
    make_user(db, "reader-g5", "viewer")
    root = "/drawing/projects"
    with TestClient(create_app(settings)) as client:
        headers = login_headers(client, "designer-g5")
        reader = login_headers(client, "reader-g5")
        project = _sample().project.model_dump()
        key = client.post(root, headers=headers, json=project).json()["id"]
        url = f"{root}/{key}/variants"
        assert client.post(url).status_code == 401
        assert client.post(url, headers=reader).status_code == 403
        assert client.post(f"{root}/{'0' * 32}/variants", headers=headers).status_code == 404
        assert client.post(url, headers=headers).status_code == 409
        data = (DEFAULT_DIR / "tuyen_mau.xml").read_bytes()
        assert client.post(f"{root}/{key}/files", headers=headers, files={"file": ("tuyen_mau.xml", data)}).status_code == 200
        folder = settings.data_dir / "drawing" / key
        before = sorted(p.relative_to(folder) for p in folder.rglob("*"))
        response = client.post(url, headers=headers, json={"budget": 150})
        assert response.status_code == 200
        body = response.json()
        assert body["found"] and body["runs"] <= 150 and body["label"] == LABEL
        assert body["revision"] == (folder / "current").read_text()
        assert body["variants"][0]["fail_count_after"] < body["variants"][0]["fail_count_before"]
        RoadModel.model_validate(body["variants"][0]["model"])
        assert sorted(p.relative_to(folder) for p in folder.rglob("*")) == before
        assert client.post(url, headers=headers, json={"budget": 0}).status_code == 422
        assert client.post(url, headers=headers, json={"bounds": {"la": 1}}).status_code == 422
        assert client.post(url, headers=headers, json={"bounds": {"ip_shift_max_m": 501}}).status_code == 422
        shifted = {"budget": 400, "bounds": {"ip_shift_max_m": 150}}
        found = client.post(url, headers=headers, json=shifted).json()
        assert found["variants"][0]["fail_count_after"] == 3
        applied = client.post(url + "/apply", headers=headers, json={"revision": found["revision"], "rank": 1, "request": shifted})
        assert applied.status_code == 201, applied.text
        tight = {"bounds": {"horizontal": False, "vertical": False}}
        assert client.post(url, headers=headers, json=tight).json()["found"] is False
        clean = (DEFAULT_DIR / "tuyen_sach.xml").read_bytes()
        client.post(f"{root}/{key}/files", headers=headers, files={"file": ("tuyen_sach.xml", clean)})
        assert client.post(url, headers=headers).json()["variants"] == []
