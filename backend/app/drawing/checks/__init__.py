"""Kiểm tra số liệu trong hệ tọa độ dự án."""

import logging
from collections.abc import Iterator, Sequence
from itertools import pairwise
from math import ceil
from typing import NamedTuple

from app.drawing.checks.geographic import Finding as _Finding
from app.drawing.checks.geographic import GeoContext, geo_findings, geo_gap
from app.drawing.geo import to_wgs84
from app.drawing.geometry import elev_at, grade_at, point_at
from app.drawing.models import (
    STREETS,
    SURFACES,
    Arc,
    Citation,
    Horizontal,
    Line,
    LineString,
    Measurement,
    Requirement,
    RoadModel,
    RuleMode,
    RuleOutcome,
    Spiral,
    TypicalSection,
    VerticalPoint,
    Violation,
)
from app.drawing.rules import Rule, RuleError

_log = logging.getLogger(__name__)


def _radius(model: RoadModel, limit: float) -> Iterator[_Finding]:
    for e in model.alignment.horizontal:
        if isinstance(e, Arc) and e.radius < limit:
            yield _Finding(e.sta_start, e.sta_start + e.length, e.radius, limit)


def _spiral(model: RoadModel, limits: dict[str, float]) -> Iterator[_Finding]:
    elements = model.alignment.horizontal
    minimum = limits["length_min"]
    for i, arc in enumerate(elements):
        if not isinstance(arc, Arc) or arc.radius >= limits["radius_below"]:
            continue
        missing = False
        for j in (i - 1, i + 1):
            e = elements[j] if 0 <= j < len(elements) else None
            if not isinstance(e, Spiral):
                missing = True
            elif e.length < minimum:
                yield _Finding(e.sta_start, e.sta_start + e.length, e.length, minimum)
        if missing:
            yield _Finding(arc.sta_start, arc.sta_start + arc.length, 0, minimum)


def _spiral_present(model: RoadModel, limit: float) -> Iterator[_Finding]:
    """Chỉ đòi có đường cong chuyển tiếp giữa đoạn thẳng và cung tròn, không đòi chiều dài."""
    elements = model.alignment.horizontal
    for i, arc in enumerate(elements):
        if isinstance(arc, Arc) and any(isinstance(elements[j], Line) for j in (i - 1, i + 1) if 0 <= j < len(elements)):
            yield _Finding(arc.sta_start, arc.sta_start + arc.length, 0, limit, ">")


def _neighbor(elements: list[Horizontal], i: int, step: int) -> Arc | None:
    j = i + step
    if 0 <= j < len(elements) and isinstance(elements[j], Spiral):
        j += step
    if 0 <= j < len(elements) and isinstance(elements[j], Arc):
        return elements[j]
    return None


def _tangent(model: RoadModel, limits: dict[str, float]) -> Iterator[_Finding]:
    # Đoạn thẳng dài 0 chỉ đặt lại gốc và hướng tại chỗ gãy góc, không phải đoạn chêm.
    elements = [e for e in model.alignment.horizontal if not (isinstance(e, Line) and e.length == 0)]
    for i, e in enumerate(elements):
        if isinstance(e, Line):
            a, b = _neighbor(elements, i, -1), _neighbor(elements, i, 1)
            if a and b:
                limit = limits["same_direction" if a.dir == b.dir else "opposite_direction"]
                if e.length < limit:
                    yield _Finding(e.sta_start, e.sta_start + e.length, e.length, limit)


def _superelevation(model: RoadModel, limits: dict[str, float]) -> Iterator[_Finding]:
    table = model.alignment.superelevation
    if not table:
        return
    for row in table:
        value = max(abs(row.left_pct), abs(row.right_pct))
        if value > limits["max"]:
            yield _Finding(row.sta, row.sta, value, limits["max"], "<=")
    for arc in model.alignment.horizontal:
        if not isinstance(arc, Arc) or arc.radius >= limits["for_radius"]:
            continue
        end = arc.sta_start + arc.length
        rows = [r for r in table if arc.sta_start <= r.sta <= end]
        # Hai bên dốc bằng nhau là mặt phẳng hoặc hai mái, không phải nghiêng về phía bụng đường cong.
        if not rows or any(r.left_pct == r.right_pct for r in rows):
            yield _Finding(arc.sta_start, end, 0, 0, ">")


def _grade(a: VerticalPoint, b: VerticalPoint) -> float:
    return round(100 * (b.elev - a.elev) / (b.sta - a.sta), 12)


def _grade_max(model: RoadModel, limit: float) -> Iterator[_Finding]:
    for a, b in pairwise(model.alignment.vertical):
        value = abs(_grade(a, b))
        if value > limit:
            yield _Finding(a.sta, b.sta, value, limit, "<=")


def _grade_on_curve(model: RoadModel, limits: dict) -> Iterator[_Finding]:
    """Cung bán kính nhỏ phải giảm dốc dọc lớn nhất. `reduce`: bán kính tới mức nào thì giảm bao nhiêu %."""
    points = model.alignment.vertical
    steps = sorted((float(radius), cut) for radius, cut in limits["reduce"].items())
    for arc in model.alignment.horizontal:
        cut = next((c for radius, c in steps if arc.radius <= radius), None) if isinstance(arc, Arc) else None
        if cut is None:
            continue
        start, end = max(arc.sta_start, points[0].sta), min(arc.sta_start + arc.length, points[-1].sta)
        if start >= end:
            continue
        # Trong đường cong đứng, dốc đổi đều nên chỗ dốc nhất nằm ở hai đầu cung hoặc trên đoạn dốc thẳng kề bên.
        grades = [
            grade_at(model, sta) for sta in (start, end)
            if any(p.curve_length and abs(sta - p.sta) < p.curve_length / 2 for p in points[1:-1])
        ]
        for a, b in pairwise(points):
            if max(start, a.sta + (a.curve_length or 0) / 2) < min(end, b.sta - (b.curve_length or 0) / 2):
                grades.append(_grade(a, b))
        value, limit = round(max(map(abs, grades), default=0), 9), limits["max"] - cut
        if value > limit:
            detail = f"Cung bán kính {arc.radius:g} m nên dốc dọc lớn nhất {limits['max']:g} % phải giảm {cut:g} %."
            yield _Finding(start, end, value, limit, "<=", detail)


def _grade_length(model: RoadModel, limits: dict) -> Iterator[_Finding]:
    maxima = {float(k): v for k, v in limits["max_on_steep_grade"].items()}
    for a, b in pairwise(model.alignment.vertical):
        length = b.sta - a.sta
        if length < limits["min"]:
            yield _Finding(a.sta, b.sta, length, limits["min"])
        grade = abs(_grade(a, b))
        if maxima and min(maxima) <= grade <= max(maxima):
            limit = maxima[max(k for k in maxima if k <= grade)]
            if length > limit:
                yield _Finding(a.sta, b.sta, length, limit, "<=")


def _vertical(model: RoadModel, limit: float, crest: bool) -> Iterator[_Finding]:
    points = model.alignment.vertical
    for i, p in enumerate(points[1:-1], 1):
        change = _grade(p, points[i + 1]) - _grade(points[i - 1], p)
        length = p.curve_length
        if length and change and (change < 0) == crest:
            radius = round(length * 100 / abs(change), 9)
            if radius < limit:
                yield _Finding(p.sta - length / 2, p.sta + length / 2, radius, limit)


def _crest(model: RoadModel, limit: float) -> Iterator[_Finding]:
    return _vertical(model, limit, True)


def _sag(model: RoadModel, limit: float) -> Iterator[_Finding]:
    return _vertical(model, limit, False)


def _curve_required(model: RoadModel, limit: float) -> Iterator[_Finding]:
    points = model.alignment.vertical
    for i, p in enumerate(points[1:-1], 1):
        change = round(abs(_grade(p, points[i + 1]) - _grade(points[i - 1], p)), 9)
        if not p.curve_length and change >= limit:
            yield _Finding(p.sta, p.sta, change, limit, "<", "Chỗ đổi dốc này không có đường cong đứng.")


def _curve_length(model: RoadModel, limit: float) -> Iterator[_Finding]:
    for p in model.alignment.vertical[1:-1]:
        if p.curve_length and p.curve_length < limit:
            yield _Finding(p.sta - p.curve_length / 2, p.sta + p.curve_length / 2, p.curve_length, limit)


def _section(model: RoadModel, limit: float, name: str, count: bool = False) -> Iterator[_Finding]:
    for section in model.typical_sections:
        for e in section.elements:
            value = e.count if count else e.narrowest()
            if e.name == name and value is not None and value < limit:
                yield _Finding(section.sta_from, section.sta_to, value, limit)


def _lane(model: RoadModel, limit: float) -> Iterator[_Finding]:
    return _section(model, limit, "lan_xe")


def _count(model: RoadModel, limit: float) -> Iterator[_Finding]:
    return _section(model, limit, "lan_xe", count=True)


def _shoulder(model: RoadModel, limit: float) -> Iterator[_Finding]:
    return _section(model, limit, "lan_dung_khan_cap")


def _cross_slope(model: RoadModel, limits: dict) -> Iterator[_Finding]:
    """Dốc ngang phần xe chạy ở mặt cắt thường, không xét đoạn nghiêng siêu cao."""
    allowed = limits[model.project.surface]
    for s in model.typical_sections:
        for value in sorted({abs(e.slope_pct) for e in s.elements if e.name == "lan_xe" and e.slope_pct is not None}):
            if value < allowed["min"]:
                yield _Finding(s.sta_from, s.sta_to, value, allowed["min"])
            elif value > allowed["max"]:
                yield _Finding(s.sta_from, s.sta_to, value, allowed["max"], "<=")


def _lanes_total(model: RoadModel, limits: dict[str, float]) -> Iterator[_Finding]:
    limit = limits[model.project.street]
    for s in model.typical_sections:
        total = s.lanes()
        if total is not None and total < limit:
            yield _Finding(s.sta_from, s.sta_to, total, limit, detail="Đếm cả hai chiều xe.")


def _wide(section: TypicalSection, spec: dict[str, float]) -> bool:
    """Mặt cắt đủ số làn để phải có dải phân cách giữa."""
    total = section.lanes()
    return total is not None and total >= spec["from_lanes"]


def _median_of_wide(model: RoadModel, limits: dict) -> Iterator[_Finding]:
    spec = limits[model.project.street]
    for s in model.typical_sections:
        for e in s.elements:
            if e.name == "dai_phan_cach" and _wide(s, spec) and e.narrowest() < spec["min"]:
                yield _Finding(s.sta_from, s.sta_to, e.narrowest(), spec["min"], detail=f"Đường có {s.lanes()} làn xe.")


def _median(model: RoadModel, limit: float) -> Iterator[_Finding]:
    return _section(model, limit, "dai_phan_cach")


_CHECKS = {
    "horizontal_radius_min": _radius,
    "spiral_requirement": _spiral,
    "spiral_present": _spiral_present,
    "tangent_length_min": _tangent,
    "superelevation": _superelevation,
    "grade_max": _grade_max,
    "grade_max_on_curve": _grade_on_curve,
    "grade_length": _grade_length,
    "crest_radius_min": _crest,
    "sag_radius_min": _sag,
    "vertical_curve_required": _curve_required,
    "vertical_curve_length_min": _curve_length,
    "lane_width_min": _lane,
    "lane_count_min": _count,
    "shoulder_width_min": _shoulder,
    "median_width_min": _median,
    "cross_slope_range": _cross_slope,
    "lanes_total_min": _lanes_total,
    "median_of_wide_road": _median_of_wide,
}


def _geometry(model: RoadModel, f: _Finding, wgs84: bool) -> LineString:
    last = model.alignment.horizontal[-1]
    start = max(model.alignment.start_station, f.start)
    end = min(last.sta_start + last.length, f.end)
    if end < start:
        raise ValueError("Lý trình sai phạm ngoài phạm vi bình đồ")
    if start == end:
        start = max(model.alignment.start_station, start - 0.5)
        end = min(last.sta_start + last.length, end + 0.5)
    steps = min(1000, max(1, ceil((end - start) / 5)))
    stations = [start + (end - start) * i / steps for i in range(steps)] + [end]
    if wgs84 and start < f.start == f.end < end:
        stations = sorted({*stations, f.start})
    coords = [point_at(model, s) for s in stations]
    if wgs84:
        coords = [to_wgs84(model.project.crs, xy) for xy in coords]
        profile = model.alignment.vertical
        if len(profile) >= 2 and profile[0].sta <= stations[0] and stations[-1] <= profile[-1].sta:
            coords = [(*xy, elev_at(model, s)) for xy, s in zip(coords, stations)]
    return LineString(type="LineString", coordinates=coords)


def _violation(model: RoadModel, rule: Rule, f: _Finding, index: int, wgs84: bool) -> Violation:
    unit = rule.unit or ""
    review = not rule.verified_by or rule.id.startswith("G-")
    citation = Citation(**{k: v or "" for k, v in rule.citation.model_dump().items()})
    title = "Tim tuyến nằm ngoài khung bao Việt Nam" if rule.id == "G-CRS" else rule.title
    explanation = f"{title}. {f.detail}".strip()
    if unit:
        explanation += f" Đo được {f.value:g} {unit}, yêu cầu {f.op} {f.limit:g} {unit}."
    if not wgs84:
        explanation += " Hình học theo tọa độ dự án, chưa đổi WGS84."
    if not rule.verified_by:
        explanation += " Cảnh báo ngưỡng chưa xác minh."
    return Violation(
        id=f"V-{index:03d}",
        rule_id=rule.id,
        title=title,
        severity=rule.severity,
        sta_from=f.start,
        sta_to=f.end,
        measured=Measurement(value=f.value, unit=unit),
        required=Requirement(value=f.limit, op=f.op, unit=unit),
        citation=citation,
        geometry=_geometry(model, f, wgs84),
        explanation=explanation,
        confidence="needs_review" if review else "rule",
    )


_CURVE_CHECKS = {"horizontal_radius_min", "spiral_requirement", "spiral_present", "superelevation", "grade_max_on_curve"}


def _turns(a: Line, b: Line) -> bool:
    return abs((b.bearing_deg - a.bearing_deg + 180) % 360 - 180) > 0.01


class Evaluation(NamedTuple):
    violations: list[Violation]
    outcomes: list[RuleOutcome]


_SECTION_ELEMENTS = {
    "lane_width_min": ("lan_xe", "làn xe"),
    "lane_count_min": ("lan_xe", "làn xe"),
    "shoulder_width_min": ("lan_dung_khan_cap", "lề hoặc làn dừng khẩn cấp"),
    "median_width_min": ("dai_phan_cach", "dải phân cách"),
}


_STREET_CHECKS = {"lanes_total_min", "median_of_wide_road"}


def _not_required(model: RoadModel, rule: Rule) -> str | None:
    """Đủ dữ liệu để biết quy định không áp dụng cho đường này."""
    street = model.project.street
    if rule.check != "median_of_wide_road" or street in (None, "cao_toc_do_thi"):
        return None
    spec = rule.thresholds[str(model.project.design_speed_kmh)].get(street)
    if spec is None:
        return f"Quy chuẩn chỉ nêu dải phân cách này cho đường cấp đô thị, không gồm {STREETS[street]}."
    totals = [s.lanes() for s in model.typical_sections]
    if totals and None not in totals and max(totals) < spec["from_lanes"]:
        return f"Đường có {max(totals)} làn xe, quy định này áp dụng từ {spec['from_lanes']:g} làn."
    return None


def _missing_street(model: RoadModel, rule: Rule) -> str | None:
    street, speed = model.project.street, str(model.project.design_speed_kmh)
    if street is None:
        return "Chưa khai cấp đường đô thị (trục chính, khu vực…), nên chưa biết quy chuẩn đòi hỏi gì."
    if any(s.one_way() for s in model.typical_sections):
        return "Quy chuẩn nêu số làn và dải phân cách cho đường hai chiều, luật này chưa xét đường một chiều."
    if street not in rule.thresholds[speed]:
        if rule.check == "median_of_wide_road":
            return "Quy chuẩn có mục riêng cho đường cao tốc đô thị và không ghi bề rộng dải phân cách ở đó."
        return f"Bảng 3 không ghi tốc độ {speed} km/h cho {STREETS[street]}. Hãy xem lại tốc độ thiết kế hoặc cấp đường."
    return None


def _missing_input(model: RoadModel, rule: Rule) -> str | None:
    if rule.id.startswith("V-") and len(model.alignment.vertical) < 2:
        return "Thiếu trắc dọc."
    if rule.id.startswith("X-") and not model.typical_sections:
        return "Thiếu mặt cắt ngang điển hình."
    if rule.check in _SECTION_ELEMENTS:
        # Không khai thì chưa biết có hay không, khác với khai mà hẹp hơn ngưỡng.
        name, label = _SECTION_ELEMENTS[rule.check]
        if name == "dai_phan_cach" and any(s.one_way() for s in model.typical_sections):
            return "Đường một chiều không có dải phân cách giữa hai chiều xe, luật này chưa xét trường hợp đó."
        if not any(e.name == name for s in model.typical_sections for e in s.elements):
            return f"Mặt cắt chưa khai {label}."
    lines = [e for e in model.alignment.horizontal if isinstance(e, Line) and e.length > 0]
    curved = any(isinstance(e, (Arc, Spiral)) for e in model.alignment.horizontal)
    if rule.check in _CURVE_CHECKS and not curved and any(_turns(a, b) for a, b in pairwise(lines)):
        return "Tuyến gãy góc mà chưa có đường cong, nên chưa có bán kính để kiểm."
    if rule.check in _STREET_CHECKS:
        return _missing_street(model, rule)
    if rule.check == "cross_slope_range":
        if model.project.surface is None:
            return "Chưa khai loại mặt đường, nên chưa biết dốc ngang được phép bao nhiêu."
        if model.project.surface not in rule.thresholds[str(model.project.design_speed_kmh)]:
            return f"Quy chuẩn không ghi dốc ngang cho mặt đường {SURFACES[model.project.surface]}."
    if rule.check == "superelevation" and not model.alignment.superelevation:
        return "Thiếu bảng siêu cao."
    return None


_COVER_TOL = 0.5  # m, bỏ qua sai lệch do làm tròn lý trình


def _hole(spans: list[tuple[float, float]], start: float, end: float) -> tuple[float, float] | None:
    """Khoảng đầu tiên trong [start, end] không đoạn nào phủ."""
    for a, b in [*sorted(spans), (end, end)]:
        if min(a, end) - start > _COVER_TOL:
            return start, min(a, end)
        start = max(start, b)
    return None


def _uncovered(model: RoadModel, rule: Rule) -> str | None:
    last, points = model.alignment.horizontal[-1], model.alignment.vertical
    if rule.id.startswith("V-") or (rule.id == "G-CUTFILL" and len(points) >= 2):
        what, spans = "Trắc dọc", [(points[0].sta, points[-1].sta)]
    elif rule.id.startswith("X-"):
        what, spans = "Mặt cắt ngang", [(s.sta_from, s.sta_to) for s in model.typical_sections]
    else:
        return None
    hole = _hole(spans, model.alignment.start_station, last.sta_start + last.length)
    return hole and f"{what} chưa có từ {hole[0]:.0f} đến {hole[1]:.0f} m, nên chưa kiểm được cả tuyến."


def _undeclared_stretch(model: RoadModel, rule: Rule) -> str | None:
    """Có đoạn khai, có đoạn không: phần đã khai đạt vẫn chưa nói lên cả tuyến."""
    if rule.check == "cross_slope_range":
        for s in model.typical_sections:
            lanes = [e for e in s.elements if e.name == "lan_xe"]
            if not lanes or any(e.slope_pct is None for e in lanes):
                return f"Mặt cắt từ {s.sta_from:.0f} đến {s.sta_to:.0f} m chưa khai dốc ngang phần xe chạy."
        return None
    if rule.check in _STREET_CHECKS:
        for s in model.typical_sections:
            where = f"Mặt cắt từ {s.sta_from:.0f} đến {s.sta_to:.0f} m"
            if s.lanes() is None:
                return f"{where} chưa khai số làn xe."
            if rule.check == "median_of_wide_road" and not any(e.name == "dai_phan_cach" for e in s.elements):
                spec = rule.thresholds[str(model.project.design_speed_kmh)][model.project.street]
                if _wide(s, spec):
                    return f"{where} có {s.lanes()} làn xe mà chưa khai dải phân cách. Quy chuẩn yêu cầu có, rộng ít nhất {spec['min']:g} m."
        return None
    if rule.check not in _SECTION_ELEMENTS:
        return None
    name, label = _SECTION_ELEMENTS[rule.check]
    for s in model.typical_sections:
        where = f"Mặt cắt từ {s.sta_from:.0f} đến {s.sta_to:.0f} m"
        if not any(e.name == name for e in s.elements):
            return f"{where} chưa khai {label}."
        if any(e.name == name and e.side == "center" for e in s.elements):
            continue
        for side, text in (("left", "trái"), ("right", "phải")):
            here = {e.name for e in s.elements if e.side in ("center", "both", side)}  # làn một chiều nằm giữa, thuộc cả hai bên
            if "lan_xe" in here and name not in here:
                return f"{where} chưa khai {label} ở bên {text}."
    return None


def evaluate(
    model: RoadModel,
    rules: Sequence[Rule],
    *,
    mode: RuleMode = "demo",
    geo_context: GeoContext | None = None,
) -> Evaluation:
    """Chạy luật và ghi trạng thái từng luật.

    Chế độ "verified" chỉ chạy luật đã có người xác minh, luật còn lại là thiếu dữ liệu.
    """
    speed = str(model.project.design_speed_kmh)
    findings = []
    outcomes = []
    for rule in rules:
        if any(getattr(model.project, k, None) != v for k, v in rule.applies_to.items()):
            outcomes.append(RuleOutcome(rule_id=rule.id, status="not_applicable", reason="Không thuộc loại đường."))
            continue
        if mode == "verified" and not rule.verified_by:
            outcomes.append(
                RuleOutcome(rule_id=rule.id, status="insufficient_data", reason="Luật chưa được xác minh.")
            )
            continue
        if speed not in rule.thresholds:
            _log.warning("Bỏ qua %s vì thiếu ngưỡng cho %s km/h", rule.id, speed)
            outcomes.append(
                RuleOutcome(
                    rule_id=rule.id, status="insufficient_data", reason=f"Thiếu ngưỡng cho {speed} km/h."
                )
            )
            continue
        if rule.id.startswith("G-"):
            if geo_context is None:
                _log.warning("Bỏ qua %s do chưa có dữ liệu địa lý T05/T06", rule.id)
                outcomes.append(
                    RuleOutcome(rule_id=rule.id, status="insufficient_data", reason="Thiếu dữ liệu địa lý.")
                )
                continue
            if rule.id == "G-ROW" and geo_context.row is None:
                reason = "Chưa có ranh giới mặt bằng. Hãy khoanh vùng hoặc tải lớp ranh giới."
                outcomes.append(RuleOutcome(rule_id=rule.id, status="insufficient_data", reason=reason))
                continue
            produce = lambda rule=rule: geo_findings(model, rule, geo_context)
        else:
            check = _CHECKS.get(rule.check)
            if not check:
                raise RuleError(f"Chưa hỗ trợ phép kiểm tra {rule.check}")
            if rule.thresholds[speed] is None:
                reason = f"Quy chuẩn không yêu cầu ở {speed} km/h."
                outcomes.append(RuleOutcome(rule_id=rule.id, status="not_applicable", reason=reason))
                continue
            if reason := _not_required(model, rule):
                outcomes.append(RuleOutcome(rule_id=rule.id, status="not_applicable", reason=reason))
                continue
            if reason := _missing_input(model, rule):
                outcomes.append(RuleOutcome(rule_id=rule.id, status="insufficient_data", reason=reason))
                continue
            produce = lambda rule=rule, check=check: check(model, rule.thresholds[speed])
        try:
            found = list(produce())
        except Exception as exc:  # noqa: BLE001 — một luật lỗi không được làm mất kết quả các luật khác
            _log.exception("Luật %s lỗi", rule.id)
            outcomes.append(RuleOutcome(rule_id=rule.id, status="error", reason=f"{type(exc).__name__}: {exc}"))
            continue
        if not found and (
            reason := _undeclared_stretch(model, rule)
            or _uncovered(model, rule)
            or (geo_gap(model, rule, geo_context) if geo_context and rule.id.startswith("G-") else None)
        ):
            outcomes.append(RuleOutcome(rule_id=rule.id, status="insufficient_data", reason=reason))
            continue
        findings.extend((rule, f) for f in found)
        outcomes.append(
            RuleOutcome(rule_id=rule.id, status="fail" if found else "pass", findings=len(found))
        )
    findings.sort(key=lambda item: (item[1].start, item[0].id, item[1].end))
    wgs84 = geo_context is not None
    violations = [_violation(model, r, f, i, wgs84) for i, (r, f) in enumerate(findings, 1)]
    return Evaluation(violations, outcomes)


def run_checks(
    model: RoadModel,
    rules: Sequence[Rule],
    *,
    allow_unverified: bool = False,
    geo_context: GeoContext | None = None,
) -> list[Violation]:
    if not allow_unverified and any(not r.verified_by for r in rules):
        raise RuleError("Bộ luật có ngưỡng chưa xác minh")
    return evaluate(model, rules, geo_context=geo_context).violations
