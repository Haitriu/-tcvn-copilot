import re
from dataclasses import replace
from math import dist
from pathlib import Path

import pytest
from app.drawing.checks import evaluate
from app.drawing.corridor import _crossfall
from app.drawing.geometry import point_at
from app.drawing.geometry.tangents import decompose, rebuild, station_map, with_horizontal
from app.drawing.optimize import _move_superelevation
from app.drawing.parsers.landxml import LandXMLError, parse_landxml
from app.drawing.rules import load_rules, rules_path
from app.drawing.samples import DEFAULT_DIR, build_model
from lxml import etree as ET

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
        SAMPLE.read_bytes().replace(b"meter", b"foot"),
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
    text = SUPER.replace("<EndofRunoutSta>1660</EndofRunoutSta>", "").replace("<BeginRunoutSta>2580</BeginRunoutSta>", "")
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
    expected = [0, a - lead - 20, a - lead, b, c, d + lead, d + lead + 20, e - 20, e, f, g, g + 220, g + 240, end.sta_start + end.length]
    assert abs(a - 800) > 1  # đường cong đã thật sự dời
    assert [r.sta for r in rows] == pytest.approx(expected, abs=1e-6)


def test_station_equation_is_reported() -> None:
    model = parse_landxml(_with_super('<StaEquation staAhead="600" staInternal="500" staBack="500"/>'))
    assert any("StaEquation" in w for w in model.source.warnings)
