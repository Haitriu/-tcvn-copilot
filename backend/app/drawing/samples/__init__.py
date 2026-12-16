"""Sinh bộ mẫu. Mỗi Feature code="TypicalSection" chứa các Property theo lý trình.
laneCount là số làn mỗi chiều. Các bề rộng tính bằng mét.
"""

import json
from math import atan2, cos, degrees, radians, sin, sqrt
from pathlib import Path

import ezdxf
from lxml import etree as ET
from pyproj import Transformer

from app.drawing.geometry import point_at, tangent_at
from app.drawing.models import Arc, Line, RoadModel, Spiral

DEFAULT_DIR = Path(__file__).resolve().parents[4] / "samples/drawing"
_NS = "http://www.landxml.org/schema/LandXML-1.2"


def _section(start: int, end: int, width: float = 3.75, count: int = 2, shoulder: float = 3) -> dict:
    return {
        "sta_from": start,
        "sta_to": end,
        "cut_slope": "1:1",
        "fill_slope": "1:1.5",
        "elements": [
            {"name": "lan_xe", "side": "both", "count": count, "width": width, "slope_pct": -2},
            {"name": "lan_dung_khan_cap", "side": "both", "width": shoulder},
            {"name": "dai_phan_cach", "side": "center", "width": 5},
        ],
    }


def build_model(clean: bool = False) -> RoadModel:
    origin = Transformer.from_crs(4326, 5897, always_xy=True).transform(105.905, 20.60)
    sections = (
        [_section(0, 5000)]
        if clean
        else [
            _section(0, 3000),
            _section(3000, 3300, width=3),
            _section(3300, 3500, count=1),
            _section(3500, 3800, shoulder=1),
            _section(3800, 5000),
        ]
    )
    profile = (
        [(0, 12, None), (2000, 32, 600), (5000, 2, None)]
        if clean
        else [(0, 12, None), (400, 44, 72), (2500, 23, 600), (5000, 48, None)]
    )
    model = RoadModel.model_validate(
        {
            "project": {
                "name": "Tuyến sạch" if clean else "Tuyến mẫu",
                "crs": "EPSG:5897",
                "design_speed_kmh": 100,
                "road_class": "cao_toc",
                "terrain": "dong_bang",
            },
            "alignment": {
                "start_station": 0,
                "horizontal": [
                    {
                        "type": "line",
                        "sta_start": 0,
                        "length": 800,
                        "start": tuple(round(c, 3) for c in origin),
                        "bearing_deg": 90,
                    }
                ],
                "vertical": [
                    {"sta": s, "elev": z, "curve_length": l, "curve_type": "parabola" if l else None}
                    for s, z, l in profile
                ],
                "superelevation": [],
            },
            "typical_sections": sections,
            "source": {
                "file": "tuyen_sach.xml" if clean else "tuyen_mau.xml",
                "format": "landxml",
                "warnings": [],
            },
        }
    )
    elements = model.alignment.horizontal

    def line(sta: int, end: int) -> None:
        elements.append(
            Line(
                type="line",
                sta_start=sta,
                length=end - sta,
                start=point_at(model, sta),
                bearing_deg=tangent_at(model, sta),
            )
        )

    def bend(sta: int, direction: str) -> None:
        a = sqrt(220 * 2000)
        elements.extend(
            [
                Spiral(type="spiral", sta_start=sta, length=220, A=a),
                Arc(type="arc", sta_start=sta + 220, length=400, radius=2000, dir=direction),
                Spiral(type="spiral", sta_start=sta + 620, length=220, A=a),
            ]
        )

    if clean:
        bend(800, "left")
        line(1640, 2600)
    else:
        elements.append(Arc(type="arc", sta_start=800, length=90, radius=180, dir="left"))
        line(890, 905)
        elements.append(Arc(type="arc", sta_start=905, length=450, radius=5000, dir="right"))
        line(1355, 2600)
    bend(2600, "right")
    line(3440, 5000)
    return model


def _center(model: RoadModel, arc: Arc) -> tuple[float, float]:
    x, y = point_at(model, arc.sta_start)
    bearing = radians(tangent_at(model, arc.sta_start))
    r = arc.radius if arc.dir == "left" else -arc.radius
    return x - r * cos(bearing), y + r * sin(bearing)


def _coords(p: tuple[float, float]) -> str:
    return f"{p[1]:.9f} {p[0]:.9f}"  # LandXML: Bắc, Đông


def _xml(model: RoadModel) -> bytes:
    root = ET.Element(
        "LandXML", nsmap={None: _NS}, version="1.2", date="2025-01-01", time="00:00:00", language="Vietnamese"
    )
    sub = ET.SubElement
    sub(
        sub(root, "Units"),
        "Metric",
        linearUnit="meter",
        areaUnit="squareMeter",
        volumeUnit="cubicMeter",
        temperatureUnit="celsius",
        pressureUnit="milliBars",
        angularUnit="decimal degrees",
        directionUnit="decimal degrees",
    )
    sub(root, "CoordinateSystem", name=model.project.crs, epsgCode="5897")
    sub(root, "Project", name=model.project.name, desc="Cao tốc 100 km/h")
    alignment = sub(
        sub(root, "Alignments"), "Alignment", name=model.project.name, staStart="0", length="5000"
    )
    geom = sub(alignment, "CoordGeom")
    elements = model.alignment.horizontal
    for i, e in enumerate(elements):
        s = e.sta_start
        start = point_at(model, s)
        end = point_at(model, s + e.length)
        attrs = {"length": str(e.length), "staStart": str(s)}
        if isinstance(e, Line):
            node = sub(geom, "Line", **attrs)
        else:
            arc = (
                e
                if isinstance(e, Arc)
                else (elements[i - 1] if isinstance(elements[i - 1], Arc) else elements[i + 1])
            )
            attrs["rot"] = "ccw" if arc.dir == "left" else "cw"
            if isinstance(e, Arc):
                node = sub(geom, "Curve", radius=str(e.radius), **attrs)
            else:
                entering = arc is elements[i + 1]
                node = sub(
                    geom,
                    "Spiral",
                    spiType="clothoid",
                    radiusStart="INF" if entering else str(arc.radius),
                    radiusEnd=str(arc.radius) if entering else "INF",
                    **attrs,
                )
        sub(node, "Start").text = _coords(start)
        if isinstance(e, Arc):
            sub(node, "Center").text = _coords(_center(model, e))
        elif isinstance(e, Spiral):
            # Giao điểm hai tiếp tuyến tại đầu và cuối clothoid.
            a, b = (radians(tangent_at(model, t)) for t in (s, s + e.length))
            d = ((end[0] - start[0]) * cos(b) - (end[1] - start[1]) * sin(b)) / sin(a - b)
            sub(node, "PI").text = _coords((start[0] + d * sin(a), start[1] + d * cos(a)))
        sub(node, "End").text = _coords(end)
    prof = sub(sub(alignment, "Profile", name="Trắc dọc"), "ProfAlign", name="Thiết kế")
    for p in model.alignment.vertical:
        node = sub(prof, "ParaCurve", length=str(p.curve_length)) if p.curve_length else sub(prof, "PVI")
        node.text = f"{p.sta} {p.elev}"
    for sec in model.typical_sections:
        feature = sub(alignment, "Feature", code="TypicalSection")
        lane, shoulder, median = sec.elements
        for key, value in {
            "staFrom": sec.sta_from,
            "staTo": sec.sta_to,
            "laneWidth": lane.width,
            "laneCount": lane.count,
            "shoulderWidth": shoulder.width,
            "medianWidth": median.width,
            "laneSlope": lane.slope_pct,
            "cutSlope": sec.cut_slope,
            "fillSlope": sec.fill_slope,
        }.items():
            sub(feature, "Property", label=key, value=str(value))
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True, pretty_print=True)


def _dxf(model: RoadModel, path: Path) -> None:
    previous = ezdxf.options.write_fixed_meta_data_for_testing
    try:
        ezdxf.options.write_fixed_meta_data_for_testing = True
        doc = ezdxf.new("R2010", units=ezdxf.units.M)
        doc.layers.add("TIM_TUYEN")
        space = doc.modelspace()
        attrs = {"layer": "TIM_TUYEN"}
        for e in model.alignment.horizontal:
            s = e.sta_start
            start, end = point_at(model, s), point_at(model, s + e.length)
            if isinstance(e, Arc):
                center = _center(model, e)
                angles = [degrees(atan2(y - center[1], x - center[0])) % 360 for x, y in (start, end)]
                if e.dir == "right":
                    angles.reverse()
                space.add_arc(center, e.radius, *angles, dxfattribs=attrs)
            elif isinstance(e, Spiral):
                # Dây cung dài tối đa 2 m.
                for offset in range(2, int(e.length) + 1, 2):
                    p = point_at(model, s + offset)
                    space.add_line(start, p, dxfattribs=attrs)
                    start = p
            else:
                space.add_line(start, end, dxfattribs=attrs)
        # ezdxf tự duyệt tập hợp kiểu thực thể theo thứ tự phụ thuộc PYTHONHASHSEED.
        for kind in sorted(doc.entitydb.dxf_types_in_use()):
            doc.classes.add_class(kind)
        doc.saveas(path)
    finally:
        ezdxf.options.write_fixed_meta_data_for_testing = previous


def generate(out: Path = DEFAULT_DIR) -> None:
    out.mkdir(parents=True, exist_ok=True)
    sample = build_model()
    for model in (sample, build_model(clean=True)):
        (out / model.source.file).write_bytes(_xml(model))
    _dxf(sample, out / "tuyen_mau.dxf")
    cases = [
        ("H-RMIN", 800, 890, 180, "m", "Cung trái bán kính nhỏ"),
        ("H-SPIRAL", 800, 890, 0, "m", "Thiếu clothoid ở hai đầu cung trái"),
        ("H-TANGENT", 890, 905, 15, "m", "Đoạn chêm ngắn giữa hai cung ngược chiều"),
        ("V-GMAX", 0, 400, 8, "%", "Dốc lên giữa hai PVI đầu"),
        ("V-RCREST", 364, 436, 800, "m", "Đường cong đứng lồi gắt"),
        ("X-LANE", 3000, 3300, 3, "m", "Làn xe hẹp"),
        ("X-COUNT", 3300, 3500, 1, "làn", "Chỉ một làn mỗi chiều"),
        ("X-SHOULDER", 3500, 3800, 1, "m", "Làn dừng khẩn cấp hẹp"),
    ]
    answers = [
        {"rule_id": rule, "sta_from": a, "sta_to": b, "measured": {"value": v, "unit": u}, "description": d}
        for rule, a, b, v, u, d in cases
    ]
    (out / "expected_violations.json").write_text(
        json.dumps(answers, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
