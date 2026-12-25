import pytest
from app.drawing.parsers.landxml_sections import read_drawn_section

SLOPE = '<CrossSectPnt dataFormat="Slope Distance">{}</CrossSectPnt>'


def _surface(points: str, *, name: str = "Mặt", side: str = "both", template: str = "<CrossSectPnt>{}</CrossSectPnt>") -> str:
    body = "".join(template.format(p.strip()) for p in points.split(","))
    return f'<DesignCrossSectSurf name="{name}" side="{side}">{body}</DesignCrossSectSurf>'


def _read(*sections: str, unit: str = '<Metric linearUnit="meter"/>', part: int | None = None):
    rows = "".join(f'<CrossSect sta="{100 * i}">{s}</CrossSect>' for i, s in enumerate(sections))
    text = f"""<LandXML xmlns="http://www.landxml.org/schema/LandXML-1.2"><Units>{unit}</Units><Alignments>
    <Alignment name="A"/><Alignment name="B"><CrossSects>{rows}</CrossSects></Alignment></Alignments></LandXML>"""
    return read_drawn_section(text.encode(), part or 2)


def _flat(strips) -> list[tuple[float, float, float]]:
    return [(s.start, s.end, s.slope_pct) for s in strips]


def test_slope_and_distance_accumulate_from_the_centre_and_join_equal_slopes() -> None:
    left = _surface("2 3, 9 0.001, 2 3.999, 5 1", side="left", template=SLOPE)
    right = _surface("-2 6", side="right", template=SLOPE)
    drawn = _read(left + right)
    (surface,) = drawn.surfaces
    assert _flat(surface.left) == [(0, 7, 2), (7, 8, 5)] and _flat(surface.right) == [(0, 6, -2)]
    assert not drawn.outward and not drawn.varies and drawn.count == 1


def test_closed_layers_use_their_upper_edge_and_the_top_layer_comes_first() -> None:
    base = _surface("-4 -0.18, 4 -0.18, 4 -0.4, -4 -0.4, -4 -0.18", name="Móng")
    top = _surface("-3.5 -0.07, 0 0, 3.5 -0.07, 3.5 -0.12, 0 -0.05, -3.5 -0.12, -3.5 -0.07", name="Nhựa")
    drawn = _read(base + top)
    assert [s.name for s in drawn.surfaces] == ["Nhựa", "Móng"] and drawn.outward
    assert _flat(drawn.surfaces[0].left) == _flat(drawn.surfaces[0].right) == [(0, 3.5, -2)]
    # Lớp móng không có điểm tại tim vẫn chia đúng hai bên.
    assert _flat(drawn.surfaces[1].left) == _flat(drawn.surfaces[1].right) == [(0, 4, 0)]


def test_layer_of_uneven_thickness_shows_its_top_not_its_bottom() -> None:
    (surface,) = _read(_surface("0 0, 4 -0.08, 4 -0.5, 0 -0.1, 0 0", side="right")).surfaces
    assert _flat(surface.right) == [(0, 4, -2)]


def test_a_kerb_does_not_tilt_the_strips_beside_it() -> None:
    (surface,) = _read(_surface("0 0, 5 -0.1, 5 0.1, 7 0.1", side="right")).surfaces
    assert _flat(surface.right) == [(0, 5, -2), (5, 7, 0)]


def test_left_side_offsets_may_be_written_without_a_minus_sign() -> None:
    (surface,) = _read(_surface("0 0, 5 -0.1", side="left")).surfaces
    assert _flat(surface.left) == [(0, 5, -2)] and surface.right == []


def test_feet_become_metres_but_slopes_do_not_change() -> None:
    drawn = _read("", _surface("-2 10", side="right", template=SLOPE), unit='<Imperial linearUnit="foot"/>')
    assert drawn.sta == pytest.approx(30.48) and _flat(drawn.surfaces[0].right) == [(0, 3.048, -2)]


def test_middle_section_is_shown_and_differences_are_reported() -> None:
    narrow, wide = (_surface(f"0 0, {w} 0", side="right") for w in (5, 8))
    drawn = _read(narrow, wide, narrow)
    assert drawn.sta == 100 and drawn.surfaces[0].right[0].end == 8 and drawn.varies and drawn.count == 3
    assert not _read(wide, wide, wide).varies


@pytest.mark.parametrize(
    "section",
    [
        "",
        '<CrossSectSurf name="Đất"><PntList2D>-5 1 5 1</PntList2D></CrossSectSurf>',
        _surface("2 3", template=SLOPE),
        _surface("abc 1, 2 3"),
        _surface("1, 2"),
        _surface("nan 1, 2 3"),
        _surface("-2 5, -2 -3", side="left", template=SLOPE),
        _surface("0 0, 5 0", side="right").replace("<CrossSectPnt>5", '<CrossSectPnt dataFormat="Slope Distance">5'),
    ],
)
def test_nothing_is_shown_when_the_section_is_missing_or_unclear(section: str) -> None:
    assert _read(section) is None


def test_sections_are_ordered_by_station_before_taking_the_middle() -> None:
    marks = [_surface(f"0 0, {w} 0", side="right") for w in (5, 6, 7)]
    text = "".join(f'<CrossSect sta="{sta}">{m}</CrossSect>' for sta, m in zip((50, 0, 100), marks, strict=True))
    data = f"""<LandXML xmlns="http://www.landxml.org/schema/LandXML-1.2"><Units><Metric linearUnit="meter"/></Units>
    <Alignments><Alignment><CrossSects>{text}</CrossSects></Alignment></Alignments></LandXML>"""
    drawn = read_drawn_section(data.encode(), None)
    assert drawn.sta == 50 and drawn.surfaces[0].right[0].end == 5


def test_sections_come_from_the_chosen_route_only() -> None:
    good = _surface("0 0, 5 -0.1", side="right")
    assert _read(good) and _read(good, part=1) is None and _read(good, part=9) is None
