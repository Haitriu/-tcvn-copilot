from math import dist
from pathlib import Path

import pytest
from app.drawing.geometry import point_at
from app.drawing.parsers.landxml import LandXMLError, parse_landxml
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
