"""Dựng tuyến từ bình đồ PDF đã được người dùng xác nhận.

Hình học luôn do máy chủ đọc lại từ chính tệp PDF (bộ đọc tất định), không nhận tọa độ tuyến từ trình duyệt.
Phép đặt chỉ xoay và tịnh tiến theo điểm đầu và hướng, không co giãn: hai điểm người dùng chọn mà cách nhau
khác với bản vẽ thì ghi độ chênh ra để người kiểm tra tỉ lệ, không sửa hình cho khớp.
"""

from datetime import datetime, timedelta, timezone
from itertools import pairwise
from math import atan2, degrees, dist, hypot
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator
from shapely.geometry import LineString

from app.drawing.geo import from_wgs84, in_vietnam, to_wgs84
from app.drawing.geometry import point_at, sample_stations
from app.drawing.models import Alignment, Project, RoadModel, Source, VerticalPoint
from app.drawing.parsers.pdf import (
    LOCAL_FRAME_WARNING,
    UNCONFIRMED_WARNING,
    PdfCandidate,
    PdfElement,
    PdfPlanResult,
    draft_infra,
    heading,
    read_pdf_plan,
)
from app.drawing.section_input import (
    MAX_CHANGES,
    SectionChange,
    SectionInput,
    SideWidths,
    section_text,
    sections_of,
)
from app.drawing.sketch import require_metric_crs
from app.infra.models import Provenance
from app.infra.placement import Placement, apply_placement

MAX_LENGTH_M = 50_000  # cùng giới hạn với phác thảo
MIN_PICK_DISTANCE_M = 1.0  # hai điểm gần hơn thì không xác định được hướng
STATION_TOLERANCE_M = 0.01  # sai số làm tròn lý trình cuối khi nhập tay
# Tuyến dựng lại lệch nét vẽ quá số lần dung sai khớp này thì các yếu tố không tiếp tuyến với nhau.
# Tham số hình học của bộ đọc, giả định minh họa, chưa duyệt. Không phải ngưỡng tiêu chuẩn.
MAX_REBUILD_FACTOR = 10
_VIETNAM_TIME = timezone(timedelta(hours=7))

type LonLat = tuple[
    Annotated[FiniteFloat, Field(ge=-180, le=180)], Annotated[FiniteFloat, Field(ge=-90, le=90)]
]


class ProfilePoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sta: FiniteFloat = Field(ge=0)
    elev: FiniteFloat = Field(ge=-100, le=5000)
    curve_length: FiniteFloat | None = Field(None, gt=0)


class Straightened(BaseModel):
    """Khổ giấy người dùng chọn khi nắn ảnh, theo mm. Bỏ trống là chỉ biết tỉ lệ cạnh khổ A."""

    paper_mm: tuple[Annotated[FiniteFloat, Field(ge=50, le=5000)], Annotated[FiniteFloat, Field(ge=50, le=5000)]] | None = None


class PdfConfirmation(BaseModel):
    """Lựa chọn đọc PDF, điểm đặt và thông số thiết kế do người dùng nhập. Không có trị số mặc định cho thiết kế."""

    model_config = ConfigDict(extra="forbid")

    page: int | None = Field(None, ge=1)
    scale: FiniteFloat | None = Field(None, ge=1, le=1_000_000)
    layer: str | None = Field(None, max_length=200)
    color: str | None = Field(None, pattern=r"^#?[0-9a-fA-F]{6}$")
    width: FiniteFloat | None = Field(None, ge=0, le=100)
    fit_tolerance_pt: FiniteFloat = Field(0.5, gt=0, le=20)
    trace: list[tuple[FiniteFloat, FiniteFloat]] | None = Field(None, min_length=2, max_length=20)  # điểm chạm trên hình
    straightened: Straightened | None = None  # ảnh chụp nghiêng đã được trình duyệt nắn phẳng trước khi gửi
    scale_from_points: bool = False  # tỉ lệ suy từ hai điểm trên bản đồ, không ghi trên bản vẽ
    candidate: str = Field("C1", pattern=r"^C\d{1,2}$")
    start: LonLat  # điểm đầu tuyến, kinh và vĩ độ WGS84
    toward: LonLat  # điểm chỉ hướng về cuối tuyến
    lanes: int = Field(ge=1, le=10)  # mỗi chiều
    lane_width: FiniteFloat = Field(gt=0, le=12)
    # Ba số này bằng 0 là chưa khai.
    shoulder_width: FiniteFloat = Field(0, ge=0, le=10)
    median_width: FiniteFloat = Field(0, ge=0, le=50)
    crown_pct: FiniteFloat = Field(0, ge=0, le=10)
    right: SideWidths | None = None  # bên phải khác bên trái
    one_way: bool = False  # `lanes` là tổng số làn, xe đi từ đầu tới cuối tuyến
    section_changes: list[SectionChange] = Field(default=[], max_length=MAX_CHANGES)
    profile: list[ProfilePoint] = Field(min_length=2, max_length=500)
    confirmed: Literal[True]

    @model_validator(mode="after")
    def _profile_fits(self) -> Self:
        points = self.profile
        if points[0].curve_length or points[-1].curve_length:
            raise ValueError("Đường cong đứng phải nằm giữa hai đỉnh trắc dọc, không đặt ở đầu hoặc cuối tuyến.")
        for a, b in pairwise(points):
            if b.sta <= a.sta:
                raise ValueError("Lý trình các đỉnh trắc dọc phải tăng dần.")
            if ((a.curve_length or 0) + (b.curve_length or 0)) / 2 > b.sta - a.sta + 1e-9:
                raise ValueError(f"Đường cong đứng tại lý trình {a.sta:g} và {b.sta:g} chồng lên nhau.")
        return self


class PlacedPlan(BaseModel):
    """Kết quả đặt tuyến và số liệu để người dùng tự đối chiếu tỉ lệ."""

    length_m: float
    picked_distance_m: float
    drawn_distance_m: float
    difference_m: float  # hai điểm chọn trừ bản vẽ
    difference_pct: float  # so với bản vẽ
    rotation_deg: float
    rebuild_deviation_m: float  # tuyến dựng lại lệch nét vẽ tại đầu các yếu tố, lớn nhất


def _turn(a: PdfElement, b: PdfElement) -> float:
    """Góc gãy (độ) giữa cuối yếu tố a và đầu yếu tố b trên bản vẽ."""
    end = heading(a)
    if a.type == "arc" and a.radius_pt:
        end += (1 if a.dir == "right" else -1) * degrees(a.length_pt / a.radius_pt)
    return abs((heading(b) - end + 180) % 360 - 180)


def _chord(candidate: PdfCandidate) -> tuple[float, float]:
    (x0, y0), (x1, y1) = candidate.points_pt[0], candidate.points_pt[-1]
    return x1 - x0, y1 - y0


def _profile(points: list[ProfilePoint], length: float) -> list[VerticalPoint]:
    if points[0].sta > STATION_TOLERANCE_M or abs(points[-1].sta - length) > STATION_TOLERANCE_M:
        raise ValueError(
            f"Trắc dọc phải phủ từ lý trình 0 đến cuối tuyến {length:.2f} m "
            f"(đang nhập {points[0].sta:.2f} đến {points[-1].sta:.2f} m)."
        )
    stations = [0.0, *(p.sta for p in points[1:-1]), length]
    if any(b <= a for a, b in pairwise(stations)):
        raise ValueError("Lý trình các đỉnh trắc dọc phải tăng dần.")
    return [
        VerticalPoint(
            sta=sta, elev=p.elev, curve_length=p.curve_length, curve_type="parabola" if p.curve_length else None
        )
        for sta, p in zip(stations, points, strict=True)
    ]


def build_confirmed(
    data: bytes, request: PdfConfirmation, project: Project, *, filename: str, user: str, at: datetime
) -> tuple[RoadModel, PlacedPlan, PdfPlanResult, dict[str, Provenance]]:
    """Đọc lại PDF, đặt lên bản đồ và dựng `RoadModel`. Cung tròn giữ nguyên là `Arc` với bán kính đọc được."""
    require_metric_crs(project)
    if not in_vietnam(*request.start) or not in_vietnam(*request.toward):
        raise ValueError("Điểm chọn nằm ngoài vùng hỗ trợ (khung bao Việt Nam).")
    plan = read_pdf_plan(
        data,
        page=request.page,
        scale=request.scale,
        layer=request.layer,
        color=request.color,
        width=request.width,
        fit_tolerance_pt=request.fit_tolerance_pt,
        trace=request.trace,
    )
    if plan.status != "ok":
        raise ValueError(" ".join(plan.warnings) or "Không đọc được tim tuyến từ PDF.")
    chosen = next((c for c in plan.candidates if c.id == request.candidate), None)
    if chosen is None:
        known = ", ".join(c.id for c in plan.candidates)
        raise ValueError(f"Không có ứng viên {request.candidate} trong bản vẽ (có {known}).")
    k = plan.meters_per_pt
    if k is None:
        raise ValueError("Chưa có tỉ lệ bản vẽ. Hãy nhập mẫu số tỉ lệ, ví dụ 1000 cho 1:1000.")
    draft = draft_infra(plan, project, filename=filename, candidate=chosen.id)
    if draft is None or not draft.alignments[0].alignment.horizontal:
        raise ValueError("Không dựng được bình đồ từ ứng viên đã chọn.")

    # Lấy đúng lý trình cuối của yếu tố cuối: cộng lại theo cách khác lệch ở chữ số cuối là trắc dọc hụt tuyến.
    last = draft.alignments[0].alignment.horizontal[-1]
    length = last.sta_start + last.length
    if length > MAX_LENGTH_M:
        raise ValueError(f"Tuyến dài {length:.0f} m, vượt giới hạn {MAX_LENGTH_M / 1000:g} km. Kiểm tra lại tỉ lệ.")
    dx, dy = _chord(chosen)
    drawn = hypot(dx, dy) * k
    if drawn < MIN_PICK_DISTANCE_M:
        raise ValueError("Đầu và cuối nét gần trùng nhau nên không xác định được hướng đặt.")
    q1, q2 = (from_wgs84(project.crs, p) for p in (request.start, request.toward))
    picked = dist(q1, q2)
    if picked < MIN_PICK_DISTANCE_M:
        raise ValueError("Hai điểm chọn trên bản đồ gần trùng nhau, không xác định được hướng.")
    # Nháp có gốc (0, 0) tại đầu ứng viên nên ảnh của gốc chính là điểm chọn 1.
    rotation = degrees(atan2(q2[1] - q1[1], q2[0] - q1[0]) - atan2(dy, dx))
    placement = Placement(project.crs, (rotation + 180) % 360 - 180, q1)
    alignment = apply_placement(draft, placement).alignments[0].alignment
    model = RoadModel(
        project=project,
        alignment=Alignment(
            start_station=0,
            horizontal=alignment.horizontal,
            vertical=_profile(request.profile, length),
            superelevation=[],
        ),
        typical_sections=sections_of(_section(request), request.section_changes, 0, length),
        source=Source(file=filename, format="pdf", warnings=[]),
    )

    path = [point_at(model, s) for s in sample_stations(model, max(5, length / 5000))]
    if not all(in_vietnam(*to_wgs84(project.crs, p)) for p in path):
        raise ValueError("Tuyến nằm ngoài vùng hỗ trợ, hãy kiểm tra hai điểm đặt và tỉ lệ.")
    if not LineString(path).is_simple:
        raise ValueError("Tim tuyến tự cắt. Hãy lọc lại theo lớp, màu hoặc chọn ứng viên khác.")
    origin = chosen.points_pt[0]
    station, deviation = 0.0, 0.0
    for element in chosen.elements:
        station = min(length, station + (element.length_m or 0))
        drawn_end = placement.to_world_xy(
            ((element.end_pt[0] - origin[0]) * k, (element.end_pt[1] - origin[1]) * k)
        )
        # Đoạn thẳng lấy lại gốc riêng, nên đo ngay trước điểm nối mới thấy sai số cuối cung.
        deviation = max(deviation, dist(drawn_end, point_at(model, max(0.0, station - 1e-6))))
    if deviation > MAX_REBUILD_FACTOR * (plan.fit_tolerance_pt or request.fit_tolerance_pt) * k:
        raise ValueError(
            f"Tuyến dựng lại lệch nét vẽ tới {deviation:.2f} m vì cung không tiếp tuyến với đoạn liền kề. "
            "Hãy kiểm tra nét tim tuyến, lọc lại theo lớp hoặc chọn ứng viên khác."
        )

    placed = PlacedPlan(
        length_m=length,
        picked_distance_m=picked,
        drawn_distance_m=drawn,
        difference_m=picked - drawn,
        difference_pct=(picked - drawn) / drawn * 100,
        rotation_deg=placement.rotation_deg,
        rebuild_deviation_m=deviation,
    )
    if request.scale_from_points and abs(placed.difference_pct) > 0.5:
        raise ValueError("Hai điểm trên bản đồ đã đổi sau khi tính tỉ lệ. Hãy bấm tính lại tỉ lệ từ hai điểm này.")
    if plan.unsized_image and not request.scale_from_points and abs(placed.difference_pct) > 10:
        raise ValueError(
            f"Ảnh không ghi khổ giấy thật nên tỉ lệ đã nhập không đổi ra mét được: tuyến tính ra {drawn:.0f} m giữa hai đầu, "
            f"còn hai điểm trên bản đồ cách nhau {picked:.0f} m. Hãy xóa tỉ lệ rồi bấm Tính tỉ lệ từ hai điểm này."
        )
    model.source.warnings = _warnings(plan, chosen, placed, request, user, at)
    confirmed = {
        key: value.model_copy(update={"confirmed_by": user, "confirmed_at": at})
        for key, value in draft.provenance.items()
    }
    return model, placed, plan, confirmed


def _straightened_text(flat: Straightened) -> str:
    size = (
        f"khổ {flat.paper_mm[0]:g} × {flat.paper_mm[1]:g} mm" if flat.paper_mm else "tỉ lệ cạnh khổ A, không rõ cỡ giấy"
    )
    return (
        f"Tệp hình lưu lại là ảnh chụp nghiêng đã nắn phẳng theo bốn góc và {size} do người dùng chọn, không phải ảnh "
        "gốc. Chọn sai góc hoặc khổ giấy, giấy cong hay ống kính méo thì chiều dài và bán kính sai theo."
    )


def _section(request: PdfConfirmation) -> SectionInput:
    return SectionInput(**request.model_dump(include=set(SectionInput.model_fields)))


def _warnings(
    plan: PdfPlanResult,
    chosen: PdfCandidate,
    placed: PlacedPlan,
    request: PdfConfirmation,
    user: str,
    at: datetime,
) -> list[str]:
    source = "suy từ hai điểm trên bản đồ" if request.scale_from_points else "người dùng nhập" if plan.scale_source == "parameter" else "đọc từ chữ trên bản vẽ"
    turns = [_turn(a, b) for a, b in pairwise(chosen.elements)]
    sharp = [t for t in turns if t > 1]  # chỉ để báo, không phải ngưỡng tiêu chuẩn
    reader = [w for w in plan.warnings if w not in (LOCAL_FRAME_WARNING, UNCONFIRMED_WARNING)]
    if chosen.id != plan.candidates[0].id:
        # Bộ đọc chỉ gán nhãn cho ứng viên đầu, cảnh báo về nhãn không nói về ứng viên này.
        reader = [w for w in reader if not w.startswith(("Cung ", "Khoảng giữa "))]
        reader.append(f"Chưa đối chiếu nhãn bán kính và lý trình cho ứng viên {chosen.id}.")
    read = (
        f"Tuyến dò trên hình trang {plan.page} theo {len(request.trace)} điểm người dùng chạm"
        if request.trace
        else f"Tuyến đọc từ PDF trang {plan.page}, ứng viên {chosen.id}"
    )
    compared = (
        "Tỉ lệ tính từ chính hai điểm chọn trên bản đồ nên chưa được đối chiếu độc lập: chọn lệch bao nhiêu thì chiều "
        "dài và bán kính sai theo bấy nhiêu."
        if request.scale_from_points
        else (
            f"Đối chiếu tỉ lệ: hai điểm chọn cách nhau {placed.picked_distance_m:.2f} m, đầu và cuối tuyến trên bản vẽ "
            f"cách nhau {placed.drawn_distance_m:.2f} m, chênh {placed.difference_m:+.2f} m "
            f"({placed.difference_pct:+.2f}%). Tuyến giữ đúng chiều dài bản vẽ, không co giãn theo hai điểm."
        )
    )
    joined = [
        (one, two) for one, two in pairwise(chosen.elements) if one.type == two.type == "arc" and one.dir == two.dir
    ]
    return [
        (
            f"{read}, tỉ lệ 1:{plan.scale_denominator:g} ({source}). "
            f"{user} xác nhận lúc {at.astimezone(_VIETNAM_TIME):%H:%M %d/%m/%Y} (giờ Việt Nam). Cần kỹ sư đối chiếu với hồ sơ gốc."
        ),
        compared,
        *([_straightened_text(request.straightened)] if request.straightened else []),
        (
            "Chưa có đường cong chuyển tiếp và siêu cao: PDF không cho biết, đoạn chuyển tiếp nếu có đã bị khớp "
            "thành đoạn thẳng hoặc cung tròn. Lý trình tính từ 0 tại đầu nét, không theo nhãn Km."
        ),
        (
            f"Mặt cắt do người dùng nhập: {section_text(_section(request), request.section_changes)} "
            "Mái đào 1:1 và đắp 1:1,5 là giả định minh họa."
        ),
        f"Tuyến dựng lại lệch nét vẽ tối đa {placed.rebuild_deviation_m:.2f} m tại đầu các yếu tố.",
        *(
            [
                (
                    "Có các cung cùng chiều nối liền nhau. Chỗ đổi bán kính được suy từ nét dò trên hình, "
                    "và đoạn cong chuyển tiếp cũng hiện thành các cung như vậy. Hãy đối chiếu từng bán kính với bản vẽ."
                )
            ]
            if joined and request.trace
            else []
        ),
        *(
            [f"Có {len(sharp)} điểm gãy góc giữa hai yếu tố, lớn nhất {max(sharp):.1f}°. Kiểm tra lại nét tim tuyến."]
            if sharp
            else []
        ),
        *reader,
    ]
