import re
from collections.abc import Iterator
from dataclasses import replace
from math import cos, degrees, dist, radians, sin
from pathlib import Path

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.checks import evaluate
from app.drawing.corridor import _crossfall
from app.drawing.geo import from_wgs84, to_wgs84
from app.drawing.geometry import point_at, tangent_at
from app.drawing.geometry.tangents import decompose, rebuild, station_map, with_horizontal
from app.drawing.models import RoadModel
from app.drawing.optimize import _move_superelevation
from app.drawing.parsers.dxf import DxfPlacement
from app.drawing.parsers.landxml import LandXMLError, parse_landxml, read_landxml_plan
from app.drawing.rules import load_rules, rules_path
from app.drawing.samples import DEFAULT_DIR, build_model
from fastapi.testclient import TestClient
from lxml import etree as ET
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

SAMPLE = DEFAULT_DIR / "tuyen_mau.xml"


@pytest.mark.parametrize("clean", [False, True])
def test_alignment(clean: bool) -> None:
    path = DEFAULT_DIR / ("tuyen_sach.xml" if clean else "tuyen_mau.xml")
    model = parse_landxml(path)
    assert model.source.warnings == []
    expected = build_model(clean)
    assert model.project == expected.project
    assert model.typical_sections == expected.typical_sections
    assert model.alignment.vertical == expected.alignment.vertical
    geom = ET.parse(path).find(".//{*}CoordGeom")
    assert len(geom) == len(model.alignment.horizontal) == 9
    for e, node in zip(model.alignment.horizontal, geom, strict=True):
        assert e.type == {"Line": "line", "Curve": "arc", "Spiral": "spiral"}[ET.QName(node).localname]
        assert e.sta_start == float(node.get("staStart"))
        assert e.length == float(node.get("length"))
        if e.type == "arc":
            assert e.radius == float(node.get("radius"))
            assert e.dir == ("right" if node.get("rot") == "cw" else "left")
        n, x = map(float, node.findtext("{*}End").split())
        assert dist(point_at(model, e.sta_start + e.length), (x, n)) < 0.01
    assert e.sta_start + e.length == 5000


def test_missing_data() -> None:
    root = ET.parse(SAMPLE).getroot()
    for node in root.findall(".//{*}Profile") + root.findall(".//{*}Feature"):
        node.getparent().remove(node)
    model = parse_landxml(ET.tostring(root), crs="EPSG:5897", design_speed_kmh=80)
    assert model.project.design_speed_kmh == 80
    assert not model.alignment.vertical and not model.typical_sections
    assert any("trắc dọc" in w for w in model.source.warnings)
    assert any("mặt cắt" in w for w in model.source.warnings)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"<LandXML>",
        b"<LandXML/>",
        SAMPLE.read_bytes().replace(b"meter", b"inch"),
        SAMPLE.read_bytes().replace(b"Alignments", b"Missing"),
        SAMPLE.read_bytes().replace(b'radius="180.0"', b'radius="nan"'),
        SAMPLE.read_bytes().replace(b'radiusEnd="2000.0"', b'radiusEnd="100"'),
    ],
)
def test_invalid(data: bytes) -> None:
    with pytest.raises(LandXMLError, match="LandXML|mét|Alignment|radius|Clothoid"):
        parse_landxml(data)


def test_xxe(tmp_path: Path) -> None:
    private = tmp_path / "private"
    private.write_text("PRIVATE_DATA")
    payload = SAMPLE.read_bytes().split(b"?>", 1)[1].replace(b"<PVI>", b"<PVI>&xxe;", 1)
    declaration = f'<!DOCTYPE LandXML [<!ENTITY xxe SYSTEM "{private.as_uri()}">]>'
    with pytest.raises(LandXMLError, match="DTD") as error:
        parse_landxml(declaration.encode() + payload)
    assert "PRIVATE_DATA" not in str(error.value)


def test_nonzero_start_north_and_implicit_length() -> None:
    data = b"""<LandXML xmlns="http://www.landxml.org/schema/LandXML-1.2">
    <Units><Metric linearUnit="meter"/></Units>
    <Alignments><Alignment staStart="150"><CoordGeom>
    <Line><Start>20 30</Start><End>120 30</End></Line>
    <Curve rot="cw" radius="100" length="157.07963267949">
    <Start>120 30</Start><Center>120 130</Center><End>220 130</End></Curve>
    </CoordGeom></Alignment></Alignments></LandXML>"""
    model = parse_landxml(data, crs="EPSG:5897")
    assert model.alignment.start_station == 150
    assert model.alignment.horizontal[1].sta_start == 250
    assert point_at(model, 407.07963267949) == pytest.approx((130, 220))


SUPER = """<Superelevation staStart="780" staEnd="1660"><BeginRunoutSta>780</BeginRunoutSta>
<BeginRunoffSta>800</BeginRunoffSta><FullSuperSta>1020</FullSuperSta><FullSuperelev>5</FullSuperelev>
<RunoffSta>1420</RunoffSta><StartofRunoutSta>1640</StartofRunoutSta><EndofRunoutSta>1660</EndofRunoutSta>
<BeginRunoutSta>2580</BeginRunoutSta><BeginRunoffSta>2600</BeginRunoffSta><FullSuperSta>2820</FullSuperSta><FullSuperelev>-4</FullSuperelev>
<RunoffSta>3220</RunoffSta><StartofRunoutSta>3440</StartofRunoutSta><EndofRunoutSta>3460</EndofRunoutSta></Superelevation>"""


def _with_super(text: str = SUPER, *, slope: bool = True) -> bytes:
    """Tuyến sạch: cong trái tại 1020–1420, cong phải tại 2820–3220, mặt đường dốc -2 % ra hai bên."""
    data = (DEFAULT_DIR / "tuyen_sach.xml").read_text(encoding="utf-8")
    if not slope:
        data = data.replace('<Property label="laneSlope" value="-2.0"/>', "")
    assert "</CoordGeom>" in data
    return data.replace("</CoordGeom>", "</CoordGeom>" + text, 1).encode()


def _rows(data: bytes) -> list[tuple[float, float, float]]:
    return [(r.sta, r.left_pct, r.right_pct) for r in parse_landxml(data).alignment.superelevation]


def test_superelevation_follows_turn_direction_and_keeps_crown() -> None:
    model = parse_landxml(_with_super())
    assert _rows(_with_super()) == [
        (0, -2, -2),
        (780, -2, -2),
        (800, -2, 0),
        (1020, -5, 5),
        (1420, -5, 5),
        (1640, -2, 0),
        (1660, -2, -2),
        (2580, -2, -2),
        (2600, 0, -2),
        (2820, 4, -4),
        (3220, 4, -4),
        (3440, 0, -2),
        (3460, -2, -2),
        (5000, -2, -2),
    ]
    assert any("2 đường cong" in w and "hướng rẽ" in w for w in model.source.warnings)


def test_superelevation_reaches_surface_and_rule() -> None:
    model = parse_landxml(_with_super())
    assert (_crossfall(model, 1200, "left"), _crossfall(model, 1200, "right")) == (-5, 5)
    rules = [r for r in load_rules(rules_path("cao_toc"), allow_unverified=True) if r.check == "superelevation"]
    known = {o.status for o in evaluate(model, rules).outcomes}
    unknown = {o.status for o in evaluate(parse_landxml(_with_super("")), rules).outcomes}
    assert rules and "insufficient_data" not in known and unknown == {"insufficient_data"}


def test_superelevation_without_known_crown_is_flat_outside_curves() -> None:
    rows = _rows(_with_super(slope=False))
    assert rows[0] == (800, 0, 0) and rows[-1] == (3440, 0, 0)
    assert any("dốc ngang thường" in w for w in parse_landxml(_with_super(slope=False)).source.warnings)


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("<RunoffSta>3220</RunoffSta>", "", "thứ 2 thiếu RunoffSta"),
        ("<FullSuperelev>-4<", "<FullSuperelev>-0.04<", "không giống siêu cao"),
        ("<FullSuperelev>-4<", "<FullSuperelev>40<", "không giống siêu cao"),
        ("<FullSuperelev>-4<", "<FullSuperelev>x<", "FullSuperelev"),
        ("<FullSuperSta>2820<", "<FullSuperSta>1100<", "không tăng dần|đúng một chiều"),
        ("<BeginRunoutSta>2580<", "<BeginRunoutSta>1650<", "không tăng dần"),
        ("<BeginRunoffSta>2600<", "<BeginRunoffSta>2580<", "cùng lý trình"),
        ("<BeginRunoutSta>2580</BeginRunoutSta>", "", "thứ 2 thiếu BeginRunoutSta"),
        ("<EndofRunoutSta>1660</EndofRunoutSta>", "", "thứ 2 nối với đường cong trước"),
        ("<EndofRunoutSta>3460</EndofRunoutSta>", "", "thứ 2 thiếu EndofRunoutSta"),
        ("<BeginRunoutSta>780</BeginRunoutSta>", "", "thứ 1 thiếu BeginRunoutSta"),
        ("<StartofRunoutSta>3440<", "<StartofRunoutSta>5400<", "ngoài tuyến"),
        ("</Superelevation>", "<AdverseSE>adverse</AdverseSE></Superelevation>", "adverse"),
        (">2600<", ">3300<", "không tăng dần"),
        (">1020<", ">200<", "không tăng dần"),
        (">3220<", ">2821<", None),
    ],
)
def test_unclear_superelevation_drops_whole_table(old: str, new: str, reason: str | None) -> None:
    assert SUPER.count(old) == 1
    model = parse_landxml(_with_super(SUPER.replace(old, new)))
    if reason is None:
        assert model.alignment.superelevation
        return
    assert model.alignment.superelevation == []
    assert any(w.startswith("Không dùng bảng siêu cao") and re.search(reason, w) for w in model.source.warnings)


def test_superelevation_spanning_two_directions_is_dropped() -> None:
    text = SUPER.split("<BeginRunoffSta>2600")[0].replace(">1420<", ">3000<").replace(">1640<", ">3440<")
    text = text.replace(">1660<", ">3500<") + "</Superelevation>"
    model = parse_landxml(_with_super(text))
    assert model.alignment.superelevation == []
    assert any("đúng một chiều" in w for w in model.source.warnings)


def test_joined_curves_may_omit_runout_between_them() -> None:
    text = SUPER.replace("<EndofRunoutSta>1660</EndofRunoutSta>", "").replace(
        "<BeginRunoutSta>2580</BeginRunoutSta>", ""
    )
    rows = _rows(_with_super(text))
    assert (1640, -2, 0) in rows and rows[rows.index((1640, -2, 0)) + 1] == (2600, 0, -2)


@pytest.mark.parametrize("lead", [0, 40])
def test_variant_moves_whole_transition_with_the_curve(lead: float) -> None:
    """`lead`: đoạn nối bắt đầu trước và kết thúc sau đường cong bao nhiêu mét."""
    text = SUPER
    for sta, shift in ((780, -lead), (800, -lead), (1640, lead), (1660, lead)):
        text = text.replace(f"Sta>{sta}<", f"Sta>{sta + shift}<")
    old = parse_landxml(_with_super(text))
    frame = decompose(old)
    curves = [replace(frame.curves[0], radius=2500), *frame.curves[1:]]
    new = with_horizontal(old, rebuild(old, frame, curves))
    rows = _move_superelevation(old, new, station_map(old, frame, frame.curves, curves))
    first, second = (e for e in new.alignment.horizontal if e.type == "arc")
    b, c = first.sta_start, first.sta_start + first.length
    a, d = b - 220, c + 220
    e, f, g = second.sta_start - 220, second.sta_start, second.sta_start + second.length
    end = new.alignment.horizontal[-1]
    expected = [
        0,
        a - lead - 20,
        a - lead,
        b,
        c,
        d + lead,
        d + lead + 20,
        e - 20,
        e,
        f,
        g,
        g + 220,
        g + 240,
        end.sta_start + end.length,
    ]
    assert abs(a - 800) > 1  # đường cong đã thật sự dời
    assert [r.sta for r in rows] == pytest.approx(expected, abs=1e-6)


def test_station_equation_is_reported() -> None:
    model = parse_landxml(_with_super('<StaEquation staAhead="600" staInternal="500" staBack="500"/>'))
    assert any("StaEquation" in w for w in model.source.warnings)


def _file(geom: str, *, profile: str = "", version: str = "1.2", units: str = '<Metric linearUnit="meter"/>') -> bytes:
    return f"""<LandXML xmlns="http://www.landxml.org/schema/LandXML-{version}" version="{version}"><Units>{units}</Units>
    <Alignments><Alignment staStart="0"><CoordGeom>{geom}</CoordGeom>
    <Profile><ProfAlign>{profile}</ProfAlign></Profile></Alignment></Alignments></LandXML>""".encode()


def _geom(model: RoadModel, *, scale: float = 1, inf: str = "INF", swap: bool = False) -> str:
    """Ghi bình đồ ra LandXML như phần mềm khác: đổi đơn vị, cách ghi vô cùng, thứ tự tọa độ."""
    elements, parts = model.alignment.horizontal, []
    for i, e in enumerate(elements):
        pts = [point_at(model, s) for s in (e.sta_start, e.sta_start + e.length)]
        a, b = (" ".join(repr(v / scale) for v in (p if swap else p[::-1])) for p in pts)
        ends = f"<Start>{a}</Start><End>{b}</End>"
        size = f'length="{e.length / scale!r}"'
        if e.type == "line":
            parts.append(f"<Line {size}>{ends}</Line>")
            continue
        near = [x if x is not None and x.type == "arc" else None for x in (elements[i - 1], elements[i + 1])]
        rot = "ccw" if (e if e.type == "arc" else near[0] or near[1]).dir == "left" else "cw"
        if e.type == "arc":
            parts.append(f'<Curve rot="{rot}" radius="{e.radius / scale!r}" {size}>{ends}</Curve>')
        else:
            r0, r1 = (repr(x.radius / scale) if x else inf for x in near)
            parts.append(
                f'<Spiral rot="{rot}" spiType="clothoid" radiusStart="{r0}" radiusEnd="{r1}" {size}>{ends}</Spiral>'
            )
    return "".join(parts)


@pytest.mark.parametrize(("unit", "metres"), [("foot", 0.3048), ("USSurveyFoot", 1200 / 3937)])
def test_feet_version_11_and_huge_radius_match_metric_model(unit: str, metres: float) -> None:
    expected = build_model(True)
    profile = "".join(
        f'<ParaCurve length="{p.curve_length / metres!r}">{p.sta / metres!r} {p.elev / metres!r}</ParaCurve>'
        if p.curve_length
        else f"<PVI>{p.sta / metres!r} {p.elev / metres!r}</PVI>"
        for p in expected.alignment.vertical
    )
    data = _file(
        _geom(expected, scale=metres, inf="5.8979433558474924E+300"),
        profile=profile,
        version="1.1",
        units=f'<Imperial linearUnit="{unit}"/>',
    )
    model = parse_landxml(data, crs="EPSG:5897")
    for a, b in zip(model.alignment.horizontal, expected.alignment.horizontal, strict=True):
        assert (a.type, a.sta_start, a.length) == (b.type, pytest.approx(b.sta_start), pytest.approx(b.length))
        assert point_at(model, a.sta_start) == pytest.approx(point_at(expected, b.sta_start), abs=1e-3)
        if a.type == "spiral":
            assert a.A == pytest.approx(b.A)
    for a, b in zip(model.alignment.vertical, expected.alignment.vertical, strict=True):
        assert (a.sta, a.elev, a.curve_length) == pytest.approx((b.sta, b.elev, b.curve_length)) or not b.curve_length
        assert (a.sta, a.elev) == pytest.approx((b.sta, b.elev))
    assert any(unit in w for w in model.source.warnings)


def test_own_section_and_superelevation_are_scaled_with_the_file() -> None:
    data = _with_super().replace(b'<Metric linearUnit="meter"', b'<Imperial linearUnit="foot"')
    data = re.sub(rb"<Units>.*?</Units>", b'<Units><Imperial linearUnit="foot"/></Units>', data, flags=re.DOTALL)
    model = parse_landxml(data)
    section = model.typical_sections[0]
    assert section.sta_to == pytest.approx(5000 * 0.3048) and section.elements[0].width == pytest.approx(3.75 * 0.3048)
    assert section.elements[0].slope_pct == -2 and section.elements[0].count == 2
    row = model.alignment.superelevation[3]
    assert (row.sta, row.left_pct, row.right_pct) == (pytest.approx(1020 * 0.3048), -5, 5)


def _compound() -> RoadModel:
    """Thẳng, clothoid, cung R300, clothoid nối thẳng sang cung R200, clothoid, thẳng."""
    base = build_model(True)
    sta, elements = 0.0, []
    for item in (
        {"type": "line", "length": 100, "start": (500000, 2300000), "bearing_deg": 40},
        {"type": "spiral", "length": 60, "A": (300 * 60) ** 0.5},
        {"type": "arc", "length": 90, "radius": 300, "dir": "left"},
        {"type": "spiral", "length": 30, "A": (30 / (1 / 200 - 1 / 300)) ** 0.5},
        {"type": "arc", "length": 70, "radius": 200, "dir": "left"},
        {"type": "spiral", "length": 50, "A": (200 * 50) ** 0.5},
        {"type": "line", "length": 100, "start": (0, 0), "bearing_deg": 0},
    ):
        elements.append({**item, "sta_start": sta})
        sta += item["length"]
    model = base.model_dump()
    model["alignment"] = {"start_station": 0, "horizontal": elements, "vertical": [], "superelevation": []}
    model["source"]["format"] = "continuous"
    return RoadModel.model_validate(model)


def test_spiral_between_two_arcs_is_read_and_turns_continuously() -> None:
    drawn = _compound()
    # Góc quay của clothoid bằng độ cong trung bình nhân chiều dài.
    turn = 60 / 600 + 90 / 300 + 30 * (1 / 300 + 1 / 200) / 2 + 70 / 200 + 50 / 400
    assert tangent_at(drawn, 499) == pytest.approx((40 - degrees(turn)) % 360)
    last = drawn.alignment.horizontal[-1]
    last.start, last.bearing_deg = point_at(drawn, last.sta_start), tangent_at(drawn, 499)
    model = parse_landxml(_file(_geom(drawn)), crs="EPSG:5897")
    assert model.alignment.horizontal[3].A == pytest.approx(drawn.alignment.horizontal[3].A)
    assert not any("lệch" in w for w in model.source.warnings)
    for sta in (170, 255, 265, 279, 300, 390, 499):
        assert point_at(model, sta) == pytest.approx(point_at(drawn, sta), abs=1e-3)


def test_east_north_order_is_detected_from_the_curves() -> None:
    expected = build_model(True)
    model = parse_landxml(_file(_geom(expected, swap=True)), crs="EPSG:5897")
    assert point_at(model, 1200) == pytest.approx(point_at(expected, 1200), abs=1e-3)
    assert any("Đông, Bắc" in w for w in model.source.warnings)


def test_geometry_that_contradicts_coordinates_is_rejected_or_reported() -> None:
    good = _geom(build_model(True))
    with pytest.raises(LandXMLError, match=r"không khớp chiều dài và bán kính, lệch \d"):
        parse_landxml(_file(good.replace('="2000.0"', '="2100.0"')))
    x, y = point_at(build_model(True), 1420)
    off = good.replace(f"<End>{y!r} {x!r}</End>", f"<End>{y + 0.3!r} {x!r}</End>", 1)
    assert off != good
    assert any("lệch tới 0.30 m" in w for w in parse_landxml(_file(off)).source.warnings)


def test_kink_between_lines_keeps_file_coordinates() -> None:
    geom = "".join(
        f"<Line><Start>{a}</Start><End>{b}</End></Line>"
        for a, b in (("0 0", "100 0"), ("100 0", "100 80"), ("100 80", "100.00005 80"), ("100.00005 80", "200 80"))
    )
    model = parse_landxml(_file(geom), crs="EPSG:5897")
    assert point_at(model, 279) == pytest.approx((80, 199), abs=1e-3)
    assert model.alignment.horizontal[2].length == 0


@pytest.mark.parametrize(
    ("curve", "length"),
    [
        ('<CircCurve length="80" radius="2000">200 14</CircCurve>', 80),
        ('<UnsymParaCurve lengthIn="40" lengthOut="40">200 14</UnsymParaCurve>', 80),
        ('<UnsymParaCurve lengthIn="40" lengthOut="60">200 14</UnsymParaCurve>', None),
        ("<Other>200 14</Other>", None),
    ],
)
def test_other_vertical_curves(curve: str, length: float | None) -> None:
    line = "<Line><Start>0 0</Start><End>400 0</End></Line>"
    data = _file(line, profile=f"<PVI>0 10</PVI>{curve}<PVI>400 10</PVI><Feature/>")
    if length is None:
        with pytest.raises(LandXMLError, match="Trắc dọc có"):
            parse_landxml(data)
        return
    model = parse_landxml(data)
    assert [p.curve_length for p in model.alignment.vertical] == [None, length, None]
    assert any("cung tròn" in w for w in model.source.warnings) is ("Circ" in curve)


def test_unsupported_spiral_names_its_kind() -> None:
    data = _file(_geom(build_model(True)).replace('spiType="clothoid"', 'spiType="japaneseCubic"', 1))
    with pytest.raises(LandXMLError, match="japaneseCubic"):
        parse_landxml(data)


def test_spiral_turning_against_its_arc_is_rejected() -> None:
    geom = _geom(build_model(True))
    at = geom.index("<Spiral")
    flipped = geom[:at] + geom[at:].replace('rot="ccw"', 'rot="cw"', 1)
    assert flipped != geom
    with pytest.raises(LandXMLError, match="Clothoid không khớp cung tròn liền kề"):
        parse_landxml(_file(flipped))


def _two(broken: str = "") -> bytes:
    """Tuyến phụ thẳng 400 m đứng trước, tuyến chính là tuyến sạch."""
    side = """<Alignment name="Tuyến phụ" staStart="0"><CoordGeom><Line><Start>2300000 500000</Start>
    <End>2300400 500000</End></Line></CoordGeom></Alignment>"""
    data = (DEFAULT_DIR / "tuyen_sach.xml").read_text(encoding="utf-8")
    return data.replace("<Alignment ", side + broken + "<Alignment ", 1).encode()


def test_choose_one_of_several_routes() -> None:
    project = build_model(True).project
    plan = read_landxml_plan(_two('<Alignment name="Hỏng"/>'), project)
    assert plan.default_layer is False
    assert [(c.part, round(c.length_m), c.arcs, bool(c.line)) for c in plan.candidates] == [(1, 400, 0, True), (3, 5000, 2, True)]
    assert plan.candidates[0].layer == "Tuyến phụ"
    assert len(plan.warnings) == 1 and "1 tuyến: Hỏng" in plan.warnings[0]
    main = parse_landxml(_two(), project, part=2)
    assert main.alignment == parse_landxml(DEFAULT_DIR / "tuyen_sach.xml").alignment
    assert any("đang dùng tuyến" in w for w in main.source.warnings)
    first = parse_landxml(_two(), project)
    assert len(first.alignment.horizontal) == 1 and any("Alignment đầu tiên" in w for w in first.source.warnings)
    with pytest.raises(LandXMLError, match="không có tuyến thứ 3"):
        parse_landxml(_two(), project, part=3)


def test_plan_of_single_route_needs_no_choice_and_reports_errors() -> None:
    project = build_model(True).project
    plan = read_landxml_plan(SAMPLE.read_bytes(), project)
    assert plan.default_layer is True and len(plan.candidates) == 1
    with pytest.raises(LandXMLError, match="japaneseCubic"):
        read_landxml_plan(_file(_geom(build_model(True)).replace('"clothoid"', '"japaneseCubic"')), project)


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "designer", "contributor")
    with TestClient(create_app(settings)) as client:
        client.headers.update(login_headers(client, "designer"))
        yield client


def test_route_choice_through_api_survives_processing(client: TestClient) -> None:
    project = build_model(True).project.model_dump()
    url = "/drawing/projects/" + client.post("/drawing/projects", json=project).json()["id"]
    many = {"file": ("nhieu.xml", _two())}
    plan = client.post(url + "/landxml-plan", files=many)
    assert plan.status_code == 200 and [c["part"] for c in plan.json()["candidates"]] == [1, 2]
    assert client.post(url + "/landxml-plan", files={"file": ("a.ifc", b"x")}).status_code == 422
    assert client.post(url + "/landxml-plan", files={"file": ("a.xml", b"<x/>")}).status_code == 422
    assert client.post(url + "/files", params={"part": 9}, files=many).status_code == 422
    assert client.post(url + "/files", params={"part": 2}, files=many).status_code == 200
    assert client.post(url + "/process").status_code == 200
    model = client.get(url + "/model").json()["model"]
    assert len(model["alignment"]["horizontal"]) == 9 and model["source"]["file"] == "nhieu.xml"


def _local(angle: float = 30) -> bytes:
    """Tuyến mẫu chuyển về gốc tọa độ riêng và xoay `angle` độ, như tệp dùng hệ tọa độ công trường."""
    c, s = cos(radians(angle)), sin(radians(angle))

    def move(m: re.Match[str]) -> str:
        north, east = float(m[2]) - 2278933.693, float(m[3]) - 594138.857
        return f"<{m[1]}>{east * s + north * c:.9f} {east * c - north * s:.9f}</{m[1]}>"

    return re.sub(r"<(Start|End|Center)>(\S+) (\S+)</\1>", move, SAMPLE.read_text("utf-8")).encode()


def _ends(model: RoadModel) -> tuple[float, float]:
    last = model.alignment.horizontal[-1]
    return model.alignment.horizontal[0].sta_start, last.sta_start + last.length


def test_local_route_is_placed_by_two_points() -> None:
    project = build_model().project
    truth = parse_landxml(SAMPLE.read_bytes(), project)
    first, last = _ends(truth)
    plan = read_landxml_plan(_local(), project)
    (route,) = plan.candidates
    assert plan.default_layer and route.line is None
    assert any("đặt lên bản đồ" in w for w in plan.warnings)
    assert route.shape[0] == (0, 0)
    assert dist(*(route.shape[i] for i in (0, -1))) == pytest.approx(dist(point_at(truth, first), point_at(truth, last)), abs=0.01)

    place = DxfPlacement(**{k: to_wgs84(project.crs, point_at(truth, s)) for k, s in (("start", first), ("toward", last))})
    model = parse_landxml(_local(), project, place=place)
    for n in range(41):
        sta = first + (last - first) * n / 40
        assert dist(point_at(model, sta), point_at(truth, sta)) < 0.02
    # Đặt chỗ chỉ đổi vị trí và hướng, mọi số liệu còn lại giữ nguyên.
    assert model.alignment.vertical == truth.alignment.vertical and model.typical_sections == truth.typical_sections
    assert [e.length for e in model.alignment.horizontal] == [e.length for e in truth.alignment.horizontal]
    rules = load_rules(allow_unverified=True)
    found = [[(v.rule_id, v.sta_from) for v in evaluate(m, rules).violations] for m in (model, truth)]
    assert found[0] == found[1] and found[0]
    assert any("chênh +0.00%" in w or "chênh -0.00%" in w for w in model.source.warnings)
    assert any("Cao độ giữ nguyên" in w for w in model.source.warnings)


def test_route_in_place_has_no_shape_and_units_cannot_be_changed() -> None:
    project = build_model().project
    assert read_landxml_plan(SAMPLE.read_bytes(), project).candidates[0].shape is None
    # Có một tuyến đã đúng chỗ thì tệp có vị trí thật, tuyến lạc không phải thứ cần đặt.
    side = b'<Alignment name="Lac" staStart="0"><CoordGeom><Line><Start>0 0</Start><End>400 0</End></Line></CoordGeom></Alignment>'
    both = read_landxml_plan(SAMPLE.read_bytes().replace(b"<Alignment ", side + b"<Alignment ", 1), project)
    assert [(c.line is None, c.shape) for c in both.candidates] == [(True, None), (False, None)]
    ends = {"start": (105.9, 20.6), "toward": (105.91, 20.6)}
    for other in {"unit_m": 0.001}, {"swap_axes": True}:
        with pytest.raises(ValueError, match="không đổi đơn vị"):
            parse_landxml(_local(), project, place=DxfPlacement(**ends, **other))


def test_place_local_route_through_api(settings: Settings, db: Session) -> None:
    make_user(db, "designer", "contributor")
    start, toward = (105.9, 20.6), (105.91, 20.603)
    with TestClient(create_app(settings)) as client:
        client.headers.update(login_headers(client, "designer"))
        project = build_model().project
        url = "/drawing/projects/" + client.post("/drawing/projects", json=project.model_dump()).json()["id"]
        sent = client.post(url + "/files", params={"start": start, "toward": toward}, files={"file": ("a.xml", _local())})
        assert sent.status_code == 200 and any("tọa độ cục bộ" in w for w in sent.json()["warnings"])
        job = client.post(url + "/process")
        assert client.get(f"/jobs/{job.json()['job_id']}").json()["status"] == "succeeded"
        line = client.get(url + "/model").json()["centerline"]["coordinates"]
        assert line[0][:2] == pytest.approx(start, abs=1e-7)
        a, b, end = (from_wgs84(project.crs, p[:2]) for p in (start, toward, line[-1]))
        assert (b[0] - a[0]) * (end[1] - a[1]) == pytest.approx((b[1] - a[1]) * (end[0] - a[0]), rel=1e-4)
