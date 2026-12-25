"""Dựng phương án sơ bộ từ tim tuyến WGS84 đã được người dùng kiểm tra."""

import itertools
from cmath import phase
from io import StringIO
from math import cos, degrees, dist, pi, radians, sin
from typing import Literal

import ezdxf
from pydantic import BaseModel, Field, FiniteFloat
from pyproj import CRS
from shapely.geometry import LineString

from app.drawing.geo import from_wgs84, in_vietnam
from app.drawing.geometry import point_at, sample_stations, tangent_at
from app.drawing.geometry.tangents import (
    CurveSpec,
    Joint,
    TangentFrame,
    arc_angle,
    rebuild,
    tangent_lengths,
)
from app.drawing.models import (
    Alignment,
    Arc,
    Project,
    RoadModel,
    Source,
    Superelevation,
    TypicalSection,
    VerticalPoint,
    Violation,
)
from app.drawing.section_input import (
    MAX_CHANGES,
    SectionChange,
    SectionInput,
    SideWidths,
    section_text,
    sections_of,
)


class ProfilePoint(BaseModel):
    """Đỉnh trắc dọc trung gian. `sta` tính bằng mét từ đầu tuyến."""

    sta: FiniteFloat
    elev: FiniteFloat = Field(ge=-100, le=5000)
    curve_length: FiniteFloat | None = Field(default=None, gt=0)


class SketchCurve(BaseModel):
    """Đường cong nằm tại đỉnh `points[point]`, chuyển tiếp hai đầu dài bằng nhau (0 là không có).

    `superelevation` là độ nghiêng (%) của cả mặt đường trong đường tròn, mép phía bụng thấp hơn. Đoạn nối từ dốc
    ngang thường trùng với chuyển tiếp; không có chuyển tiếp thì `runoff` là chiều dài đoạn nối.
    """

    point: int = Field(ge=1)
    radius: FiniteFloat = Field(gt=0, le=100_000)
    spiral: FiniteFloat = Field(default=0, ge=0, le=5000)
    superelevation: FiniteFloat | None = Field(default=None, gt=0, le=15)
    runoff: FiniteFloat | None = Field(default=None, gt=0, le=1000)


class Sketch(BaseModel):
    points: list[tuple[FiniteFloat, FiniteFloat]] = Field(min_length=2, max_length=120)
    source: Literal["map", "image"]
    lane_width: FiniteFloat = Field(gt=0, le=12)
    lanes: int = Field(ge=1, le=10)
    # Ba số này bằng 0 là chưa khai.
    shoulder_width: FiniteFloat = Field(default=0, ge=0, le=10)
    median_width: FiniteFloat = Field(default=0, ge=0, le=50)
    crown_pct: FiniteFloat = Field(default=0, ge=0, le=10)
    right: SideWidths | None = None  # bên phải khác bên trái
    one_way: bool = False  # xe đi từ điểm đầu tới điểm cuối, `lanes` là tổng số làn
    section_changes: list[SectionChange] = Field(default=[], max_length=MAX_CHANGES)
    z_start: FiniteFloat = Field(ge=-100, le=5000)
    z_end: FiniteFloat = Field(ge=-100, le=5000)
    confirmed: Literal[True]
    # Bỏ trống thì trắc dọc nối thẳng z_start với z_end.
    profile: list[ProfilePoint] = Field(default=[], max_length=100)
    # Đỉnh không có trong danh sách thì tuyến gãy góc tại đó.
    curves: list[SketchCurve] = Field(default=[], max_length=118)


def vertical_points(z_start: float, z_end: float, profile: list[ProfilePoint], length: float) -> list[VerticalPoint]:
    """Trắc dọc từ cao độ hai đầu và các đỉnh giữa, lý trình tính từ đầu tuyến."""
    points = [
        VerticalPoint(sta=0, elev=z_start),
        *(VerticalPoint(**p.model_dump()) for p in profile),
        VerticalPoint(sta=length, elev=z_end),
    ]
    for i, p in enumerate(points[1:-1], 1):
        if not 0 < p.sta < length:
            raise ValueError(
                f"Đỉnh trắc dọc {i} ở lý trình {p.sta:g} m nằm ngoài tuyến. "
                f"Lý trình phải lớn hơn 0 và nhỏ hơn chiều dài tuyến {length:.2f} m."
            )
        if p.sta <= points[i - 1].sta:
            raise ValueError(f"Lý trình đỉnh trắc dọc phải tăng dần: đỉnh {i} ở {p.sta:g} m không sau {points[i - 1].sta:g} m.")
    for i, (a, b) in enumerate(itertools.pairwise(points)):
        need = ((a.curve_length or 0) + (b.curve_length or 0)) / 2
        if need > b.sta - a.sta + 1e-6:
            pair = (
                f"đầu tuyến và đỉnh {i + 1}" if i == 0
                else f"đỉnh {i} và cuối tuyến" if i == len(points) - 2
                else f"đỉnh {i} và đỉnh {i + 1}"
            )
            raise ValueError(
                f"Đường cong đứng chồng nhau hoặc vượt đầu tuyến giữa {pair}: "
                f"cần {need:g} m nhưng chỉ có {b.sta - a.sta:.2f} m."
            )
    return points


_MIN_TURN = 1e-4  # rad; đỉnh gần như thẳng thì không có đường cong nào để dựng


def _plan(sketch: Sketch, xy: list[tuple[float, float]], template: RoadModel) -> tuple[RoadModel, int]:
    """Bình đồ nối các đỉnh, chèn đường cong đã khai. Trả thêm số đỉnh còn gãy góc."""
    given = {c.point: c for c in sketch.curves}
    if len(given) < len(sketch.curves):
        raise ValueError("Mỗi đỉnh chỉ khai một đường cong.")
    if any(i >= len(xy) - 1 for i in given):
        raise ValueError("Chỉ khai đường cong ở đỉnh giữa tuyến, không khai ở điểm đầu và điểm cuối.")
    points = [complex(*p) for p in xy]
    sizes = [abs(b - a) for a, b in itertools.pairwise(points)]
    directions = [(b - a) / size for (a, b), size in zip(itertools.pairwise(points), sizes, strict=True)]
    joints, taken = [], [0.0] * len(sizes)
    kinks = 0
    for i, (u, v) in enumerate(itertools.pairwise(directions), 1):
        turn = phase(v / u)
        curve = None
        if abs(turn) < _MIN_TURN:
            if i in given:
                raise ValueError(f"Đỉnh {i}: tuyến đi thẳng qua đây nên không có đường cong. Hãy xóa bán kính.")
        elif i not in given:
            kinks += 1
        else:
            c = given[i]
            curve = CurveSpec(c.radius, c.spiral, c.spiral, "left" if turn > 0 else "right")
            if arc_angle(curve, turn) <= 1e-6:
                raise ValueError(
                    f"Đỉnh {i}: chuyển tiếp {c.spiral:g} m quá dài, phải ngắn hơn {c.radius * abs(turn):.1f} m "
                    f"với bán kính {c.radius:g} m và góc ngoặt {degrees(abs(turn)):.1f}°."
                )
            if abs(turn) > pi * 0.95:
                raise ValueError(f"Đỉnh {i}: tuyến quay ngược lại, không dựng được một đường cong tại đây.")
            before, after = tangent_lengths(template, curve, turn)
            taken[i - 1] += before
            taken[i] += after
        joints.append(Joint(ip=points[i], deflection=turn, curve=curve))
    for i, (need, size) in enumerate(zip(taken, sizes, strict=True)):
        if need > size:
            raise ValueError(
                f"Đoạn từ điểm {i + 1} đến điểm {i + 2} dài {size:.1f} m nhưng đường cong cần {need:.1f} m. "
                "Hãy giảm bán kính hoặc chuyển tiếp."
            )
    frame = TangentFrame(points[0], points[-1], tuple(directions), tuple(joints))
    return template.model_copy(update={"alignment": template.alignment.model_copy(
        update={"horizontal": rebuild(template, frame, frame.curves)})}), kinks


def _superelevation(sketch: Sketch, model: RoadModel) -> list[Superelevation]:
    """Bảng siêu cao từ các đường cong có khai. Đoạn nối nằm một nửa trên đường thẳng nếu không có chuyển tiếp.

    Ngoài đường cong mặt đường giữ dốc ngang thường. Mỗi mép quay đều từ dốc đó tới siêu cao trong cả đoạn nối.
    """
    crown = -sketch.crown_pct if sketch.crown_pct else 0.0
    elements = model.alignment.horizontal
    arcs = [i for i, e in enumerate(elements) if isinstance(e, Arc)]
    rows: list[Superelevation] = []
    straight_from = used = 0.0  # điểm hết đường cong phía trước và phần đoạn nối của nó trên đường thẳng
    for c, i in zip(sorted(sketch.curves, key=lambda c: c.point), arcs, strict=True):
        arc, name = elements[i], f"Đỉnh {c.point}"
        end = arc.sta_start + arc.length
        curve_from, curve_to = arc.sta_start - c.spiral, end + c.spiral
        half = 0.0
        if c.superelevation is None:
            if c.runoff is not None:
                raise ValueError(f"{name}: có chiều dài đoạn nối nhưng chưa có siêu cao.")
        elif c.spiral:
            if c.runoff is not None:
                raise ValueError(f"{name}: đoạn nối siêu cao trùng với chuyển tiếp nên không nhập chiều dài riêng.")
        elif c.runoff is None:
            raise ValueError(f"{name}: đường cong không có chuyển tiếp, hãy nhập chiều dài đoạn nối siêu cao.")
        else:
            half = c.runoff / 2
            if c.runoff > arc.length:
                raise ValueError(f"{name}: đoạn nối siêu cao {c.runoff:g} m dài hơn đường cong {arc.length:.1f} m.")
        if used + half > curve_from - straight_from + 1e-6:
            raise ValueError(
                f"Đường thẳng trước đỉnh {c.point} dài {curve_from - straight_from:.1f} m "
                f"nhưng các đoạn nối siêu cao cần {used + half:g} m."
            )
        straight_from, used = curve_to, half
        if c.superelevation is not None:
            e = c.superelevation if arc.dir == "left" else -c.superelevation
            normal, full = (crown, crown), (-e, e)
            for sta, (left, right) in (
                (curve_from - half, normal), (arc.sta_start + half, full), (end - half, full), (curve_to + half, normal),
            ):
                # Hai đường cong nối liền nhau dùng chung một điểm dốc ngang thường.
                if not rows or sta > rows[-1].sta + 1e-6:
                    rows.append(Superelevation(sta=sta, left_pct=left, right_pct=right))
    length = elements[-1].sta_start + elements[-1].length
    if used > length - straight_from + 1e-6:
        raise ValueError(f"Đường thẳng cuối tuyến dài {length - straight_from:.1f} m nhưng đoạn nối siêu cao cần {used:g} m.")
    return rows


def require_metric_crs(project: Project) -> None:
    if not project.crs.startswith("EPSG:") or not project.crs[5:].isdigit():
        raise ValueError("Cần mã EPSG hợp lệ.")
    crs = CRS.from_epsg(int(project.crs[5:]))
    if not crs.is_projected or crs.axis_info[0].unit_name != "metre":
        raise ValueError("Hệ tọa độ phẳng phải dùng mét.")


def build_sketch(sketch: Sketch, project: Project) -> RoadModel:
    require_metric_crs(project)
    if not all(in_vietnam(*p) for p in sketch.points):
        raise ValueError("Tuyến nằm ngoài vùng hỗ trợ, hãy kiểm tra hai điểm định vị.")
    xy = [from_wgs84(project.crs, p) for p in sketch.points]
    if not LineString(xy).is_simple:
        raise ValueError("Tim tuyến tự cắt. Hãy tách các nhánh và kiểm tra lại.")
    total = 0.0
    for a, b in itertools.pairwise(xy):
        size = dist(a, b)
        total += size
        if size < 0.5 or total > 50000:
            raise ValueError("Mỗi đoạn phải dài ít nhất 0,5 m và toàn tuyến tối đa 50 km.")
    source = Source(file="phac-thao.json", format="sketch", warnings=[])
    empty = Alignment(start_station=0, horizontal=[], vertical=[], superelevation=[])
    model, kinks = _plan(sketch, xy, RoadModel(project=project, alignment=empty, typical_sections=[], source=source))
    last = model.alignment.horizontal[-1]
    length = last.sta_start + last.length
    superelevation = _superelevation(sketch, model)
    flat = [str(c.point) for c in sorted(sketch.curves, key=lambda c: c.point) if c.superelevation is None]
    section = SectionInput(**sketch.model_dump(include=set(SectionInput.model_fields)))
    parts = [section, *sketch.section_changes]
    unknown = [] if superelevation else ["siêu cao"]
    unknown += [name for name, width in (
        ("lề", min(s.shoulder_width for p in parts for s in p.sides(True).values())), ("dải phân cách", sketch.one_way or min(p.median_width for p in parts))) if not width]
    missing = f"{', '.join(unknown)} hoặc kết cấu cầu" if unknown else "kết cấu cầu"
    surface = f"dốc ngang {sketch.crown_pct:g} % ra hai mép".replace(".", ",") if sketch.crown_pct else "mặt đường phẳng"
    source.warnings = [
        "Phác thảo từ "
        + ("ảnh" if sketch.source == "image" else "bản đồ")
        + (
            f". Trắc dọc theo {len(sketch.profile)} đỉnh người dùng nhập"
            if sketch.profile
            else ". Cao độ nội suy thẳng"
        )
        + f", {surface}{' trừ đoạn có siêu cao' if superelevation else ''}"
        + ", mái đào 1:1 và đắp 1:1,5 giả định. Chỉ dùng minh họa.",
        (f"Tuyến còn gãy góc ở {kinks} đỉnh vì chưa có bán kính. Chưa xác định {missing}. " if kinks
         else f"Chưa xác định {missing}. ") + "Không dùng để thi công.",
    ]
    if sketch.section_changes or section.shoulder_width or section.median_width or section.crown_pct or section.one_way:
        source.warnings.append(f"Mặt cắt do người dùng nhập: {section_text(section, sketch.section_changes)}")
    if superelevation:
        source.warnings.append(
            "Siêu cao do người dùng nhập, quay quanh tim đường. Đoạn nối trùng với chuyển tiếp; không có chuyển tiếp thì "
            "một nửa nằm trên đường thẳng, một nửa trong đường cong."
            + (f" Chưa khai siêu cao ở đỉnh {', '.join(flat)}." if flat else "")
        )
    return model.model_copy(update={
        "alignment": model.alignment.model_copy(
            update={"vertical": vertical_points(sketch.z_start, sketch.z_end, sketch.profile, length), "superelevation": superelevation}),
        "typical_sections": sections_of(section, sketch.section_changes, 0, length),
        "source": source,
    })


def _lane_edges(model: RoadModel, section: TypicalSection, stations: list[float]) -> list[list[tuple[float, float]]]:
    """Mép từng làn khi hai bên khác nhau hoặc trong đoạn vuốt nối, tính tại từng lý trình."""
    edges: list[list[tuple[float, float]]] = []
    for side, sign in (("left", -1), ("right", 1)):
        rows = []
        for sta in stations:
            now = section.at(sta).elements
            at = sum(e.width for e in now if e.side == "center" and e.name != "lan_xe") / 2
            offsets = [at]
            for e in now:
                if e.side in ("center", "both", side) and e.name in ("lan_xe", "vuot_noi_lan"):
                    offsets += [at := at + width for width in e.steps()]
            (x, y), b = point_at(model, sta), radians(tangent_at(model, sta))
            rows.append([(x + sign * d * cos(b), y - sign * d * sin(b)) for d in offsets])
        median = any(e.side == "center" and e.name != "lan_xe" for e in section.elements)
        edges += [list(edge) for edge in zip(*rows, strict=True)][0 if median else 1:]
    return edges


def plan_dxf(model: RoadModel, issues: list[Violation]) -> bytes:
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.M
    space = doc.modelspace()
    last = model.alignment.horizontal[-1]
    stations = sample_stations(
        model, max(2, (last.sta_start + last.length - model.alignment.start_station) / 10000)
    )
    coords = [point_at(model, s) for s in stations]
    doc.layers.add("TIM_TUYEN", color=4)
    doc.layers.add("MEP_LAN", color=7)
    doc.layers.add("CANH_BAO", color=1)
    doc.layers.add("LY_TRINH", color=3)
    for i, issue in enumerate(issues):
        start, end = issue.sta_from, issue.sta_to
        pos = point_at(model, (start + end) / 2)
        label = (pos[0] + 10, pos[1] + 18 + (i % 6) * 4)
        attrs = {"layer": "CANH_BAO"}
        space.add_circle(pos, 5, dxfattribs=attrs)
        space.add_line(pos, label, dxfattribs=attrs)
        space.add_text(
            f"{issue.id} {issue.rule_id} [{start:.1f} - {end:.1f} m]", height=2, dxfattribs=attrs
        ).set_placement(label)
    for sta in stations[:: max(1, len(stations) // 20)]:
        x, y = point_at(model, sta)
        space.add_text(f"{sta:.1f} m", height=1.5, dxfattribs={"layer": "LY_TRINH"}).set_placement((x, y - 9))
    space.add_lwpolyline(coords, dxfattribs={"layer": "TIM_TUYEN"})
    if model.source.format == "sketch":
        for section in model.typical_sections:
            a, b = section.sta_from, section.sta_to
            line = LineString([point_at(model, s) for s in (a, *(s for s in stations if a + 1e-6 < s < b - 1e-6), b)])
            if section.tapered() or section.one_way() or any(e.side in ("left", "right") for e in section.elements):
                samples = sorted({a, b, *(s for s in stations if a < s < b), *(a + (b - a) * i / 10 for i in range(1, 10))})
                for edge in _lane_edges(model, section, samples):
                    space.add_lwpolyline(edge, dxfattribs={"layer": "MEP_LAN"})
                continue
            lane = section.elements[0]
            median = sum(e.width for e in section.elements if e.name == "dai_phan_cach") / 2
            for sign in (-1, 1):
                for i in range(0 if median else 1, (lane.count or 1) + 1):
                    offset = line.offset_curve(sign * (median + lane.width * i), join_style="mitre")
                    for part in getattr(offset, "geoms", [offset]):
                        if not part.is_empty:
                            space.add_lwpolyline(list(part.coords), dxfattribs={"layer": "MEP_LAN"})
    space.add_text("BINH DO SO BO - " + model.project.crs + " - m", height=2).set_placement(
        (coords[0][0], coords[0][1] + 25)
    )
    stream = StringIO()
    doc.write(stream)
    return stream.getvalue().encode()
