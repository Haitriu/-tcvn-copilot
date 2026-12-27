"""Tuyến IFC phải nằm đúng chỗ. Tệp và đáp án sinh tại đây (tích phân Simpson), không dùng bộ xuất của hệ thống."""

from cmath import exp as cexp
from math import cos, pi, sin
from time import perf_counter

import pytest
from app.drawing.geometry import elev_at, point_at
from app.drawing.models import Project, RoadModel
from app.drawing.parsers.ifc import IfcError, parse_ifc, read_ifc_plan
from app.infra import infra_from_road
from app.infra.ifc import export_ifc

PROJECT = Project(name="T", crs="EPSG:5897", design_speed_kmh=60, road_class="do_thi", terrain="dong_bang")
ORIGIN = complex(594_000, 2_278_900)
type Bend = tuple[str, float, float, float]  # loại, độ cong đầu, độ cong cuối, chiều dài
type Grade = tuple[str, float, float, float]  # loại, chiều dài, dốc đầu, dốc cuối
MAIN: list[Bend] = [("LINE", 0, 0, 200), ("CIRCULARARC", 1 / 300, 1 / 300, 150), ("LINE", 0, 0, 450)]
SLOPE: list[Grade] = [("CONSTANTGRADIENT", 800, 0.02, 0.02)]


def _walk(bends: list[Bend]) -> list[tuple[complex, float]]:
    """Điểm và hướng ở đầu từng đoạn, rồi ở cuối tuyến."""
    at, heading, found = 0j, 0.0, []
    for _, k0, k1, length in bends:
        found.append((at, heading))
        n, bend = 400, (k1 - k0) / length / 2 if length else 0
        for i in range(n + 1):
            s = length * i / n
            at += (1 if i in (0, n) else 4 if i % 2 else 2) * length / n / 3 * cexp(1j * (heading + k0 * s + bend * s * s))
        heading += (k0 + k1) / 2 * length
    return [*found, (at, heading)]


class File:
    def __init__(self, crs: str = "EPSG:5897") -> None:
        self.n = 100
        self.rows = [(
            "#1=IFCPROJECT('p',$,'P',$,$,$,$,(#10),#2);#2=IFCUNITASSIGNMENT((#3,#4));#3=IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.);"
            "#4=IFCSIUNIT(*,.PLANEANGLEUNIT.,$,.RADIAN.);#10=IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-5,#11,$);"
            "#11=IFCAXIS2PLACEMENT3D(#12,$,$);#12=IFCCARTESIANPOINT((0.,0.,0.));#21=IFCLOCALPLACEMENT($,#11);"
        )]  # fmt: skip
        self.locate(crs)

    def locate(self, crs: str) -> None:
        target = self.add(f"IFCPROJECTEDCRS('{crs}',$,$,$,$,$,#3)")
        self.add(f"IFCMAPCONVERSION(#10,{target},{ORIGIN.real!r},{ORIGIN.imag!r},0.,1.,0.,$)")

    def add(self, text: str) -> str:
        self.n += 1
        self.rows.append(f"#{self.n}={text};")
        return f"#{self.n}"

    def nest(self, mother: str, children: list[str], relation: str = "IFCRELNESTS") -> None:
        self.add(f"{relation}('g',$,$,$,{mother},({','.join(children)}))")

    def _layout(self, kind: str, segments: list[str]) -> str:
        layout = self.add(f"IFCALIGNMENT{kind}('g',$,$,$,$,$,$)")
        self.nest(layout, [self.add(f"IFCALIGNMENTSEGMENT('g',$,$,$,$,$,$,{s})") for s in segments])
        return layout

    def plan(self, bends: list[Bend]) -> str:
        rows = []
        for (kind, k0, k1, length), (at, heading) in zip(bends, _walk(bends), strict=False):
            point = self.add(f"IFCCARTESIANPOINT(({at.real:.9f},{at.imag:.9f}))")
            r0, r1 = (f"{1 / k if k else 0:.9f}" for k in (k0, k1))
            rows.append(self.add(f"IFCALIGNMENTHORIZONTALSEGMENT($,$,{point},{heading:.12f},{r0},{r1},{length:.9f},$,.{kind}.)"))
        return self._layout("HORIZONTAL", rows)

    def profile(self, grades: list[Grade], written: int = 12, jump: float = 0) -> str:
        """`written`: số chữ số thập phân của độ dốc ghi trong tệp. `jump`: cao độ hở thêm ở mỗi chỗ nối."""
        rows, sta, elev = [], 0.0, 10.0
        for kind, length, g0, g1 in grades:
            slopes = f"{g0:.{written}f},{g1:.{written}f}"
            rows.append(self.add(f"IFCALIGNMENTVERTICALSEGMENT($,$,{sta:.9f},{length:.9f},{elev:.9f},{slopes},$,.{kind}.)"))
            sta, elev = sta + length, elev + (g0 + g1) / 2 * length + jump
        return self._layout("VERTICAL", rows)

    def road(self, name: str, children: list[str], place: str = "#21") -> str:
        road = self.add(f"IFCALIGNMENT('g',$,'{name}',$,$,{place},$,$)")
        if children:
            self.nest(road, children)
        return road

    def place(self, at: tuple[float, float, float], angle: float = 0, parent: str = "$", up: str = "(0.,0.,1.)") -> str:
        point = self.add(f"IFCCARTESIANPOINT(({at[0]!r},{at[1]!r},{at[2]!r}))")
        along = self.add(f"IFCDIRECTION(({cos(angle):.12f},{sin(angle):.12f},0.))")
        axes = self.add(f"IFCAXIS2PLACEMENT3D({point},{self.add(f'IFCDIRECTION({up})')},{along})")
        return self.add(f"IFCLOCALPLACEMENT({parent},{axes})")

    def on_line(self, distance: float) -> str:
        point = self.add(f"IFCPOINTBYDISTANCEEXPRESSION(IFCLENGTHMEASURE({distance!r}),$,$,$,#12)")
        return self.add(f"IFCLINEARPLACEMENT($,{self.add(f'IFCAXIS2PLACEMENTLINEAR({point},$,$)')},$)")

    def mark(self, place: str, **values: str) -> str:
        mark = self.add(f"IFCREFERENT('g',$,'r',$,$,{place},$,.STATION.)")
        props = [self.add(f"IFCPROPERTYSINGLEVALUE('{k}',$,{v},$)") for k, v in values.items()]
        both = self.add(f"IFCPROPERTYSET('g',$,'Pset_Stationing',$,({','.join(props)}))")
        self.add(f"IFCRELDEFINESBYPROPERTIES('g',$,$,$,({mark}),{both})")
        return mark

    def data(self) -> bytes:
        body = "\n".join(self.rows)
        return f"ISO-10303-21;HEADER;FILE_SCHEMA(('IFC4X3_ADD2'));ENDSEC;DATA;\n{body}\nENDSEC;END-ISO-10303-21;".encode()

    def read(self) -> RoadModel:
        return parse_ifc(self.data(), PROJECT)


def _off(model: RoadModel, bends: list[Bend], origin: complex = ORIGIN, turn: float = 0) -> float:
    """Độ lệch lớn nhất tại các điểm nối và giữa từng đoạn."""
    worst, sta = 0.0, model.alignment.start_station
    end = model.alignment.horizontal[-1].sta_start + model.alignment.horizontal[-1].length
    halves = [b for kind, k0, k1, n in bends for b in ((kind, k0, (k0 + k1) / 2, n / 2), (kind, (k0 + k1) / 2, k1, n / 2))]
    for (*_, length), (at, _) in zip([*halves, ("", 0, 0, 0)], _walk(halves), strict=True):
        worst = max(worst, abs(complex(*point_at(model, min(sta, end))) - origin - at * cexp(1j * turn)))
        sta += length
    return worst


def _said(model: RoadModel, text: str) -> bool:
    return any(text in w for w in model.source.warnings)


@pytest.mark.parametrize("child_place", ["$", "#21"])
def test_shared_horizontal_stays_where_its_own_alignment_is(child_place: str) -> None:
    file = File()
    mother = file.road("Mẹ", [file.plan(MAIN)], file.place((1000.0, 500.0, 3.0), pi / 2))
    file.nest(mother, [file.road("Con", [file.profile(SLOPE)], child_place)], "IFCRELAGGREGATES")
    assert _off(file.read(), MAIN, ORIGIN + 1000 + 500j, pi / 2) < 1e-5


def test_horizontal_is_found_through_several_levels() -> None:
    file = File()
    top, middle = file.road("Ông", [file.plan(MAIN)]), file.road("Cha", [])
    file.nest(top, [middle], "IFCRELAGGREGATES")
    file.nest(middle, [file.road("Con", [file.profile(SLOPE)])], "IFCRELAGGREGATES")
    model = file.read()
    assert _off(model, MAIN) < 1e-5
    assert elev_at(model, 800) == pytest.approx(26)


def test_mother_with_its_own_route_is_still_listed() -> None:
    file, ramp = File(), [("LINE", 0, 0, 100)]
    mother = file.road("Chính", [file.plan(MAIN)])
    file.nest(mother, [file.road("Nhánh", [file.plan(ramp), file.profile([("CONSTANTGRADIENT", 100, 0, 0)])])])
    assert [(c.layer, round(c.length_m)) for c in read_ifc_plan(file.data(), PROJECT).candidates] == [("Chính", 800), ("Nhánh", 100)]


@pytest.mark.parametrize(("radius", "step", "count"), [(120_000, 2, 300), (200_000, 1, 2000)])
def test_vertical_curve_cut_into_tiny_chords_keeps_its_height(radius: float, step: float, count: int) -> None:
    grades = [("CONSTANTGRADIENT", step, 0.01 - (i + 0.5) * step / radius, 0.01 - (i + 0.5) * step / radius) for i in range(count)]
    file, length = File(), step * count
    file.road("A", [file.plan([("LINE", 0, 0, length)]), file.profile(grades)])
    model = file.read()
    for sta in (length * i / 20 for i in range(21)):
        assert elev_at(model, sta) == pytest.approx(10 + 0.01 * sta - sta**2 / 2 / radius, abs=0.005)


def test_rounded_grade_on_a_long_tangent() -> None:
    def read(jump: float) -> RoadModel:
        file = File()
        grades = [("CONSTANTGRADIENT", 3000, 0.012345, 0.012345), ("CONSTANTGRADIENT", 1000, -0.01, -0.01)]
        file.road("A", [file.plan([("LINE", 0, 0, 4000)]), file.profile(grades, written=5, jump=jump)])
        return file.read()

    assert elev_at(read(0), 3000) == pytest.approx(10 + 37.035, abs=0.03)
    with pytest.raises(IfcError, match="không liên tục"):  # hở 0,1 m thì không phải do làm tròn
        read(0.1)


def _length(value: float) -> str:
    return f"IFCLENGTHMEASURE({value!r})"


@pytest.mark.parametrize(
    ("distance", "values", "broken"),
    [
        (500.0, {"Station": _length(1500.0)}, False),
        (500.0, {"Station": _length(5000.0), "IncomingStation": _length(1500.0)}, True),
        (0.0, {"Station": _length(1000.0), "IncomingStation": _length(7000.0)}, False),
        (300.0, {"Station": _length(700.0), "HasIncreasingStation": "IFCBOOLEAN(.F.)"}, True),
        (300.0, {"Station": _length(1300.0), "HasIncreasingStation": "IFCBOOLEAN(.T.)"}, False),
    ],
)
def test_start_station_from_a_mark(distance: float, values: dict[str, str], broken: bool) -> None:
    file = File()
    file.road("A", [file.plan(MAIN), file.profile(SLOPE), file.mark(file.on_line(distance), **values)])
    model = file.read()
    assert model.alignment.start_station == 1000
    assert _said(model, "chỗ gãy hoặc giảm dần") == broken


def test_marks_that_lean_with_the_road_do_not_spoil_the_file() -> None:
    file = File()
    lean = "(-0.02,0.,0.9998)"
    marks = [
        file.mark(file.place((0.0, 0.0, 10.0), up=lean), Station=_length(1000.0)),
        file.mark(file.place((200.0, 0.0, 14.0), up=lean), Station=_length(1200.0)),
        file.mark(file.place((0.0, 0.0, 0.0), parent=file.on_line(200.0)), Station=_length(9.0)),
    ]
    file.road("A", [file.plan(MAIN), file.profile(SLOPE), *marks])
    model = file.read()
    assert model.alignment.start_station == 1000
    assert _off(model, MAIN) < 1e-5


C1, C2 = 1 / 300, 1 / 150
CURVES: list[list[Bend]] = [
    # Trứng: clothoid nối thẳng hai cung cùng chiều.
    [("LINE", 0, 0, 100), ("CIRCULARARC", C1, C1, 100), ("CLOTHOID", C1, C2, 50), ("CIRCULARARC", C2, C2, 80), ("LINE", 0, 0, 50)],
    # Hai clothoid ngược chiều gặp nhau tại độ cong 0.
    [("LINE", 0, 0, 100), ("CIRCULARARC", C1, C1, 100), ("CLOTHOID", C1, 0, 50), ("CLOTHOID", 0, -C2, 50), ("CIRCULARARC", -C2, -C2, 80)],
    # Clothoid duỗi thẳng rồi vào ngay một cung.
    [("CIRCULARARC", C1, C1, 100), ("CLOTHOID", C1, 0, 50), ("CIRCULARARC", C2, C2, 80), ("LINE", 0, 0, 50)],
    [("LINE", 0, 0, 100), ("CIRCULARARC", -C2, -C2, 80), ("CLOTHOID", 0, C1, 50), ("CIRCULARARC", C1, C1, 80)],
]  # fmt: skip


@pytest.mark.parametrize("bends", CURVES)
def test_clothoid_joints(bends: list[Bend]) -> None:
    file = File()
    file.road("A", [file.plan(bends), file.profile([("CONSTANTGRADIENT", sum(b[3] for b in bends), 0.01, 0.01)])])
    model = file.read()
    assert _off(model, bends) < 1e-5
    again = parse_ifc(export_ifc(infra_from_road(model)), PROJECT)
    assert _off(again, bends) < 1e-5


@pytest.mark.parametrize(
    "bends",
    [
        [("CLOTHOID", 0, C1, 50), ("CLOTHOID", C1, 0, 50)],
        [("LINE", 0, 0, 100), ("CLOTHOID", C1, -C2, 50), ("CIRCULARARC", -C2, -C2, 80)],
        [("CIRCULARARC", C2, C2, 80), ("CLOTHOID", C1, 0, 50)],
    ],
)
def test_clothoid_that_does_not_match_its_arc_is_refused(bends: list[Bend]) -> None:
    file = File()
    file.road("A", [file.plan(bends)])
    with pytest.raises(IfcError, match="Clothoid"):
        file.read()


@pytest.mark.parametrize("prefix", ["", "EPSG:", "EPSG::", "urn:ogc:def:crs:EPSG::", "urn:ogc:def:crs:EPSG:9.9.1:"])
def test_coordinate_system_code_is_understood(prefix: str) -> None:
    def read(code: str) -> RoadModel:
        file = File(prefix + code)
        file.road("A", [file.plan(MAIN)])
        return file.read()

    assert not _said(read("5897"), "đối chiếu")
    with pytest.raises(IfcError, match="EPSG:5899"):
        read("5899")


def test_repeated_coordinate_system_is_one_but_a_different_one_is_refused() -> None:
    for second in ("EPSG:5897", "EPSG:5899"):
        file = File()
        file.locate(second)
        file.road("A", [file.plan(MAIN)])
        if second == "EPSG:5897":
            assert _off(file.read(), MAIN) < 1e-5
        else:
            with pytest.raises(IfcError, match="nhiều phép đổi"):
                file.read()


def test_large_shared_property_set_is_read_once() -> None:
    file, n = File(), 6000
    marks = [file.add("IFCREFERENT('g',$,'r',$,$,#21,$,.STATION.)") for _ in range(n)]
    props = [file.add(f"IFCPROPERTYSINGLEVALUE('p{i}',$,$,$)") for i in range(n)]
    both = file.add(f"IFCPROPERTYSET('g',$,'Pset_Stationing',$,({','.join(props)}))")
    file.add(f"IFCRELDEFINESBYPROPERTIES('g',$,$,$,({','.join(marks)}),{both})")
    file.road("A", [file.plan(MAIN), *marks])
    begin = perf_counter()
    file.read()
    assert perf_counter() - begin < 5


@pytest.mark.parametrize(("count", "good"), [("null", True), ("2", True), ("0", False), ("-3", False), ("1000000", False)])
def test_lane_count_in_the_project_property_set(count: str, good: bool) -> None:
    file = File()
    section = (
        '{"sta_from":0,"sta_to":800,"cut_slope":"1:1","fill_slope":"1:1.5",'
        f'"elements":[{{"name":"lan_xe","side":"both","width":3.5,"slope_pct":-2,"count":{count}}}]}}'
    )
    road = file.road("A", [file.plan(MAIN)])
    prop = file.add(f"IFCPROPERTYSINGLEVALUE('1',$,IFCTEXT('{section}'),$)")
    both = file.add(f"IFCPROPERTYSET('g',$,'TCVN_MatCatNgang',$,({prop}))")
    file.add(f"IFCRELDEFINESBYPROPERTIES('g',$,$,$,({road}),{both})")
    if good:
        assert len(file.read().typical_sections) == 1
    else:
        with pytest.raises(IfcError, match="không hợp lệ"):
            file.read()
