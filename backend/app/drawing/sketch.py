"""Dựng phương án sơ bộ từ tim tuyến WGS84 đã được người dùng kiểm tra."""

import itertools
from io import StringIO
from math import atan2, degrees, dist
from typing import Literal

import ezdxf
from pydantic import BaseModel, Field, FiniteFloat
from pyproj import CRS
from shapely.geometry import LineString

from app.drawing.geo import from_wgs84, in_vietnam
from app.drawing.geometry import point_at, sample_stations
from app.drawing.models import (
    Alignment,
    Line,
    Project,
    RoadModel,
    SectionElement,
    Source,
    TypicalSection,
    VerticalPoint,
    Violation,
)


class ProfilePoint(BaseModel):
    """Đỉnh trắc dọc trung gian. `sta` tính bằng mét từ đầu tuyến."""

    sta: FiniteFloat
    elev: FiniteFloat = Field(ge=-100, le=5000)
    curve_length: FiniteFloat | None = Field(default=None, gt=0)


class Sketch(BaseModel):
    points: list[tuple[FiniteFloat, FiniteFloat]] = Field(min_length=2, max_length=120)
    source: Literal["map", "image"]
    lane_width: FiniteFloat = Field(gt=0, le=12)
    lanes: int = Field(ge=1, le=10)
    z_start: FiniteFloat = Field(ge=-100, le=5000)
    z_end: FiniteFloat = Field(ge=-100, le=5000)
    confirmed: Literal[True]
    # Bỏ trống thì trắc dọc nối thẳng z_start với z_end.
    profile: list[ProfilePoint] = Field(default=[], max_length=100)


def _vertical(sketch: Sketch, length: float) -> list[VerticalPoint]:
    points = [
        VerticalPoint(sta=0, elev=sketch.z_start),
        *(VerticalPoint(**p.model_dump()) for p in sketch.profile),
        VerticalPoint(sta=length, elev=sketch.z_end),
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


def require_metric_crs(project: Project) -> None:
    if not project.crs.startswith("EPSG:") or not project.crs[5:].isdigit():
        raise ValueError("Cần mã EPSG hợp lệ.")
    crs = CRS.from_epsg(int(project.crs[5:]))
    if not crs.is_projected or crs.axis_info[0].unit_name != "metre":
        raise ValueError("Hệ tọa độ phẳng phải dùng mét.")


def flat_section(length: float, lanes: int, lane_width: float) -> TypicalSection:
    """Mặt cắt sơ bộ: chỉ có làn xe mỗi chiều, mặt phẳng; mái đào 1:1 và đắp 1:1,5 là giả định minh họa."""
    return TypicalSection(
        sta_from=0,
        sta_to=length,
        elements=[SectionElement(name="lan_xe", side="both", count=lanes, width=lane_width)],
        cut_slope="1:1",
        fill_slope="1:1.5",
    )


def build_sketch(sketch: Sketch, project: Project) -> RoadModel:
    require_metric_crs(project)
    if not all(in_vietnam(*p) for p in sketch.points):
        raise ValueError("Tuyến nằm ngoài vùng hỗ trợ, hãy kiểm tra hai điểm định vị.")
    xy = [from_wgs84(project.crs, p) for p in sketch.points]
    if not LineString(xy).is_simple:
        raise ValueError("Tim tuyến tự cắt. Hãy tách các nhánh và kiểm tra lại.")
    elements = []
    length = 0.0
    for a, b in itertools.pairwise(xy):
        size = dist(a, b)
        if size < 0.5 or length + size > 50000:
            raise ValueError("Mỗi đoạn phải dài ít nhất 0,5 m và toàn tuyến tối đa 50 km.")
        elements.append(
            Line(
                type="line",
                sta_start=length,
                length=size,
                start=a,
                bearing_deg=degrees(atan2(b[0] - a[0], b[1] - a[1])) % 360,
            )
        )
        length += size
    return RoadModel(
        project=project,
        alignment=Alignment(
            start_station=0,
            horizontal=elements,
            vertical=_vertical(sketch, length),
            superelevation=[],
        ),
        typical_sections=[flat_section(length, sketch.lanes, sketch.lane_width)],
        source=Source(
            file="phac-thao.json",
            format="sketch",
            warnings=[
                "Phác thảo từ "
                + ("ảnh" if sketch.source == "image" else "bản đồ")
                + (
                    f". Trắc dọc theo {len(sketch.profile)} đỉnh người dùng nhập"
                    if sketch.profile
                    else ". Cao độ nội suy thẳng"
                )
                + ", mặt đường phẳng, mái đào 1:1 và đắp 1:1,5 giả định. Chỉ dùng minh họa.",
                "Chưa xác định bán kính, chuyển tiếp, siêu cao, lề, dải phân cách hoặc kết cấu cầu. Không dùng để thi công.",
            ],
        ),
    )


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
        lane = model.typical_sections[0].elements[0]
        for sign in (-1, 1):
            for i in range(1, (lane.count or 1) + 1):
                offset = LineString(coords).offset_curve(sign * lane.width * i, join_style="mitre")
                for part in getattr(offset, "geoms", [offset]):
                    if not part.is_empty:
                        space.add_lwpolyline(list(part.coords), dxfattribs={"layer": "MEP_LAN"})
    space.add_text("BINH DO SO BO - " + model.project.crs + " - m", height=2).set_placement(
        (coords[0][0], coords[0][1] + 25)
    )
    stream = StringIO()
    doc.write(stream)
    return stream.getvalue().encode()
