import itertools
import json
from pathlib import Path

import ezdxf
import pytest
import yaml
from app.drawing.samples import DEFAULT_DIR, build_model, generate
from lxml import etree
from pyproj import CRS, Transformer


def test_repeatable(tmp_path: Path) -> None:
    for folder in (tmp_path / "first", tmp_path / "second"):
        generate(folder)
        for name in ("tuyen_mau.xml", "tuyen_sach.xml", "tuyen_mau.dxf", "expected_violations.json"):
            assert (folder / name).read_bytes() == (DEFAULT_DIR / name).read_bytes()


def test_formats_and_origin() -> None:
    assert "VN-2000 / TM-3" in CRS(5897).name
    assert next(p.value for p in CRS(5897).coordinate_operation.params if p.code == "8802") == 105
    for name in ("tuyen_mau.xml", "tuyen_sach.xml"):
        root = etree.parse(DEFAULT_DIR / name).getroot()
        assert root.tag == "{http://www.landxml.org/schema/LandXML-1.2}LandXML"
        n, e = map(float, root.findtext(".//{*}Line/{*}Start").split())
        assert Transformer.from_crs(5897, 4326, always_xy=True).transform(e, n) == pytest.approx(
            (105.905, 20.60), abs=0.000008
        )
    doc = ezdxf.readfile(DEFAULT_DIR / "tuyen_mau.dxf")
    assert not doc.audit().errors
    assert {e.dxftype() for e in doc.modelspace() if e.dxf.layer == "TIM_TUYEN"} == {"LINE", "ARC"}


def test_answers() -> None:
    units = {
        r["id"]: r["unit"]
        for r in yaml.safe_load((DEFAULT_DIR.parents[1] / "rules/cao_toc_v1.yaml").read_text())
    }
    cases = json.loads((DEFAULT_DIR / "expected_violations.json").read_text())
    assert len({c["rule_id"] for c in cases}) >= 6
    for c in cases:
        assert set(c) == {"rule_id", "sta_from", "sta_to", "measured", "description"}
        assert 0 <= c["sta_from"] <= c["sta_to"] <= 5000
        assert set(c["measured"]) == {"value", "unit"}
        assert c["measured"]["unit"] == units[c["rule_id"]]
    road = build_model()
    a, b, c, d, e = road.alignment.horizontal[:5]
    assert a.type == c.type == e.type == "line" and b.radius == 180 and c.length == 15 and b.dir != d.dir
    p, q, r = road.alignment.vertical[:3]
    grade = (q.elev - p.elev) / (q.sta - p.sta)
    assert grade == 0.08
    assert q.curve_length / (grade - (r.elev - q.elev) / (r.sta - q.sta)) == 800
    sections = road.typical_sections
    assert sections[1].elements[0].width == 3
    assert sections[2].elements[0].count == 1
    assert sections[3].elements[1].width == 1


def test_clean() -> None:
    road = build_model(clean=True)
    h = road.alignment.horizontal
    for i, e in enumerate(h):
        if e.type == "arc":
            assert e.radius >= 1500 and h[i - 1].type == h[i + 1].type == "spiral"
    v = road.alignment.vertical
    assert all(abs((a.elev - b.elev) / (a.sta - b.sta)) <= 0.03 for a, b in itertools.pairwise(v))
    for sec in road.typical_sections:
        lane, shoulder, _ = sec.elements
        assert lane.width == 3.75 and lane.count >= 2 and shoulder.width >= 3
