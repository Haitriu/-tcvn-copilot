"""Đường và cầu một chiều (CCR-024): làn chia đều hai bên tim, bề rộng đúng, không lẫn với đường hai chiều."""

import base64
import io

import ezdxf
import numpy as np
import pytest
from app.drawing.checks import _undeclared_stretch
from app.drawing.grade import _lanes as total_lanes
from app.drawing.models import Project
from app.drawing.rules import load_rules, rules_path
from app.drawing.sketch import build_sketch, plan_dxf
from app.infra.bridge import _half, _section_at
from app.infra.brief import BriefRequest, ask_ai, make_plan, read_brief
from app.infra.declare import declare
from app.infra.section import cross_section
from app.infra.sight import _lanes, _profile
from app.infra.studio import studio_model
from app.infra.words import CommandError
from app.llm.base import FakeLLM
from pydantic import ValidationError

from tests.test_drawing_sketch import _bend, _road
from tests.test_infra_brief import CRS, START, from_wgs84, to_wgs84


def _one(lanes: int, **extra: object):  # type: ignore[no-untyped-def]
    return _road(_bend(0), [], lanes=lanes, one_way=True, **extra)


@pytest.mark.parametrize("lanes", [1, 2, 3, 4])
def test_lanes_are_centred_on_the_axis(lanes: int) -> None:
    road = _one(lanes, lane_width=3.5, shoulder_width=0.5)
    section = _section_at(road, 100)
    assert section.one_way() and total_lanes(road.typical_sections) == lanes
    half = lanes * 3.5 / 2 + 0.5
    assert [_half(road, section, 100, side)[0] for side in ("left", "right")] == pytest.approx([half, half])
    strips = cross_section(road, 100).surface
    assert sum(abs(s.end[0] - s.start[0]) for s in strips if s.name == "lan_xe") == pytest.approx(lanes * 3.5)
    edges = sorted({round(abs(s.end[0]), 3) for s in strips if s.name == "lan_xe"})
    assert edges == ([1.75, 5.25] if lanes == 3 else [3.5, 7] if lanes == 4 else [lanes * 1.75])
    # Tim các làn, dùng khi kiểm tầm nhìn trên đường cong.
    inner, outer, edge = _lanes(section, "right")
    assert (inner, outer, edge) == pytest.approx((0 if lanes % 2 else 1.75, (lanes - 1) * 1.75, half))


@pytest.mark.parametrize(("lanes", "offsets"), [(1, {1.75}), (2, {3.5}), (3, {1.75, 5.25})])
def test_plan_draws_every_lane_edge(lanes: int, offsets: set[float]) -> None:
    road = _one(lanes, lane_width=3.5)
    y = from_wgs84(road.project.crs, (105.90, 20.60))[1]
    drawn = ezdxf.read(io.StringIO(plan_dxf(road, []).decode())).modelspace().query('LWPOLYLINE[layer=="MEP_LAN"]')
    assert {round(e[0][1] - y, 2) for e in drawn} == {s * d for s in (-1, 1) for d in offsets}


def test_section_is_described_and_limits_are_explained() -> None:
    road = _one(3, lane_width=3.5, shoulder_width=0.5)
    text = " ".join(road.source.warnings)
    assert "đường một chiều 3 làn rộng 3,5 m, lề mỗi bên 0,5 m" in text and "dải phân cách" not in text
    for extra in ({"median_width": 1}, {"right": {"lanes": 1, "lane_width": 3.5}}, {"section_changes": [{"sta": 50, "lanes": 2, "lane_width": 3.5}]}):
        with pytest.raises(ValueError, match="một chiều chưa dùng được"):
            _one(2, **extra)


def test_profile_sight_looks_only_ahead() -> None:
    limit = 60.0
    road = _one(2)
    road.alignment.vertical = [p.model_copy(update=u) for p, u in zip(
        [road.alignment.vertical[0]] * 3, ({"sta": 0, "elev": 0}, {"sta": 150, "elev": 12}, {"sta": 380, "elev": 0}), strict=True)]
    both = _road(_bend(0), [], lanes=1)
    both.alignment.vertical = road.alignment.vertical
    given = type("Given", (), {"eye_m": 1.0, "object_m": 0.1})
    assert {s.direction for s in _profile(both, limit, given).stretches} == {"forward", "backward"}
    assert {s.direction for s in _profile(road, limit, given).stretches} == {"forward"}


@pytest.mark.parametrize(("text", "one_way", "lanes"), [
    ("cầu vượt một chiều 3 làn, 3 nhịp 30 m", True, 3),
    ("Cầu vượt 1 chiều", True, 2),
    ("cầu vượt 3 nhịp 30 m, một chiều, 2 làn xe", True, 2),
    ("cầu vượt chạy một chiều 2 làn rộng 3,5 m", True, 2),
    ("cầu vượt 4 làn hai chiều", False, 2),
    ("cầu vượt 2 làn mỗi chiều", False, 2),
    ("cầu vượt 4 làn rộng 3,5 m", False, 2),
])
def test_sentences(text: str, one_way: bool, lanes: int) -> None:
    brief = read_brief(text)
    assert (brief.fields.one_way, brief.fields.lanes, brief.unread) == (one_way, lanes, [])
    assert ("one_way" in brief.said) == one_way


@pytest.mark.parametrize(("text", "message"), [
    ("cầu vượt 2 làn một chiều", "là cầu một chiều, hay 2 làn cho mỗi chiều"), ("cầu một chiều, 2 làn mỗi chiều", "nói hai chiều"),
])
def test_unclear_directions_are_asked(text: str, message: str) -> None:
    with pytest.raises(CommandError, match=message):
        read_brief(text)


def test_ai_does_not_decide_the_direction() -> None:
    first = read_brief("cầu vượt có 1 trụ")
    assert not ask_ai(FakeLLM(['{"one_way": true}']), "cầu vượt có 1 trụ", first, model="m").fields.one_way


def _plan(**fields: object):  # type: ignore[no-untyped-def]
    base = read_brief("cầu vượt một chiều 3 làn, 3 nhịp 30 m, tĩnh không 4,75 m").fields.model_dump() | fields
    x, y = from_wgs84(CRS, START)
    return make_plan(BriefRequest(fields=base, crs=CRS, points=[START, to_wgs84(CRS, (x + 400, y - 400))]))


def test_draft_bridge_is_as_wide_as_its_lanes_and_marks_no_false_line() -> None:
    plan = _plan()
    assert plan.sketch and plan.sketch.one_way and plan.bridge
    road = build_sketch(plan.sketch, Project(name="t", crs=CRS, design_speed_kmh=40, road_class="do_thi", terrain="dong_bang"))
    infra, _ = declare(road, plan.bridge, note="t")
    model = studio_model(infra, "C1", plan.bridge.ground_m)
    assert model.one_way and model.width == pytest.approx((5.25, 5.25))
    marks = next(layer for layer in model.layers if layer.name == "vach")
    points = np.frombuffer(base64.b64decode(marks.positions), "<f4").reshape(-1, 3)
    # Khoảng cách từ các vạch tới tim: hai vạch giữa làn 1,75 m và hai mép, không có vạch nào ở tim.
    a, b = (np.array(p.at[:2]) for p in (model.path[0], model.path[-1]))
    normal = np.array([(b - a)[1], -(b - a)[0]]) / np.hypot(*(b - a))
    away = np.abs((points[:, :2] - a) @ normal)
    assert away.min() > 1.6 and away.max() == pytest.approx(5.1, abs=0.06) and ((away > 1.6) & (away < 1.9)).any()
    # Trụ theo bề rộng thật; cầu hai chiều cùng số làn mỗi bên rộng gấp đôi.
    assert _plan(one_way=False).bridge.pier.across == pytest.approx(2 * plan.bridge.pier.across, abs=0.11)


def test_even_lanes_keep_the_line_on_the_axis() -> None:
    plan = _plan(lanes=2)
    assert plan.sketch and plan.bridge
    road = build_sketch(plan.sketch, Project(name="t", crs=CRS, design_speed_kmh=40, road_class="do_thi", terrain="dong_bang"))
    model = studio_model(declare(road, plan.bridge, note="t")[0], "C1", plan.bridge.ground_m)
    points = np.frombuffer(base64.b64decode(next(x for x in model.layers if x.name == "vach").positions), "<f4").reshape(-1, 3)
    a, b = (np.array(p.at[:2]) for p in (model.path[0], model.path[-1]))
    normal = np.array([(b - a)[1], -(b - a)[0]]) / np.hypot(*(b - a))
    assert np.abs((points[:, :2] - a) @ normal).min() < 0.1


def test_bare_one_way_section_is_still_described() -> None:
    assert any("đường một chiều 2 làn" in w for w in _one(2, lane_width=3.5).source.warnings)


def test_a_road_with_other_lanes_is_not_one_way() -> None:
    section = _section_at(_one(2), 100)
    lane = next(e for e in section.elements if e.name == "lan_xe")
    mixed = section.model_copy(update={"elements": [*section.elements, lane.model_copy(update={"side": "right"})]})
    assert not mixed.one_way() and lane.model_copy(update={"side": "both", "count": 3}).steps() == [lane.width] * 3


def test_shoulder_missing_on_one_side_is_not_a_pass() -> None:
    road = _one(2, shoulder_width=3)
    rule = next(r for r in load_rules(rules_path("cao_toc"), allow_unverified=True) if r.check == "shoulder_width_min")
    assert _undeclared_stretch(road, rule) is None
    for e in road.typical_sections[0].elements:
        if e.name == "lan_dung_khan_cap":
            e.side = "left"
    assert "ở bên phải" in str(_undeclared_stretch(road, rule))


def test_one_way_bridge_has_no_median() -> None:
    with pytest.raises(ValueError, match="không có dải phân cách"):
        _plan(median_width=1)
    with pytest.raises(ValidationError):
        _plan(lanes=6)


def test_superelevated_edge_uses_the_real_width() -> None:
    base = read_brief("cầu vượt 3 nhịp 30 m, tĩnh không 4,75 m, tốc độ 60 km/h, siêu cao 4 %, bán kính 200 m").fields.model_dump()
    x, y = from_wgs84(CRS, START)
    points = [START, to_wgs84(CRS, (x + 500, y)), to_wgs84(CRS, (x + 850, y - 350))]
    crest = {way: make_plan(BriefRequest(fields=base | {"one_way": way, "lanes": 2}, crs=CRS, points=points)).crest_m for way in (True, False)}
    assert crest[False] - crest[True] == pytest.approx(0.04 * 3.5, abs=0.03)  # mặt đường hẹp hơn 3,5 m mỗi bên nên nâng ít hơn

