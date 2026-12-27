"""Các bản vẽ từng bị đọc sai mà không báo: chiều tuyến, nét trong khối, đỉnh sát nhau, đơn vị milimét."""

from io import StringIO

import ezdxf
import pytest
from app.drawing.geometry import point_at
from app.drawing.models import Project
from app.drawing.parsers.dxf import DxfPlacement, parse_dxf, read_dxf_plan
from ezdxf.math import BSpline

X, Y = 580000.0, 2320000.0
TIM = {"layer": "TIM_TUYEN"}
PROJECT = Project(name="t", crs="EPSG:32648", design_speed_kmh=80, road_class="cao_toc", terrain="dong_bang")


def _data(doc) -> bytes:
    stream = StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


def _lines(*pairs, units: int = 6) -> ezdxf.document.Drawing:
    doc = ezdxf.new(units=units)
    for a, b in pairs:
        doc.modelspace().add_line(a, b, dxfattribs=TIM)
    return doc


def _at(x: float, y: float = 0) -> tuple[float, float]:
    return X + x, Y + y


def _length(model) -> float:
    return sum(e.length for e in model.alignment.horizontal)


def _start(model) -> tuple[float, float]:
    return point_at(model, 0)


def _said(model, text: str) -> bool:
    return text in " ".join(model.source.warnings)


def test_route_follows_the_drawn_direction_whatever_the_order_in_the_file() -> None:
    model = parse_dxf(_data(_lines((_at(500), _at(900, 50)), (_at(0), _at(500)))), PROJECT)
    assert _start(model) == pytest.approx(_at(0), abs=0.01) and not _said(model, "ngược chiều")
    # Phần dài hơn quyết định chiều, và nói rõ có nét ngược.
    mixed = parse_dxf(_data(_lines((_at(100), _at(0)), (_at(100), _at(900)))), PROJECT)
    assert _start(mixed) == pytest.approx(_at(0), abs=0.01) and _said(mixed, "ngược chiều")
    back = parse_dxf(_data(_lines((_at(900), _at(500)), (_at(500), _at(0)))), PROJECT)
    assert _start(back) == pytest.approx(_at(900), abs=0.01)


def _with_block(direct: list, inside: list, at: tuple[float, float] = (X, Y)) -> bytes:
    doc = _lines(*direct)
    block = doc.blocks.new("TUYEN")
    for a, b in inside:
        block.add_line(a, b, dxfattribs=TIM)
    doc.modelspace().add_blockref("TUYEN", at, dxfattribs=TIM)
    return _data(doc)


def test_route_partly_inside_a_block_is_offered_whole() -> None:
    data = _with_block([(_at(0), _at(100))], [((0, 0), (500, 0))], _at(100))
    plan = read_dxf_plan(data, PROJECT)
    assert not plan.default_layer and [round(c.length_m) for c in plan.candidates] == [600]
    assert _length(parse_dxf(data, PROJECT, part=plan.candidates[0].part)) == pytest.approx(600)
    assert _said(parse_dxf(data, PROJECT), "không nằm trong tuyến")  # gọi thẳng API không chọn nét


@pytest.mark.parametrize("ticks", [1, 2])
def test_stray_ticks_do_not_replace_the_road_in_a_block(ticks: int) -> None:
    direct = [(_at(0, 100 + 50 * i), _at(10, 100 + 50 * i)) for i in range(ticks)]
    plan = read_dxf_plan(_with_block(direct, [((0, 0), (2500, 0)), ((2500, 0), (5000, 30))]), PROJECT)
    assert not plan.default_layer and plan.candidates[0].length_m == pytest.approx(5000, abs=1)


def test_small_symbols_still_need_no_choice() -> None:
    data = _with_block([(_at(0), _at(1000))], [((0, 0), (0, 5))], _at(300, 1))
    plan = read_dxf_plan(data, PROJECT)
    assert plan.default_layer and _length(parse_dxf(data, PROJECT)) == pytest.approx(1000)


def test_short_continuation_in_a_block_still_asks_the_user() -> None:
    plan = read_dxf_plan(_with_block([(_at(0), _at(1000))], [((0, 0), (30, 0))], _at(1000)), PROJECT)
    assert not plan.default_layer and [round(c.length_m) for c in plan.candidates] == [1030]


def test_connected_spline_is_kept_when_another_one_is_loose() -> None:
    doc = _lines((_at(0), _at(300)))
    doc.modelspace().add_spline([(*_at(300 + 50 * i), 0) for i in range(4)], dxfattribs=TIM)
    doc.modelspace().add_spline([(*_at(9000 + 3 * i, 5), 0) for i in range(4)], dxfattribs=TIM)
    model = parse_dxf(_data(doc), PROJECT)
    assert _length(model) == pytest.approx(450, abs=0.1) and _said(model, "còn 1 nét SPLINE")


def test_vertices_almost_on_top_of_each_other() -> None:
    doc = ezdxf.new(units=6)
    points = [_at(0), _at(100), _at(100.005), _at(300), _at(300.004)]
    doc.modelspace().add_lwpolyline(points, dxfattribs=TIM)
    model = parse_dxf(_data(doc), PROJECT)
    assert _length(model) == pytest.approx(300.004, abs=0.001)
    assert read_dxf_plan(_data(doc), PROJECT).default_layer


def test_tiny_gap_in_a_local_millimetre_drawing_does_not_cut_the_road() -> None:
    data = _data(_lines(((0, 0), (500_000, 0)), ((500_000.02, 0), (900_000, 0)), units=4))
    plan = read_dxf_plan(data, PROJECT)
    assert [round(c.length_m) for c in plan.candidates] == [900_000]
    place = DxfPlacement(start=(105.82, 21.0), toward=(105.83, 21.0), unit_m=0.001)
    assert _length(parse_dxf(data, PROJECT, place=place)) == pytest.approx(900, abs=0.001)
    # Bản vẽ nhỏ khai nhầm milimét: hở 0,5 đơn vị có thể là nửa mét nên không được nối.
    small = _data(_lines(((0, 0), (500, 0)), ((500.5, 0), (900, 0)), units=4))
    assert len(read_dxf_plan(small, PROJECT).candidates) == 2


def test_local_millimetres_that_look_like_real_metres_are_not_a_thousand_kilometres() -> None:
    a, b, c = (300_000, 1_000_000), (800_000, 1_000_000), (800_000, 1_500_000)
    data = _data(_lines((a, b), (b, c), units=4))
    plan = read_dxf_plan(data, PROJECT)
    assert plan.candidates[0].line is None and plan.candidates[0].shape
    place = DxfPlacement(start=(105.82, 21.0), toward=(105.83, 21.0), unit_m=0.001)
    assert _length(parse_dxf(data, PROJECT, place=place)) == pytest.approx(1000)


def test_smoothed_polyline_ignores_its_control_frame() -> None:
    doc = ezdxf.new(units=6)
    line = doc.modelspace().add_polyline2d([], dxfattribs={**TIM, "flags": 4})
    for x, y in ((0, 0), (100, 90), (300, 0)):
        line.append_vertex(_at(x, y), dxfattribs={"flags": 16})
    for x, y in ((0, 0), (100, 20), (200, 20), (300, 0)):
        line.append_vertex(_at(x, y), dxfattribs={"flags": 8})
    wanted = 100 + 2 * (100**2 + 20**2) ** 0.5
    assert _length(parse_dxf(_data(doc), PROJECT)) == pytest.approx(wanted, abs=0.01)


def test_spline_without_clamped_ends_is_refused_not_misplaced() -> None:
    doc = ezdxf.new(units=6)
    spline = doc.modelspace().add_spline(dxfattribs=TIM)
    spline.apply_construction_tool(BSpline([_at(50 * i) for i in range(8)], order=4, knots=list(range(12))))
    plan = read_dxf_plan(_data(doc), PROJECT)
    assert not plan.candidates and "chưa hỗ trợ" in " ".join(plan.warnings)


def test_missing_parts_are_said_after_an_automatic_upload() -> None:
    doc = _lines((_at(0), _at(100)))
    doc.add_xref_def("khac.dwg", "NGOAI")
    doc.modelspace().add_blockref("NGOAI", (0, 0))
    assert _said(parse_dxf(_data(doc), PROJECT), "XREF")


def test_crossing_lines_on_the_main_layer_are_said() -> None:
    plan = read_dxf_plan(_data(_lines((_at(0), _at(100)), (_at(100), _at(200)), (_at(100), _at(100, 90)))), PROJECT)
    assert not plan.candidates and "1 cụm nét phân nhánh" in " ".join(plan.warnings)
