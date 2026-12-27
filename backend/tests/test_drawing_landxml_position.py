"""Tuyến LandXML phải nằm đúng tọa độ ghi trong tệp. Hình học đối chứng tính riêng tại đây, không dùng mã của hệ thống."""

from cmath import exp as cexp
from math import dist, radians
from time import perf_counter

import pytest
from app.drawing import pipeline
from app.drawing.geometry import elev_at, point_at
from app.drawing.models import Project, RoadModel
from app.drawing.parsers.landxml import LandXMLError, parse_landxml
from app.drawing.samples import DEFAULT_DIR
from lxml import etree as ET

PROJECT = Project(name="T", crs="EPSG:5897", design_speed_kmh=80, road_class="cao_toc", terrain="dong_bang")
START = complex(500_000, 2_300_000)  # Đông + i Bắc


class Route:
    """Ghi lần lượt đoạn thẳng và cung, kèm điểm thật tại các lý trình."""

    def __init__(self, *, east_first: bool = False, decimals: int = 9) -> None:
        self.at, self.heading, self.sta = START, radians(60), 0.0
        self.east_first, self.decimals = east_first, decimals
        self.xml: list[str] = []
        self.truth: list[tuple[float, complex]] = [(0.0, START)]

    def point(self, tag: str, z: complex) -> str:
        pair = (z.real, z.imag) if self.east_first else (z.imag, z.real)
        return f"<{tag}>{pair[0]:.6f} {pair[1]:.6f}</{tag}>"

    def _add(self, tag: str, attrs: str, end: complex, length: float, center: complex | None = None) -> None:
        body = (
            self.point("Start", self.at)
            + (self.point("Center", center) if center is not None else "")
            + self.point("End", end)
        )
        d = self.decimals
        self.xml.append(f'<{tag} staStart="{self.sta:.{d}f}" length="{length:.{d}f}" {attrs}>{body}</{tag}>')
        self.at, self.sta = end, self.sta + length
        self.truth.append((self.sta, end))

    def line(self, length: float) -> "Route":
        self._add("Line", "", self.at + length * cexp(1j * self.heading), length)
        return self

    def arc(self, radius: float, length: float, rot: str, *, center: bool = True) -> "Route":
        side = 1 if rot == "ccw" else -1
        middle = (
            self.at + side * radius * cexp(1j * (self.heading + radians(90)))
            if side > 0
            else (self.at + radius * cexp(1j * (self.heading - radians(90))))
        )
        end = middle + (self.at - middle) * cexp(1j * side * length / radius)
        self.heading += side * length / radius
        self._add("Curve", f'rot="{rot}" radius="{radius}"', end, length, middle if center else None)
        return self

    def file(self, rest: str = "", head: str = "") -> bytes:
        return (
            '<LandXML xmlns="http://www.landxml.org/schema/LandXML-1.2" version="1.2">'
            f'<Units><Metric linearUnit="meter"/></Units>{head}<Alignments><Alignment name="A" staStart="0">'
            f"<CoordGeom>{''.join(self.xml)}</CoordGeom>{rest}</Alignment></Alignments></LandXML>"
        ).encode()

    def off(self, model: RoadModel) -> float:
        last = model.alignment.horizontal[-1]
        end = last.sta_start + last.length
        return max(dist(point_at(model, min(s, end)), (z.real, z.imag)) for s, z in self.truth)


def _curve(**options: object) -> Route:
    return Route(**options).line(500).arc(500, 400, "cw").line(500)


def _said(model: RoadModel, text: str) -> bool:
    return any(text in w for w in model.source.warnings)


def test_curve_between_lines_sits_on_the_written_points() -> None:
    route = _curve()
    model = parse_landxml(route.file(), PROJECT)
    assert route.off(model) < 0.001
    assert not _said(model, "lệch") and not _said(model, "gãy")


def test_east_first_file_is_noticed_even_with_a_line_after_the_curve() -> None:
    route = _curve(east_first=True)
    model = parse_landxml(route.file(), PROJECT)
    assert route.off(model) < 0.001
    assert _said(model, "Đông, Bắc")


@pytest.mark.parametrize(
    "change",
    [(b'rot="cw"', b'rot="ccw"'), (b'radius="500"', b'radius="250"'), (b'radius="500"', b'radius="5000"')],
)
def test_curve_data_that_contradicts_the_points_is_refused(change: tuple[bytes, bytes]) -> None:
    for center in (True, False):
        data = Route().line(500).arc(500, 400, "cw", center=center).line(500).file()
        with pytest.raises(LandXMLError, match="không khớp"):
            parse_landxml(data.replace(*change), PROJECT)


def test_curve_that_does_not_continue_the_line_keeps_its_own_direction() -> None:
    route = Route().line(500)
    route.heading += radians(6)
    route.arc(500, 400, "ccw").line(300)
    model = parse_landxml(route.file(), PROJECT)
    assert route.off(model) < 0.001
    assert _said(model, "gãy 6.0° tại lý trình 500.0 m")


def test_curve_that_breaks_away_from_its_clothoid_is_refused() -> None:
    route = Route().line(500)
    k, start, heading = 1 / 500, route.at, route.heading
    steps = [(i + 0.5) / 10 for i in range(1000)]  # clothoid 100 m, cộng từng đoạn 0,1 m
    end = start + sum(0.1 * cexp(1j * (heading + k * s * s / 200)) for s in steps)
    route._add("Spiral", 'rot="ccw" radiusStart="INF" radiusEnd="500" spiType="clothoid"', end, 100)
    route.heading = heading + k * 100 / 2
    good = parse_landxml(route.arc(500, 400, "ccw").line(300).file(), PROJECT)
    assert route.off(good) < 0.001
    bent = Route().line(500)
    bent._add("Spiral", 'rot="ccw" radiusStart="INF" radiusEnd="500" spiType="clothoid"', end, 100)
    bent.heading = heading + k * 100 / 2 + radians(6)
    with pytest.raises(LandXMLError, match="không khớp"):
        parse_landxml(bent.arc(500, 400, "ccw").line(300).file(), PROJECT)


def test_hole_between_two_elements_is_refused() -> None:
    route = Route().line(500)
    route.at += 50
    with pytest.raises(LandXMLError, match="lệch 50.00 m"):
        parse_landxml(route.arc(500, 400, "ccw").line(300).file(), PROJECT)


def test_hole_between_two_lines_is_refused_too() -> None:
    route = Route().line(500)
    route.at += 50
    with pytest.raises(LandXMLError, match="lệch 50.00 m"):
        parse_landxml(route.line(300).file(), PROJECT)


def test_rounded_stations_do_not_add_up_to_a_refusal() -> None:
    route = Route(decimals=2)
    for i in range(40):
        route.line(33.337 + i / 700).arc(400, 21.1137, ("cw", "ccw")[i % 2])
    assert route.off(parse_landxml(route.line(50).file(), PROJECT)) < 0.5


def test_optional_parts_of_the_schema() -> None:
    route = _curve()
    whole = route.file()
    bare = whole.replace(b' radius="500"', b"").replace(b'length="400.000000000"', b"")
    model = parse_landxml(bare, PROJECT)
    arc = model.alignment.horizontal[1]
    assert (arc.radius, arc.length) == (pytest.approx(500, abs=1e-3), pytest.approx(400, abs=1e-3))
    assert (
        route.off(parse_landxml(whole.replace(b"</CoordGeom>", b'<Feature code="x"/></CoordGeom>'), PROJECT))
        < 0.001
    )

    first = route.point("Start", START)
    named = whole.replace(first.encode(), b'<Start pntRef="P1"/>', 1).replace(
        b"<Alignments>",
        f'<CgPoints><CgPoint name="P1">{first[7:-8]}</CgPoint></CgPoints><Alignments>'.encode(),
    )
    assert route.off(parse_landxml(named, PROJECT)) < 0.001

    dot = Route().line(500).line(0).arc(500, 400, "cw").line(500)
    assert dot.off(parse_landxml(dot.file(), PROJECT)) < 0.001


def test_many_elements_are_read_quickly() -> None:
    route = Route()
    for i in range(4000):
        route.heading += (-1) ** i * 0.01
        route.line(10)
    begin = perf_counter()
    parse_landxml(route.file(), PROJECT)
    assert perf_counter() - begin < 3


def test_other_coordinate_system_in_the_file_is_reported() -> None:
    def read(code: str) -> RoadModel:
        return parse_landxml(_curve().file(head=f'<CoordinateSystem epsgCode="{code}"/>'), PROJECT)

    assert _said(read("5899"), "EPSG:5899 nhưng dự án chọn EPSG:5897")
    assert not _said(read("5897"), "hệ tọa độ")
    assert _said(read("99999"), "EPSG:99999")


GROUND = '<ProfAlign name="EG" {}><PVI>0 5</PVI><PVI>1400 5</PVI></ProfAlign>'
DESIGN = '<ProfAlign name="FG" {}><PVI>0 5</PVI><PVI>700 25</PVI><PVI>1400 5</PVI></ProfAlign>'


@pytest.mark.parametrize(
    "profiles",
    [
        "<Profile>" + GROUND.format('state="existing"') + DESIGN.format('state="proposed"') + "</Profile>",
        "<Profile>" + GROUND.format("") + DESIGN.format('state="proposed"') + "</Profile>",
        '<Profile state="existing">'
        + GROUND.format("")
        + "</Profile><Profile>"
        + DESIGN.format("")
        + "</Profile>",
        '<Profile><ProfAlign name="trong"/>' + DESIGN.format("") + "</Profile>",
    ],
)
def test_design_profile_is_chosen_over_existing_ground(profiles: str) -> None:
    model = parse_landxml(_curve().file(profiles), PROJECT)
    assert elev_at(model, 700) == 25
    assert not _said(model, "trắc dọc, đang dùng")


def test_unclear_or_missing_design_profile_is_said() -> None:
    both = parse_landxml(
        _curve().file("<Profile>" + GROUND.format("") + DESIGN.format("") + "</Profile>"), PROJECT
    )
    assert _said(both, "Tệp có 2 trắc dọc, đang dùng EG")
    ground = parse_landxml(
        _curve().file("<Profile>" + GROUND.format('state="existing"') + "</Profile>"), PROJECT
    )
    assert ground.alignment.vertical == [] and _said(ground, "chỉ có trắc dọc hiện trạng")


def test_vertical_curves_must_fit() -> None:
    def read(middle: str) -> RoadModel:
        body = f"<PVI>0 5</PVI>{middle}<PVI>1400 5</PVI>"
        return parse_landxml(
            _curve().file(f'<Profile><ProfAlign name="FG">{body}</ProfAlign></Profile>'), PROJECT
        )

    with pytest.raises(LandXMLError, match="chồng lên nhau"):
        read('<ParaCurve length="600">500 30</ParaCurve><ParaCurve length="600">700 20</ParaCurve>')
    with pytest.raises(LandXMLError, match="chồng lên nhau"):
        read('<ParaCurve length="900">200 30</ParaCurve>')
    assert elev_at(read('<ParaCurve length="0">700 25</ParaCurve>'), 700) == 25


def _process(first: float, last: float, name: str = "tuyen_sach.xml") -> pipeline.Result:
    root = ET.fromstring((DEFAULT_DIR / name).read_bytes())
    points = root.findall(".//{*}ProfAlign/*")
    for node, sta in ((points[0], first), (points[-1], last)):
        node.text = f"{sta} {node.text.split()[1]}"
    store = pipeline.FakeStorage()
    key = pipeline.create(store, PROJECT.model_copy(update={"design_speed_kmh": 100}))
    return pipeline.process_project(store, key, pipeline.upload(store, key, "a.xml", ET.tostring(root)))


def test_profile_a_little_short_is_extended_and_a_shorter_one_is_built_where_known() -> None:
    near = _process(0, 4999.9)
    assert near.model.alignment.vertical[-1].sta == 5000
    assert not _said(near.model, "Trắc dọc chỉ")
    part = _process(60, 4900)
    assert _said(part.model, "thân đường 3D chỉ dựng trong khoảng này")
    assert part.origin[:2] != near.origin[:2]


def test_findings_outside_the_profile_are_drawn_flat() -> None:
    found = {v.rule_id: v for v in _process(0, 3400, "tuyen_mau.xml").violations}
    assert {len(point) for point in found["X-LANE"].geometry.coordinates} == {3}
    assert {len(point) for point in found["X-SHOULDER"].geometry.coordinates} == {2}  # từ 3500 m, không có trắc dọc
