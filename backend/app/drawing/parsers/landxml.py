"""Đọc tuyến đầu tiên của LandXML 1.2, cảnh báo nằm trong RoadModel.source.warnings."""

from math import atan2, degrees, dist, isclose, isfinite, sqrt
from pathlib import Path

from app.drawing.models import (
    Alignment,
    Arc,
    Horizontal,
    Line,
    Project,
    RoadModel,
    Source,
    Spiral,
    TypicalSection,
    VerticalPoint,
)
from lxml import etree as ET

_NS = "{http://www.landxml.org/schema/LandXML-1.2}"


class LandXMLError(ValueError):
    """Dữ liệu LandXML không hợp lệ hoặc không được hỗ trợ."""


def _number(value: str | None, field: str, *, positive: bool = False) -> float:
    try:
        n = float(value)
    except (ValueError, TypeError):
        raise LandXMLError(f"Thiếu hoặc sai số liệu {field}") from None
    if not isfinite(n) or (positive and n <= 0):
        raise LandXMLError(f"Giá trị {field} không hợp lệ")
    return n


def _point(node: ET._Element, name: str) -> tuple[float, float]:
    values = (node.findtext(_NS + name) or "").split()
    if len(values) < 2:
        raise LandXMLError(f"Thiếu tọa độ {name}")
    return _number(values[1], name), _number(values[0], name)


def _horizontal(alignment: ET._Element, sta: float) -> list[Horizontal]:
    geom = alignment.find(_NS + "CoordGeom")
    if geom is None or not len(geom) or geom[0].tag != _NS + "Line":
        raise LandXMLError("Cần CoordGeom bắt đầu bằng Line để xác định điểm đầu tuyến")
    elements = []
    for i, node in enumerate(geom):
        if node.get("staStart") is not None and not isclose(
            _number(node.get("staStart"), "staStart"), sta, abs_tol=0.001
        ):
            raise LandXMLError("Lý trình bình đồ không liên tục")
        start, end = _point(node, "Start"), _point(node, "End")
        if node.tag == _NS + "Line":
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = _number(node.get("length", str(dist(start, end))), "length", positive=True)
            if not isclose(dist(start, end), length, abs_tol=0.01):
                raise LandXMLError("Chiều dài Line không khớp tọa độ")
            elements.append(
                Line(
                    type="line",
                    sta_start=sta,
                    length=length,
                    start=start,
                    bearing_deg=degrees(atan2(dx, dy)) % 360,
                )
            )
        elif node.tag in (_NS + "Curve", _NS + "Spiral"):
            length = _number(node.get("length"), "length", positive=True)
            rot = node.get("rot")
            if rot not in ("cw", "ccw"):
                raise LandXMLError("Hướng cong rot phải là cw hoặc ccw")
            if node.tag == _NS + "Curve":
                elements.append(
                    Arc(
                        type="arc",
                        sta_start=sta,
                        length=length,
                        dir="left" if rot == "ccw" else "right",
                        radius=_number(node.get("radius"), "radius", positive=True),
                    )
                )
            else:
                first, last = (node.get(key, "").upper() for key in ("radiusStart", "radiusEnd"))
                entering = first == "INF"
                if node.get("spiType", "clothoid").lower() != "clothoid" or entering == (last == "INF"):
                    raise LandXMLError("Chỉ hỗ trợ clothoid nối đoạn thẳng và cung tròn")
                radius = _number(last if entering else first, "bán kính clothoid", positive=True)
                j = i + 1 if entering else i - 1
                other = i - 1 if entering else i + 1
                if (
                    j >= len(geom)
                    or geom[j].tag != _NS + "Curve"
                    or geom[j].get("rot") != rot
                    or not isclose(radius, _number(geom[j].get("radius"), "radius"), abs_tol=0.001)
                    or (other < len(geom) and geom[other].tag == _NS + "Curve")
                ):
                    raise LandXMLError("Clothoid không khớp cung tròn liền kề")
                elements.append(Spiral(type="spiral", sta_start=sta, length=length, A=sqrt(radius * length)))
        else:
            raise LandXMLError("Yếu tố CoordGeom chưa được hỗ trợ")
        sta += length
    return elements


def _vertical(alignment: ET._Element) -> list[VerticalPoint]:
    points = []
    node = alignment.find(f"{_NS}Profile/{_NS}ProfAlign")
    if node is None:
        return []
    for p in node:
        if p.tag not in (_NS + "PVI", _NS + "ParaCurve"):
            raise LandXMLError("Chỉ hỗ trợ PVI và ParaCurve trong ProfAlign")
        values = (p.text or "").split()
        if len(values) < 2:
            raise LandXMLError("Thiếu lý trình hoặc cao độ PVI")
        sta = _number(values[0], "lý trình PVI")
        length = _number(p.get("length"), "length", positive=True) if p.tag == _NS + "ParaCurve" else None
        if points and sta <= points[-1].sta:
            raise LandXMLError("Lý trình PVI phải tăng dần")
        points.append(
            VerticalPoint(
                sta=sta,
                elev=_number(values[1], "cao độ"),
                curve_length=length,
                curve_type="parabola" if length else None,
            )
        )
    if points and (points[0].curve_length or points[-1].curve_length):
        raise LandXMLError("ParaCurve phải nằm giữa hai điểm trắc dọc")
    return points


def _section(feature: ET._Element) -> TypicalSection:
    props = {p.get("label"): p.get("value") for p in feature.findall(_NS + "Property")}

    def positive(key: str) -> float:
        return _number(props.get(key), key, positive=True)

    start, end = (_number(props.get(k), k) for k in ("staFrom", "staTo"))
    if end <= start:
        raise LandXMLError("Khoảng lý trình mặt cắt không hợp lệ")
    return TypicalSection.model_validate(
        {
            "sta_from": start,
            "sta_to": end,
            "cut_slope": props.get("cutSlope", ""),
            "fill_slope": props.get("fillSlope", ""),
            "elements": [
                {
                    "name": "lan_xe",
                    "side": "both",
                    "width": positive("laneWidth"),
                    "count": positive("laneCount"),
                    "slope_pct": _number(props["laneSlope"], "laneSlope") if "laneSlope" in props else None,
                },
                {"name": "lan_dung_khan_cap", "side": "both", "width": positive("shoulderWidth")},
                {"name": "dai_phan_cach", "side": "center", "width": positive("medianWidth")},
            ],
        }
    )


def parse_landxml(
    source: bytes | str | Path,
    project: Project | None = None,
    *,
    crs: str | None = None,
    design_speed_kmh: int = 100,
) -> RoadModel:
    """Đọc bytes hoặc đường dẫn. Thông tin dự án truyền vào được ưu tiên."""
    parser = ET.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        huge_tree=False,
        remove_comments=True,
        remove_pis=True,
    )
    try:
        path = None if isinstance(source, bytes) else Path(source)
        root = ET.fromstring(path.read_bytes() if path else source, parser)
        if root.getroottree().docinfo.doctype:
            raise LandXMLError("Không cho phép DTD trong LandXML")
        if root.tag != _NS + "LandXML" or root.get("version", "1.2") != "1.2":
            raise LandXMLError("Cần tài liệu LandXML 1.2 đúng không gian tên")
        metric = root.find(f"{_NS}Units/{_NS}Metric")
        if metric is None or metric.get("linearUnit") != "meter":
            raise LandXMLError("Đơn vị chiều dài phải là mét (meter)")
        alignments = root.findall(f"{_NS}Alignments/{_NS}Alignment")
        if not alignments:
            raise LandXMLError("Thiếu Alignment trong LandXML")
        alignment = alignments[0]
        warnings = []
        if len(alignments) > 1:
            warnings.append("Có nhiều tuyến, chỉ đọc Alignment đầu tiên")
        sta = _number(alignment.get("staStart", "0"), "staStart")
        horizontal = _horizontal(alignment, sta)
        vertical = _vertical(alignment)
        sections = [_section(f) for f in alignment.findall(f"{_NS}Feature[@code='TypicalSection']")]
        if len(vertical) < 2:
            warnings.append("Thiếu dữ liệu trắc dọc (Profile)")
        if not sections:
            warnings.append("Thiếu mặt cắt ngang điển hình (TypicalSection)")
        if project is None:
            system = root.find(_NS + "CoordinateSystem")
            if not crs and system is not None:
                crs = "EPSG:" + system.get("epsgCode") if system.get("epsgCode") else system.get("name")
            if not crs:
                warnings.append("Thiếu hệ tọa độ dự án")
            project = Project(
                name=alignment.get("name", "Tuyến"),
                crs=crs or "",
                design_speed_kmh=design_speed_kmh,
                road_class="cao_toc",
                terrain="dong_bang",
            )
        return RoadModel(
            project=project,
            alignment=Alignment(
                start_station=sta, horizontal=horizontal, vertical=vertical, superelevation=[]
            ),
            typical_sections=sections,
            source=Source(file=path.name if path else "landxml.xml", format="landxml", warnings=warnings),
        )
    except LandXMLError:
        raise
    except (ET.XMLSyntaxError, OSError, ValueError, OverflowError) as exc:
        raise LandXMLError("Không đọc được LandXML, hãy kiểm tra tệp và số liệu") from exc
