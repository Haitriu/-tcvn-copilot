"""Đọc một tuyến của LandXML 1.1 hoặc 1.2, cảnh báo nằm trong RoadModel.source.warnings."""

from collections.abc import Iterator
from contextlib import contextmanager
from math import atan2, degrees, dist, isclose, isfinite, sqrt
from pathlib import Path

from app.drawing.geometry import point_at
from app.drawing.models import (
    Alignment,
    Arc,
    Horizontal,
    Line,
    Project,
    RoadModel,
    Source,
    Spiral,
    Superelevation,
    TypicalSection,
    VerticalPoint,
)
from app.drawing.parsers.dxf import DxfPlacement, DxfPlan, place_road, road_candidate, settle_routes
from lxml import etree as ET

_NS = "{http://www.landxml.org/schema/LandXML-1.2}"
# Hai bản này định nghĩa tuyến, đơn vị và siêu cao giống hệt nhau. Bản 1.0 khác nên chưa nhận.
_NS_11 = "{http://www.landxml.org/schema/LandXML-1.1}"
_METRES = {"meter": 1.0, "foot": 0.3048, "USSurveyFoot": 1200 / 3937}
_MAX_LISTED = 200
_LENGTH_ATTRS = ("staStart", "length", "radius", "radiusStart", "radiusEnd", "lengthIn", "lengthOut")
_LENGTH_TEXTS = {"Start", "End", "PVI", "ParaCurve", "CircCurve", "UnsymParaCurve"}
_LENGTH_LABELS = {"staFrom", "staTo", "laneWidth", "shoulderWidth", "medianWidth"}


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


def _scale(text: str, factor: float) -> str:
    try:
        return " ".join(repr(float(v) * factor) for v in text.split())
    except ValueError:
        return text  # để trình đọc phía sau báo đúng trường bị sai


def _to_metres(alignment: ET._Element, factor: float) -> None:
    """Đổi mọi chiều dài, lý trình, tọa độ và cao độ mà trình đọc dùng sang mét."""
    for node in alignment.iter(ET.Element):
        name = ET.QName(node).localname
        for key in _LENGTH_ATTRS:
            if node.get(key) is not None:
                node.set(key, _scale(node.get(key), factor))
        if node.text and (name in _LENGTH_TEXTS or name in _SUPER_ORDER):
            node.text = _scale(node.text, factor)
        if name == "Property" and node.get("label") in _LENGTH_LABELS:
            node.set("value", _scale(node.get("value", ""), factor))


def _point(node: ET._Element, name: str) -> tuple[float, float]:
    values = (node.findtext(_NS + name) or "").split()
    if len(values) < 2:
        raise LandXMLError(f"Thiếu tọa độ {name}")
    return _number(values[1], name), _number(values[0], name)


def _is_straight(radius: str | None) -> bool:
    """Phần mềm ghi bán kính vô cùng bằng INF hoặc bằng một số rất lớn."""
    try:
        return float(radius or "") > 1e9
    except ValueError:
        return False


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
            if length < 0.001:
                length = 0.0  # khe do làm tròn số, không phải đoạn thẳng chêm giữa hai đường cong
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
                kind = node.get("spiType", "clothoid")
                if kind.lower() != "clothoid":
                    raise LandXMLError(f"Tệp dùng đường cong chuyển tiếp kiểu {kind}, hệ thống mới đọc được clothoid")
                bends = []
                for key, j in (("radiusStart", i - 1), ("radiusEnd", i + 1)):
                    arc = geom[j] if 0 <= j < len(geom) and geom[j].tag == _NS + "Curve" else None
                    if _is_straight(node.get(key)):
                        if arc is not None:
                            raise LandXMLError("Clothoid không khớp cung tròn liền kề")
                        bends.append(0.0)
                        continue
                    radius = _number(node.get(key), "bán kính clothoid", positive=True)
                    if (
                        arc is None
                        or arc.get("rot") != rot
                        or not isclose(radius, _number(arc.get("radius"), "radius"), abs_tol=0.001)
                    ):
                        raise LandXMLError("Clothoid không khớp cung tròn liền kề")
                    bends.append(1 / radius)
                change = abs(bends[1] - bends[0])
                if change < 1e-12:
                    raise LandXMLError("Clothoid có bán kính hai đầu bằng nhau")
                elements.append(Spiral(type="spiral", sta_start=sta, length=length, A=sqrt(length / change)))
        else:
            raise LandXMLError("Yếu tố CoordGeom chưa được hỗ trợ")
        sta += length
    return elements


def _vertical(alignment: ET._Element, warnings: list[str]) -> list[VerticalPoint]:
    points = []
    node = alignment.find(f"{_NS}Profile/{_NS}ProfAlign")
    if node is None:
        return []
    for p in node:
        if p.tag == _NS + "Feature":
            continue
        if p.tag == _NS + "UnsymParaCurve":
            half = _number(p.get("lengthIn"), "lengthIn", positive=True)
            if not isclose(half, _number(p.get("lengthOut"), "lengthOut"), rel_tol=1e-6):
                raise LandXMLError("Trắc dọc có đường cong đứng hai nửa dài khác nhau, hệ thống chưa đọc được")
            p.set("length", repr(2 * half))
        curved = p.tag in (_NS + "ParaCurve", _NS + "CircCurve", _NS + "UnsymParaCurve")
        if not curved and p.tag != _NS + "PVI":
            raise LandXMLError(f"Trắc dọc có {ET.QName(p).localname}, hệ thống chưa đọc được loại này")
        values = (p.text or "").split()
        if len(values) < 2:
            raise LandXMLError("Thiếu lý trình hoặc cao độ PVI")
        sta = _number(values[0], "lý trình PVI")
        length = _number(p.get("length"), "length", positive=True) if curved else None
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
    if node.find(_NS + "CircCurve") is not None:
        warnings.append("Đường cong đứng dạng cung tròn được dựng bằng parabol cùng chiều dài.")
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


_SUPER_ORDER = ("BeginRunoutSta", "BeginRunoffSta", "FullSuperSta", "RunoffSta", "StartofRunoutSta", "EndofRunoutSta")


def _super_groups(alignment: ET._Element) -> list[dict[str, str]]:
    """Mỗi đường cong là một nhóm mốc. Lược đồ cho phép nhiều nhóm nối nhau trong một phần tử Superelevation."""
    groups = []
    for node in alignment.findall(_NS + "Superelevation"):
        group: dict[str, str] = {}
        for child in node:
            name = ET.QName(child).localname
            if name == "Feature":
                continue
            # Lặp lại một mốc, hoặc gặp mốc đứng trước mốc đã đọc, là sang đường cong mới.
            later = _SUPER_ORDER[_SUPER_ORDER.index(name) :] if name in _SUPER_ORDER else (name,)
            if any(n in group for n in later):
                groups.append(group)
                group = {}
            group[name] = (child.text or "").strip()
        if group:
            groups.append(group)
    return groups


def _super_curve(group: dict[str, str], horizontal: list[Horizontal], crown: float) -> list[Superelevation]:
    """Mép lưng bằng 0 tại BeginRunoffSta, đạt siêu cao tại FullSuperSta. Mép bụng đi thẳng từ dốc thường tới siêu cao."""
    if group.get("AdverseSE", "non-adverse") != "non-adverse":
        raise LandXMLError("ghi là siêu cao ngược (adverse)")
    names = ("BeginRunoffSta", "FullSuperSta", "RunoffSta", "StartofRunoutSta")
    missing = [n for n in (*names, "FullSuperelev") if not group.get(n)]
    if missing:
        raise LandXMLError("thiếu " + ", ".join(missing))
    flat, full, leave, level = (_number(group[n], n) for n in names)
    value = abs(_number(group["FullSuperelev"], "FullSuperelev"))
    # Lược đồ ghi đơn vị là %. Trị số quá nhỏ thường là tỉ số (0.06), quá lớn là sai cột.
    if not 0.2 <= value <= 15:
        raise LandXMLError(f"trị số {value:g} không giống siêu cao tính bằng %")
    sides = {
        e.dir
        for e in horizontal
        if isinstance(e, Arc) and min(e.sta_start + e.length, leave) - max(e.sta_start, full) > 0.001
    }
    if len(sides) != 1:
        raise LandXMLError("không nằm trên đúng một chiều đường cong")
    outer_left = sides == {"right"}

    def row(sta: float, outer: float, inner: float) -> Superelevation:
        left, right = (outer, inner) if outer_left else (inner, outer)
        return Superelevation(sta=sta, left_pct=left, right_pct=right)

    rows = [row(flat, 0, crown), row(full, value, -value), row(leave, value, -value), row(level, 0, crown)]
    # Không biết dốc thường thì đoạn vuốt dốc chỉ là mặt phẳng, không cần mốc.
    if crown and group.get("BeginRunoutSta"):
        rows.insert(0, row(_number(group["BeginRunoutSta"], "BeginRunoutSta"), crown, crown))
    if crown and group.get("EndofRunoutSta"):
        rows.append(row(_number(group["EndofRunoutSta"], "EndofRunoutSta"), crown, crown))
    return rows


def _superelevation(
    alignment: ET._Element, horizontal: list[Horizontal], sections: list[TypicalSection], warnings: list[str]
) -> list[Superelevation]:
    """Đọc trọn bảng hoặc bỏ cả bảng: thiếu một đường cong sẽ bị luật hiểu nhầm là không có siêu cao."""
    groups = _super_groups(alignment)
    if not groups:
        return []
    slopes = {e.slope_pct for s in sections for e in s.elements if e.name == "lan_xe"} - {None}
    crown = slopes.pop() if len(slopes) == 1 else 0.0
    start, end = horizontal[0].sta_start, horizontal[-1].sta_start + horizontal[-1].length
    rows: list[Superelevation] = []
    for i, group in enumerate(groups, 1):
        # Hai đường cong nối liền thì cả hai cùng bỏ trống mốc vuốt dốc. Chỉ thiếu một bên là không rõ vuốt từ đâu.
        opens = bool(group.get("BeginRunoutSta"))
        closed = i == 1 or bool(groups[i - 2].get("EndofRunoutSta"))
        try:
            if crown and opens != closed:
                raise LandXMLError("thiếu BeginRunoutSta" if closed else "nối với đường cong trước thiếu EndofRunoutSta")
            if crown and i == len(groups) and not group.get("EndofRunoutSta"):
                raise LandXMLError("thiếu EndofRunoutSta")
            curve = _super_curve(group, horizontal, crown)
            for r in curve:
                if not start - 0.001 <= r.sta <= end + 0.001:
                    raise LandXMLError("có lý trình ngoài tuyến")
                if rows and isclose(r.sta, rows[-1].sta, abs_tol=0.001):
                    if (r.left_pct, r.right_pct) != (rows[-1].left_pct, rows[-1].right_pct):
                        raise LandXMLError("có hai độ nghiêng tại cùng lý trình")
                    continue
                if rows and r.sta < rows[-1].sta:
                    raise LandXMLError("có lý trình không tăng dần")
                rows.append(r)
        except LandXMLError as exc:
            warnings.append(f"Không dùng bảng siêu cao trong tệp: đường cong thứ {i} {exc}.")
            return []
    if crown:
        # Ngoài đường cong mặt đường giữ dốc ngang thường, không kéo dốc của mốc gần nhất.
        if rows[0].sta - start > 0.001:
            rows.insert(0, Superelevation(sta=start, left_pct=crown, right_pct=crown))
        if end - rows[-1].sta > 0.001:
            rows.append(Superelevation(sta=end, left_pct=crown, right_pct=crown))
    else:
        warnings.append("Tệp không cho biết dốc ngang thường, mặt đường ngoài đoạn siêu cao để phẳng.")
    warnings.append(
        f"Đã đọc siêu cao của {len(groups)} đường cong. Hướng nghiêng lấy theo hướng rẽ, không theo dấu ghi trong tệp."
    )
    return rows


def _swap_axes(alignment: ET._Element) -> None:
    for node in alignment.find(_NS + "CoordGeom").iter(_NS + "Start", _NS + "End"):
        first, second, *rest = node.text.split()
        node.text = " ".join((second, first, *rest))


def _place(model: RoadModel, alignment: ET._Element) -> tuple[float, float]:
    """Độ lệch lớn nhất, và lý trình của nó, giữa vị trí dựng từ chiều dài, bán kính và điểm cuối ghi trong tệp."""
    ends = zip(model.alignment.horizontal, alignment.find(_NS + "CoordGeom"), strict=True)
    return max(
        (dist(point_at(model, e.sta_start + e.length), _point(node, "End")), e.sta_start + e.length) for e, node in ends
    )


def _check_position(model: RoadModel, alignment: ET._Element) -> None:
    gap, sta = _place(model, alignment)
    if gap > 1:
        # Chuẩn ghi Bắc trước, Đông sau. Vài phần mềm ghi ngược, khi đó mọi đường cong rẽ sai phía.
        _swap_axes(alignment)
        swapped = _horizontal(alignment, model.alignment.start_station)
        other = model.model_copy(update={"alignment": model.alignment.model_copy(update={"horizontal": swapped})})
        if _place(other, alignment)[0] > 0.05:
            raise LandXMLError(
                f"Tọa độ trong tệp không khớp chiều dài và bán kính, lệch {gap:.2f} m tại lý trình {sta:.1f} m"
            )
        model.alignment.horizontal = swapped
        model.source.warnings.append("Tệp ghi tọa độ theo thứ tự Đông, Bắc, đã đọc theo thứ tự đó. Hãy đối chiếu vị trí.")
    elif gap > 0.05:
        model.source.warnings.append(
            f"Tuyến dựng lại lệch tới {gap:.2f} m so với tọa độ trong tệp, tại lý trình {sta:.1f} m."
        )


@contextmanager
def _guard() -> Iterator[None]:
    try:
        yield
    except LandXMLError:
        raise
    except (ET.XMLSyntaxError, OSError, ValueError, OverflowError) as exc:
        raise LandXMLError("Không đọc được LandXML, hãy kiểm tra tệp và số liệu") from exc


def _open(data: bytes) -> tuple[ET._Element, str, list[ET._Element]]:
    """Gốc tài liệu, đơn vị chiều dài và mọi tuyến có bình đồ."""
    parser = ET.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        huge_tree=False,
        remove_comments=True,
        remove_pis=True,
    )
    root = ET.fromstring(data, parser)
    if root.getroottree().docinfo.doctype:
        raise LandXMLError("Không cho phép DTD trong LandXML")
    if root.tag == _NS_11 + "LandXML":
        for node in root.iter(_NS_11 + "*"):
            node.tag = _NS + ET.QName(node).localname
    if root.tag != _NS + "LandXML" or root.get("version", "1.2") not in ("1.1", "1.2"):
        raise LandXMLError("Cần tài liệu LandXML 1.1 hoặc 1.2 đúng không gian tên")
    units = root.find(f"{_NS}Units/*")
    unit = units.get("linearUnit") if units is not None else None
    if unit not in _METRES:
        raise LandXMLError(f"Đơn vị chiều dài {unit or 'không ghi rõ'} chưa đọc được, cần mét hoặc feet")
    alignments = root.findall(f"{_NS}Alignments/{_NS}Alignment")
    if not alignments:
        raise LandXMLError("Thiếu Alignment trong LandXML")
    return root, unit, alignments


def _name(alignment: ET._Element, part: int) -> str:
    return (alignment.get("name") or "").strip() or f"Tuyến {part}"


def _road(alignment: ET._Element, unit: str, project: Project, warnings: list[str], file: str) -> RoadModel:
    if unit != "meter":
        _to_metres(alignment, _METRES[unit])
        warnings.append(f"Tệp dùng đơn vị {unit}, đã đổi mọi kích thước sang mét. Hãy đối chiếu vị trí trên bản đồ.")
    sta = _number(alignment.get("staStart", "0"), "staStart")
    horizontal = _horizontal(alignment, sta)
    vertical = _vertical(alignment, warnings)
    sections = [_section(f) for f in alignment.findall(f"{_NS}Feature[@code='TypicalSection']")]
    superelevation = _superelevation(alignment, horizontal, sections, warnings)
    if alignment.find(_NS + "StaEquation") is not None:
        warnings.append("Tệp có lý trình gãy (StaEquation). Hệ thống dùng lý trình liên tục từ đầu tuyến, hãy đối chiếu.")
    if len(vertical) < 2:
        warnings.append("Thiếu dữ liệu trắc dọc (Profile)")
    if not sections:
        warnings.append("Thiếu mặt cắt ngang điển hình (TypicalSection)")
    model = RoadModel(
        project=project,
        alignment=Alignment(
            start_station=sta, horizontal=horizontal, vertical=vertical, superelevation=superelevation
        ),
        typical_sections=sections,
        source=Source(file=file, format="landxml", warnings=warnings),
    )
    _check_position(model, alignment)
    return model


def read_landxml_plan(data: bytes, project: Project) -> DxfPlan:
    """Liệt kê các tuyến để người dùng chọn. `part` là thứ tự tuyến trong tệp, `layer` là tên tuyến."""
    with _guard():
        _, unit, alignments = _open(data)
    plan = DxfPlan(default_layer=len(alignments) == 1, candidates=[], warnings=[])
    if len(alignments) > _MAX_LISTED:
        plan.warnings.append(f"Có {len(alignments)} tuyến, chỉ liệt kê {_MAX_LISTED} tuyến đầu.")
    skipped = []
    for part, alignment in enumerate(alignments[:_MAX_LISTED], start=1):
        try:
            with _guard():
                model = _road(alignment, unit, project, [], "")
        except LandXMLError as exc:
            if len(alignments) == 1:
                raise
            skipped.append(f"{_name(alignment, part)} ({exc})")
            continue
        plan.candidates.append(road_candidate(model, _name(alignment, part), part))
    if skipped:
        more = f" và {len(skipped) - 5} tuyến khác" if len(skipped) > 5 else ""
        plan.warnings.append(f"Không dùng được {len(skipped)} tuyến: {'; '.join(skipped[:5])}{more}.")
    return settle_routes(plan, project)


def parse_landxml(
    source: bytes | str | Path,
    project: Project | None = None,
    *,
    crs: str | None = None,
    design_speed_kmh: int = 100,
    part: int | None = None,
    place: DxfPlacement | None = None,
) -> RoadModel:
    """Đọc bytes hoặc đường dẫn. Thông tin dự án truyền vào được ưu tiên.

    `part`: thứ tự tuyến theo `read_landxml_plan`. Bỏ trống thì lấy tuyến đầu và cảnh báo khi có nhiều tuyến.
    """
    with _guard():
        path = None if isinstance(source, bytes) else Path(source)
        root, unit, alignments = _open(path.read_bytes() if path else source)
        if part is not None and not 1 <= part <= len(alignments):
            raise LandXMLError(f"Tệp có {len(alignments)} tuyến, không có tuyến thứ {part}")
        alignment = alignments[(part or 1) - 1]
        warnings = []
        if len(alignments) > 1:
            warnings.append(
                f"Tệp có {len(alignments)} tuyến, đang dùng tuyến {_name(alignment, part)}."
                if part
                else "Có nhiều tuyến, chỉ đọc Alignment đầu tiên"
            )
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
        model = _road(alignment, unit, project, warnings, path.name if path else "landxml.xml")
    return place_road(model, place) if place else model
