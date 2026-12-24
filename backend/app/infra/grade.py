"""Cấp công trình của cầu và bảng tổng hợp cho cả dự án, tính từ mô hình đã dựng."""

from datetime import date

from app.drawing.grade import GradeReport, StructureGrade, assess, road_grade, table
from app.drawing.models import RoadModel
from app.infra.bridge import BridgeBuildError, support_solids
from app.infra.models import Bridge, InfraModel


def _pier_height(infra: InfraModel, bridge: Bridge, ground: float) -> float:
    """Từ đáy bệ (hoặc chân trụ khi không có bệ) tới đỉnh xà mũ, trụ cao nhất. Cọc không tính."""
    road = infra.road_view(bridge.alignment_id)
    heights = []
    for index in range(len(bridge.piers)):
        solids = [s for s in support_solids(road, ground, bridge, "pier", index) if s.part != "pile"]
        heights.append(max(s.top for s in solids) - min(s.base for s in solids))
    return max(heights)


def bridge_grade(infra: InfraModel, bridge: Bridge, ground: float | None) -> StructureGrade:
    values: dict[str, float | None] = {"bridge_span": max((s.length for s in bridge.spans), default=None)}
    notes = [] if bridge.spans else ["Chưa khai nhịp cầu."]
    footed = all(p.foundation for p in bridge.piers)
    if bridge.piers:
        values["bridge_pier"] = None
        if ground is None:
            notes.append("Chưa có cao độ đất nền nên chưa tính được chiều cao trụ, cấp có thể cao hơn.")
        elif any(p.footprint is None for p in bridge.piers):
            notes.append("Có trụ chưa khai kích thước nên chưa tính được chiều cao trụ, cấp có thể cao hơn.")
        else:
            try:
                values["bridge_pier"] = _pier_height(infra, bridge, ground)
            except BridgeBuildError as exc:
                notes.append(f"Chưa tính được chiều cao trụ: {exc}")
            if not footed:
                notes.append("Có trụ chưa khai bệ. Chiều cao trụ tính từ đáy bệ nên cấp có thể cao hơn.")
    return assess(f"Cầu {bridge.id}", values, notes, complete=footed)


def grade_report(road: RoadModel | None, infra: InfraModel | None, ground: float | None, at: date) -> GradeReport | None:
    """None khi chưa có mô hình nào hoặc thông tư chưa có hiệu lực vào ngày tra."""
    t = table()
    if at < t.valid_from:
        return None
    items = [road_grade(road)] if road else []
    items += [bridge_grade(infra, s, ground) for s in infra.structures if isinstance(s, Bridge)] if infra else []
    found = [i for i in items if i is not None]
    return GradeReport(doc=t.doc, title=t.title, url=t.url, items=found) if found else None
