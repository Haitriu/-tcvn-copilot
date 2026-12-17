"""Đặt công trình lên bản đồ thật bằng biến đổi cứng (xoay + tịnh tiến + nâng).

Hệ thiết kế (Đông, Bắc, mét) được đưa vào hệ chiếu mét `crs` của dự án. Không đổi tỷ lệ: hai điểm
neo mà khoảng cách thiết kế và khoảng cách thực lệch nhau quá ngưỡng thì báo lỗi thay vì co giãn
âm thầm. Phương vị tính theo độ, theo chiều kim đồng hồ từ hướng Bắc (như `tangent_at`).

Hai cách đặt:
- `from_two_anchors`: hai cặp điểm (tọa độ thiết kế ↔ kinh, vĩ độ).
- `from_snap`: khớp vào tim một đường hiện hữu, song song hoặc vuông góc (cầu vượt cắt ngang).
"""

from dataclasses import dataclass, replace
from itertools import pairwise
from math import atan2, cos, degrees, hypot, isfinite, radians, sin
from typing import Literal

import numpy as np

from app.drawing.geo import XY, from_wgs84, to_wgs84
from app.drawing.models import Line
from app.infra.models import AlignmentEntry, InfraModel

type Orientation = Literal["parallel", "perpendicular"]


class PlacementError(ValueError):
    """Dữ liệu neo mâu thuẫn hoặc không đủ để đặt công trình."""


@dataclass(frozen=True)
class Placement:
    crs: str
    rotation_deg: float  # quay ngược chiều kim đồng hồ, thiết kế → thực
    translation: XY  # mét trong `crs`, áp sau phép quay
    lift_m: float = 0.0
    residual_m: float = 0.0  # sai lệch lớn nhất còn lại tại các điểm neo

    def to_world_xy(self, point: XY) -> XY:
        c, s = cos(radians(self.rotation_deg)), sin(radians(self.rotation_deg))
        x, y = point
        return (c * x - s * y + self.translation[0], s * x + c * y + self.translation[1])

    def to_lonlat(self, point: XY) -> XY:
        return to_wgs84(self.crs, self.to_world_xy(point))

    def bearing(self, local_bearing_deg: float) -> float:
        """Phương vị thiết kế → phương vị thực."""
        return (local_bearing_deg - self.rotation_deg) % 360


def _finite(*values: float) -> None:
    if not all(isfinite(v) for v in values):
        raise PlacementError("Tọa độ, góc và độ nâng phải là số hữu hạn.")


def _with_extra(base: Placement, pivot_local: XY, rotate_deg: float, lift_m: float) -> Placement:
    """Cộng góc xoay tay quanh điểm neo chính, giữ nguyên ảnh của điểm đó."""
    pivot_world = base.to_world_xy(pivot_local)
    rotation = (base.rotation_deg + rotate_deg + 180) % 360 - 180
    c, s = cos(radians(rotation)), sin(radians(rotation))
    translation = (
        pivot_world[0] - (c * pivot_local[0] - s * pivot_local[1]),
        pivot_world[1] - (s * pivot_local[0] + c * pivot_local[1]),
    )
    return replace(base, rotation_deg=rotation, translation=translation, lift_m=lift_m)


def from_two_anchors(
    crs: str,
    local: tuple[XY, XY],
    world_lonlat: tuple[XY, XY],
    *,
    rotate_deg: float = 0.0,
    lift_m: float = 0.0,
    tolerance_m: float = 0.05,
) -> Placement:
    _finite(*(v for p in (*local, *world_lonlat) for v in p), rotate_deg, lift_m, tolerance_m)
    p1, p2 = np.array(local[0]), np.array(local[1])
    q1, q2 = (np.array(from_wgs84(crs, ll)) for ll in world_lonlat)
    d_local, d_world = float(np.linalg.norm(p2 - p1)), float(np.linalg.norm(q2 - q1))
    if d_local == 0 or d_world == 0:
        raise PlacementError("Hai điểm neo trùng nhau.")
    if abs(d_local - d_world) > tolerance_m:
        raise PlacementError(
            f"Khoảng cách hai điểm neo là {d_local:.3f} m trên bản vẽ nhưng {d_world:.3f} m ngoài thực địa. "
            "Phép đặt không đổi tỷ lệ, hãy kiểm tra lại hai điểm."
        )
    theta = atan2(q2[1] - q1[1], q2[0] - q1[0]) - atan2(p2[1] - p1[1], p2[0] - p1[0])
    c, s = cos(theta), sin(theta)
    rotation = np.array(((c, -s), (s, c)))
    # Cực tiểu bình phương: tâm hai cặp điểm trùng nhau, sai số chia đều cho hai neo.
    translation = (q1 + q2) / 2 - rotation @ ((p1 + p2) / 2)
    placement = Placement(crs, degrees(theta), (float(translation[0]), float(translation[1])), lift_m)
    errors = [hypot(*(np.array(placement.to_world_xy(tuple(p))) - q)) for p, q in ((p1, q1), (p2, q2))]
    placement = replace(placement, residual_m=max(errors))
    return _with_extra(placement, local[0], rotate_deg, lift_m)


@dataclass(frozen=True)
class Snap:
    xy: XY  # điểm gần nhất trên tim đường, mét trong `crs`
    lonlat: XY
    distance_m: float  # từ điểm chọn tới tim đường
    road_bearing_deg: float  # phương vị đoạn đường tại điểm khớp, theo chiều các đỉnh đã cho


def snap_to_road(crs: str, road_lonlat: list[XY], point_lonlat: XY) -> Snap:
    """Điểm gần nhất trên tim đường (chuỗi đoạn thẳng, tọa độ kinh, vĩ độ)."""
    if len(road_lonlat) < 2:
        raise PlacementError("Tim đường cần ít nhất hai đỉnh.")
    _finite(*(v for p in (*road_lonlat, point_lonlat) for v in p))
    road = [np.array(from_wgs84(crs, p)) for p in road_lonlat]
    target = np.array(from_wgs84(crs, point_lonlat))
    best: tuple[float, np.ndarray, np.ndarray] | None = None
    for a, b in pairwise(road):
        segment = b - a
        length2 = float(segment @ segment)
        if length2 == 0:
            continue
        t = min(1.0, max(0.0, float((target - a) @ segment) / length2))
        foot = a + t * segment
        distance = float(np.linalg.norm(target - foot))
        if best is None or distance < best[0]:
            best = (distance, foot, segment)
    if best is None:
        raise PlacementError("Tim đường không có đoạn nào có chiều dài.")
    distance, foot, segment = best
    bearing = degrees(atan2(segment[0], segment[1])) % 360
    xy = (float(foot[0]), float(foot[1]))
    return Snap(xy=xy, lonlat=to_wgs84(crs, xy), distance_m=distance, road_bearing_deg=bearing)


def from_snap(
    crs: str,
    local_point: XY,
    local_bearing_deg: float,
    snap: Snap,
    orientation: Orientation = "perpendicular",
    *,
    rotate_deg: float = 0.0,
    lift_m: float = 0.0,
) -> Placement:
    """Đặt điểm thiết kế `local_point` lên điểm khớp, tim công trình song song hoặc vuông góc với đường."""
    _finite(*local_point, local_bearing_deg, rotate_deg, lift_m)
    target = snap.road_bearing_deg + (90 if orientation == "perpendicular" else 0)
    rotation = (local_bearing_deg - target + 180) % 360 - 180
    base = Placement(crs, rotation, (0.0, 0.0), lift_m)
    moved = base.to_world_xy(local_point)
    base = replace(base, translation=(snap.xy[0] - moved[0], snap.xy[1] - moved[1]))
    return _with_extra(base, local_point, rotate_deg, lift_m)


def _place_alignment(entry: AlignmentEntry, placement: Placement) -> AlignmentEntry:
    horizontal = [
        e.model_copy(
            update={"start": placement.to_world_xy(e.start), "bearing_deg": placement.bearing(e.bearing_deg)}
        )
        if isinstance(e, Line)
        else e
        for e in entry.alignment.horizontal
    ]
    vertical = [v.model_copy(update={"elev": v.elev + placement.lift_m}) for v in entry.alignment.vertical]
    alignment = entry.alignment.model_copy(update={"horizontal": horizontal, "vertical": vertical})
    return entry.model_copy(update={"alignment": alignment})


def apply_placement(infra: InfraModel, placement: Placement) -> InfraModel:
    """Trả mô hình đã đặt, hệ tọa độ là `placement.crs`. Lý trình, bề rộng và kích thước không đổi.

    Chỉ các đoạn thẳng mang vị trí tuyệt đối; cong chuyển tiếp và cung nối tiếp theo chúng. Ràng buộc
    hình học đã ở kinh, vĩ độ nên không đổi. Mô hình gốc không bị sửa.
    """
    project = infra.project.model_copy(update={"crs": placement.crs})
    return infra.model_copy(
        update={"project": project, "alignments": [_place_alignment(a, placement) for a in infra.alignments]}
    )
