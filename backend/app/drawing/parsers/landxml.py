"""Đọc một tuyến của LandXML 1.1 hoặc 1.2, cảnh báo nằm trong RoadModel.source.warnings."""

from cmath import phase
from collections.abc import Iterator
from contextlib import contextmanager
from itertools import pairwise
from math import atan2, cos, degrees, dist, hypot, isclose, isfinite, pi, radians, sqrt, tau
from pathlib import Path

from app.drawing.geo import in_vietnam, to_wgs84
from app.drawing.geometry import advance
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
    section_warnings,
)
from app.drawing.parsers.dxf import DxfPlacement, DxfPlan, place_road, road_candidate, settle_routes
from lxml import etree as ET
from pyproj.exceptions import ProjError

_NS = "{http://www.landxml.org/schema/LandXML-1.2}"
# Hai bản này định nghĩa tuyến, đơn vị và siêu cao giống hệt nhau. Bản 1.0 khác nên chưa nhận.
_NS_11 = "{http://www.landxml.org/schema/LandXML-1.1}"
_METRES = {"meter": 1.0, "foot": 0.3048, "USSurveyFoot": 1200 / 3937}
_MAX_LISTED = 200
_SHORTFALL = 0.5  # m, trắc dọc hụt chừng này là do làm tròn
_KINK_DEG = 0.05  # hướng đầu cung lệch chưa tới mức này là do làm tròn tọa độ
_LENGTH_ATTRS = ("staStart", "length", "radius", "radiusStart", "radiusEnd", "lengthIn", "lengthOut")
_LENGTH_TEXTS = {"Start", "End", "Center", "PVI", "ParaCurve", "CircCurve", "UnsymParaCurve"}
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


def _geom(alignment: ET._Element) -> list[ET._Element]:
    geom = alignment.find(_NS + "CoordGeom")
    return [] if geom is None else [node for node in geom if node.tag != _NS + "Feature"]


def _fill_arc(node: ET._Element) -> None:
    """Lược đồ cho bỏ trống bán kính và chiều dài cung, khi đó tính từ tâm và hai đầu."""
    if node.get("radius") and node.get("length"):
        return
    if node.find(_NS + "Center") is None:
        raise LandXMLError("Curve thiếu bán kính hoặc chiều dài, và không có tâm để tính")
    center, start, end = (complex(*_point(node, name)) for name in ("Center", "Start", "End"))
    if not node.get("radius"):
        node.set("radius", repr(abs(start - center)))
    if not node.get("length"):
        if start == end or start == center:
            raise LandXMLError("Curve thiếu chiều dài, và hai đầu trùng nhau nên không tính được")
        turn = phase((end - center) / (start - center)) * (1 if node.get("rot") == "ccw" else -1)
        node.set("length", repr(turn % tau * _number(node.get("radius"), "radius", positive=True)))


def _horizontal(alignment: ET._Element, sta: float) -> list[Horizontal]:
    geom = _geom(alignment)
    if not geom or geom[0].tag != _NS + "Line":
        raise LandXMLError("Cần CoordGeom bắt đầu bằng Line để xác định điểm đầu tuyến")
    elements = []
    declared = sta  # lý trình theo số ghi trong tệp: số đã làm tròn nên không so với tổng cộng dồn
    for i, node in enumerate(geom):
        if node.get("staStart") is not None:
            written = _number(node.get("staStart"), "staStart")
            if not isclose(written, declared, abs_tol=0.02):
                raise LandXMLError("Lý trình bình đồ không liên tục")
            declared = written
        start, end = _point(node, "Start"), _point(node, "End")
        if node.tag == _NS + "Line":
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = _number(node.get("length", str(dist(start, end))), "length")
            if length < 0 or not isclose(dist(start, end), length, abs_tol=0.01):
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
            if node.tag == _NS + "Curve":
                _fill_arc(node)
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
        declared += length
    return elements


def _design_profile(alignment: ET._Element, warnings: list[str]) -> ET._Element | None:
    """Đường đỏ thiết kế. Tệp thường ghi kèm đường tự nhiên, có khi đứng trước."""
    found = [
        (node.get("state") or profile.get("state") or "", node)
        for profile in alignment.findall(_NS + "Profile")
        for node in profile.findall(_NS + "ProfAlign")
        if any(p.tag != _NS + "Feature" for p in node)
    ]
    designed = [node for state, node in found if state != "existing"]
    if found and not designed:
        warnings.append("Tệp chỉ có trắc dọc hiện trạng, không có đường đỏ thiết kế nên không dùng.")
        return None
    proposed = [node for state, node in found if state == "proposed"] or designed
    if len(proposed) > 1:
        warnings.append(
            f"Tệp có {len(proposed)} trắc dọc, đang dùng {proposed[0].get('name') or 'trắc dọc đầu tiên'}. "
            "Hãy kiểm tra đây có phải đường đỏ thiết kế không."
        )
    return proposed[0] if proposed else None


def _cover(points: list[VerticalPoint], start: float, end: float, warnings: list[str]) -> None:
    """Trắc dọc hụt vài chục cm do làm tròn thì kéo dài theo độ dốc đầu, cuối. Hụt nhiều hơn thì chỉ báo."""
    if len(points) < 2:
        return
    for i, j, limit in ((0, 1, start), (-1, -2, end)):
        tip, inner = points[i], points[j]
        short = tip.sta - limit if i == 0 else limit - tip.sta
        if short <= 0:
            continue
        if short > _SHORTFALL:
            warnings.append(
                f"Trắc dọc chỉ có từ lý trình {points[0].sta:.1f} m tới {points[-1].sta:.1f} m, "
                f"không phủ hết tuyến ({start:.1f} m tới {end:.1f} m)."
            )
            return
        slope = (tip.elev - inner.elev) / (tip.sta - inner.sta)
        points[i] = tip.model_copy(update={"sta": limit, "elev": tip.elev + slope * (limit - tip.sta)})


def _vertical(alignment: ET._Element, warnings: list[str]) -> list[VerticalPoint]:
    points = []
    node = _design_profile(alignment, warnings)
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
        length = (_number(p.get("length"), "length") or None) if curved else None
        if length and length < 0:
            raise LandXMLError("Giá trị length không hợp lệ")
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
    for a, b in pairwise(points):
        if ((a.curve_length or 0) + (b.curve_length or 0)) / 2 > b.sta - a.sta + 0.01:
            raise LandXMLError(f"Đường cong đứng tại lý trình {a.sta:g} và {b.sta:g} chồng lên nhau")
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
    for node in alignment.find(_NS + "CoordGeom").iter(_NS + "Start", _NS + "End", _NS + "Center"):
        first, second, *rest = (node.text or "").split()
        node.text = " ".join((second, first, *rest))


def _heading_in(node: ET._Element) -> float | None:
    """Hướng đầu cung (rad, từ trục Đông ngược chiều kim đồng hồ) theo tâm ghi trong tệp."""
    if node.tag != _NS + "Curve" or node.find(_NS + "Center") is None:
        return None
    arm = complex(*_point(node, "Start")) - complex(*_point(node, "Center"))
    if not isclose(abs(arm), float(node.get("radius")), rel_tol=0.01):
        return None
    return phase(arm) + (pi / 2 if node.get("rot") == "ccw" else -pi / 2)


def _settle(horizontal: list[Horizontal], geom: list[ET._Element]) -> tuple[list[Horizontal], float, float, list[str]]:
    """Đi dọc tuyến, so điểm đầu và cuối từng yếu tố với tọa độ trong tệp.

    Trả về tuyến, độ lệch lớn nhất và lý trình của nó, và các chỗ gãy. Cung không tiếp tuyến với yếu tố trước thì chèn
    một đoạn thẳng dài 0 để giữ đúng điểm đầu và hướng đầu ghi trong tệp.
    """
    out: list[Horizontal] = []
    kinks = []
    worst, where = 0.0, horizontal[0].sta_start
    position, angle = complex(*horizontal[0].start), radians(90 - horizontal[0].bearing_deg)
    for i, (element, node) in enumerate(zip(horizontal, geom, strict=True)):
        start = complex(*_point(node, "Start"))
        gap = abs(position - start)
        if gap > worst:
            worst, where = gap, element.sta_start
        heading = _heading_in(node)
        if isinstance(element, Line):
            position, angle = start, radians(90 - element.bearing_deg)
        elif heading is not None and not isinstance(horizontal[i - 1], Spiral):  # clothoid phải kề ngay cung của nó
            kink = degrees((heading - angle + pi) % tau - pi)
            if abs(kink) > _KINK_DEG:
                position, angle = start, heading
                out.append(
                    Line(
                        type="line", sta_start=element.sta_start, length=0.0,
                        start=(start.real, start.imag), bearing_deg=(90 - degrees(heading)) % 360,
                    )
                )  # fmt: skip
                kinks.append(f"{abs(kink):.1f}° tại lý trình {element.sta_start:.1f} m")
        position, angle, _ = advance(horizontal, i, position, angle, element.length)
        gap = abs(position - complex(*_point(node, "End")))
        if gap > worst:
            worst, where = gap, element.sta_start + element.length
        out.append(element)
    return out, worst, where, kinks


def _in_country(model: RoadModel) -> bool:
    try:
        return in_vietnam(*to_wgs84(model.project.crs, model.alignment.horizontal[0].start))
    except (ValueError, ProjError):
        return False


def _check_position(model: RoadModel, alignment: ET._Element) -> None:
    horizontal, gap, sta, kinks = _settle(model.alignment.horizontal, _geom(alignment))
    if gap > 1:
        # Chuẩn ghi Bắc trước, Đông sau. Vài phần mềm ghi ngược, khi đó mọi đường cong rẽ sai phía.
        # Hướng rẽ ghi sai cũng khớp khi đổi trục, nên tọa độ vốn đã nằm trong Việt Nam thì không đổi.
        placed = _in_country(model)
        _swap_axes(alignment)
        swapped = _horizontal(alignment, model.alignment.start_station)
        horizontal, other, _, kinks = _settle(swapped, _geom(alignment))
        if placed or other > 0.05:
            raise LandXMLError(
                f"Tọa độ trong tệp không khớp chiều dài và bán kính, lệch {gap:.2f} m tại lý trình {sta:.1f} m"
            )
        model.source.warnings.append("Tệp ghi tọa độ theo thứ tự Đông, Bắc, đã đọc theo thứ tự đó. Hãy đối chiếu vị trí.")
    elif gap > 0.05:
        model.source.warnings.append(
            f"Tuyến dựng lại lệch tới {gap:.2f} m so với tọa độ trong tệp, tại lý trình {sta:.1f} m."
        )
    if kinks:
        more = f" và {len(kinks) - 5} chỗ khác" if len(kinks) > 5 else ""
        model.source.warnings.append(f"Đường cong không tiếp tuyến với đoạn trước, gãy {', '.join(kinks[:5])}{more}.")
    model.alignment.horizontal = horizontal


def _check_crs(root: ET._Element, model: RoadModel) -> None:
    system = root.find(_NS + "CoordinateSystem")
    code = (system.get("epsgCode") or "").strip() if system is not None else ""
    ours = model.project.crs
    if not code.isdigit() or not ours or ours.upper() == f"EPSG:{code}":
        return
    at = model.alignment.horizontal[0].start
    try:
        (lon, lat), (lon2, lat2) = to_wgs84(ours, at), to_wgs84(f"EPSG:{code}", at)
        apart = 111_320 * hypot((lon - lon2) * cos(radians(lat)), lat - lat2)
        apart = apart if isfinite(apart) else None
    except (ValueError, ProjError):
        apart = None
    if apart is None or apart > 5:
        far = f" Hai hệ đặt tuyến cách nhau {apart / 1000:.1f} km." if apart is not None else ""
        model.source.warnings.append(
            f"Tệp ghi hệ tọa độ EPSG:{code} nhưng dự án chọn {ours}.{far} Hãy kiểm tra lại hệ tọa độ của dự án."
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
    named = {p.get("name"): p.text for p in root.iter(_NS + "CgPoint") if p.get("name") and (p.text or "").strip()}
    for node in root.iter(_NS + "Start", _NS + "End", _NS + "Center"):
        if node.get("pntRef") and not (node.text or "").strip():
            node.text = named.get(node.get("pntRef"))
    alignments = root.findall(f"{_NS}Alignments/{_NS}Alignment")
    if not alignments:
        raise LandXMLError("Thiếu Alignment trong LandXML")
    return root, unit, alignments


def _name(alignment: ET._Element, part: int) -> str:
    return (alignment.get("name") or "").strip() or f"Tuyến {part}"


def _road(root: ET._Element, alignment: ET._Element, unit: str, project: Project, warnings: list[str], file: str) -> RoadModel:
    if unit != "meter":
        _to_metres(alignment, _METRES[unit])
        warnings.append(f"Tệp dùng đơn vị {unit}, đã đổi mọi kích thước sang mét. Hãy đối chiếu vị trí trên bản đồ.")
    sta = _number(alignment.get("staStart", "0"), "staStart")
    horizontal = _horizontal(alignment, sta)
    vertical = _vertical(alignment, warnings)
    _cover(vertical, sta, horizontal[-1].sta_start + horizontal[-1].length, warnings)
    sections = [_section(f) for f in alignment.findall(f"{_NS}Feature[@code='TypicalSection']")]
    warnings += section_warnings(sections)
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
    _check_crs(root, model)
    return model


def read_landxml_plan(data: bytes, project: Project) -> DxfPlan:
    """Liệt kê các tuyến để người dùng chọn. `part` là thứ tự tuyến trong tệp, `layer` là tên tuyến."""
    with _guard():
        root, unit, alignments = _open(data)
    plan = DxfPlan(default_layer=len(alignments) == 1, candidates=[], warnings=[])
    if len(alignments) > _MAX_LISTED:
        plan.warnings.append(f"Có {len(alignments)} tuyến, chỉ liệt kê {_MAX_LISTED} tuyến đầu.")
    skipped = []
    for part, alignment in enumerate(alignments[:_MAX_LISTED], start=1):
        try:
            with _guard():
                model = _road(root, alignment, unit, project, [], "")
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
        model = _road(root, alignment, unit, project, warnings, path.name if path else "landxml.xml")
    return place_road(model, place) if place else model
