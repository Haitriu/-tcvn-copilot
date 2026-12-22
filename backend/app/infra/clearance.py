"""Kiểm giao cắt hình học giữa bộ phận cầu và vật cản (S2-06, `va_cham_v1`).

Chỉ trả kết quả **hình học**: có giao hay không, diện tích chồng mặt bằng, độ chồng đứng,
thể tích giao và khoảng hở đứng. Không có ngưỡng tĩnh không TCVN nào ở đây; khoảng hở 2 m
là một số đo, không phải kết luận đạt hay không đạt.

Hệ trục: Đông, Bắc tính từ đầu tuyến (như GLB của bộ dựng cầu) và cao độ theo mốc của mô hình.
Cao độ GLB là tương đối với gốc, nên `bridge_parts` cộng `BridgeBuild.origin[2]` **một lần**.

Thể tích giao tính chính xác cho lưới kín: lưới được phân thành các tứ diện có dấu nối một điểm
tham chiếu với từng tam giác, mỗi tứ diện cắt với từng mảnh lồi của vật cản, rồi cộng có dấu.
"""

from __future__ import annotations

import io
import math
import time
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import shapely
import trimesh
from scipy.spatial import ConvexHull, QhullError
from shapely.geometry import Polygon, box

from app.infra.bridge import BridgeBuild

Result = Literal["intersects", "no_intersection", "insufficient_data"]

#: Dưới ngưỡng này (m³, m²) coi là chạm hoặc sai số số học, không phải giao.
VOLUME_EPS = 1e-6
AREA_EPS = 1e-6


@dataclass(frozen=True)
class Obstruction:
    """Vật cản dạng lăng trụ đứng: đa giác mặt bằng (Đông, Bắc) và khoảng cao độ.

    `z_min`/`z_max` là `None` khi chưa biết cao độ: khi đó chỉ kiểm được mặt bằng.
    """

    id: str
    footprint: Polygon
    z_min: float | None
    z_max: float | None

    def __post_init__(self) -> None:
        if not self.footprint.is_valid or self.footprint.area <= 0:
            raise ValueError(f"{self.id}: đa giác mặt bằng không hợp lệ")
        if (self.z_min is None) != (self.z_max is None):
            raise ValueError(f"{self.id}: phải có cả hai cao độ hoặc không có cao độ nào")
        if self.z_min is not None and not self.z_min < self.z_max:
            raise ValueError(f"{self.id}: z_min phải nhỏ hơn z_max")

    @classmethod
    def from_box(cls, id: str, low: list[float | None], high: list[float | None]) -> Obstruction:
        return cls(id, box(low[0], low[1], high[0], high[1]), low[2], high[2])


@dataclass(frozen=True)
class Finding:
    pair: tuple[str, str]
    geometric_result: Result
    plan_overlap_m2: float
    vertical_overlap_m: float | None
    overlap_m3: float | None
    vertical_gap_m: float | None
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "pair": list(self.pair),
            "geometric_result": self.geometric_result,
            "plan_overlap_m2": self.plan_overlap_m2,
            "vertical_overlap_m": self.vertical_overlap_m,
            "overlap_m3": self.overlap_m3,
            "vertical_gap_m": self.vertical_gap_m,
            "notes": self.notes,
        }


def bridge_parts(build: BridgeBuild, bridge_id: str) -> dict[str, trimesh.Trimesh]:
    """Lưới từng bộ phận cầu trong hệ Đông, Bắc, cao độ mốc; khóa là `<cầu>/<bộ phận>`."""
    scene = trimesh.load_scene(io.BytesIO(build.glb), file_type="glb")
    lift = np.eye(4)
    lift[2, 3] = build.origin[2]
    parts: dict[str, trimesh.Trimesh] = {}
    for node in scene.graph.nodes_geometry:
        transform, name = scene.graph[node]
        mesh = scene.geometry[name].copy()
        mesh.apply_transform(lift @ transform)
        key = f"{bridge_id}/{node}"
        parts[key] = mesh if key not in parts else trimesh.util.concatenate([parts[key], mesh])
    return parts


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 6) + 0.0


def _in_time(deadline: float) -> None:
    if time.monotonic() > deadline:
        raise ValueError("Phép kiểm giao cắt quá nặng. Hãy bớt số vật cản hoặc số đỉnh của mặt bằng rồi kiểm lại.")


def check(part_id: str, mesh: trimesh.Trimesh, obstruction: Obstruction, deadline: float = math.inf) -> Finding:
    """So một bộ phận cầu với một vật cản. Quá `deadline` (đồng hồ monotonic) thì ValueError."""
    pair = (part_id, obstruction.id)
    notes: list[str] = []
    triangles = mesh.triangles
    plan, z_range = _plan_overlap(triangles, obstruction.footprint, deadline)
    if plan <= AREA_EPS:
        return Finding(pair, "no_intersection", 0.0, None, 0.0, None)
    if obstruction.z_min is None:
        notes.append("Thiếu cao độ vật cản: chưa khẳng định có hay không có giao 3D.")
        return Finding(pair, "insufficient_data", _round(plan), None, None, None, notes)
    low, high = z_range
    overlap = max(0.0, min(high, obstruction.z_max) - max(low, obstruction.z_min))
    gap = max(0.0, low - obstruction.z_max, obstruction.z_min - high)
    if not mesh.is_volume:
        notes.append("Lưới bộ phận không kín hoặc mặt không cùng chiều: thể tích giao có thể sai, chỉ dùng độ chồng đứng.")
    volume = _overlap_volume(mesh, obstruction, deadline) if overlap > 0 else 0.0
    if volume > VOLUME_EPS:
        result: Result = "intersects"
    else:
        result = "no_intersection"
        volume = 0.0
        if overlap > 0:
            notes.append("Khoảng cao độ chồng nhau nhưng khối không giao (bộ phận nghiêng hoặc cong).")
    if result == "no_intersection" and overlap == 0:
        notes.append(
            "Khoảng hở đứng tính từ khoảng cao độ của phần bộ phận nằm trên mặt bằng vật cản; "
            "với bộ phận nghiêng, khoảng hở thật có thể lớn hơn."
        )
    return Finding(pair, result, _round(plan), _round(overlap), _round(volume), _round(gap), notes)


def check_all(parts: dict[str, trimesh.Trimesh], obstructions: list[Obstruction]) -> list[Finding]:
    """Mọi cặp bộ phận × vật cản có hộp bao mặt bằng chạm nhau."""
    findings = []
    for part_id, mesh in parts.items():
        (x0, y0, _), (x1, y1, _) = mesh.bounds
        for obstruction in obstructions:
            ox0, oy0, ox1, oy1 = obstruction.footprint.bounds
            if ox0 > x1 or ox1 < x0 or oy0 > y1 or oy1 < y0:
                continue
            findings.append(check(part_id, mesh, obstruction))
    return findings


# --- Mặt bằng ---------------------------------------------------------------------------------


def _clip_polygon(points: np.ndarray, normal: np.ndarray, offset: float) -> np.ndarray:
    """Sutherland–Hodgman: giữ phần có `normal · p <= offset`."""
    if len(points) == 0:
        return points
    out = []
    for i in range(len(points)):
        a, b = points[i], points[(i + 1) % len(points)]
        da, db = normal @ a - offset, normal @ b - offset
        if da <= 0:
            out.append(a)
        if (da < 0 < db) or (db < 0 < da):
            out.append(a + (b - a) * (da / (da - db)))
    return np.array(out) if out else np.empty((0, points.shape[1]))


def _plan_overlap(triangles: np.ndarray, footprint: Polygon, deadline: float = math.inf) -> tuple[float, tuple[float, float]]:
    """Diện tích hình chiếu lưới nằm trong đa giác và khoảng cao độ phần đó.

    Khoảng cao độ lấy từ các tam giác cắt theo từng mảnh lồi của đa giác.
    """
    candidates = triangles[_bbox_hits(triangles, footprint.bounds)]
    if len(candidates) == 0:
        return 0.0, (0.0, 0.0)
    shapes = []
    low, high = np.inf, -np.inf
    for piece in _convex_pieces(footprint):
        ring = np.asarray(piece.exterior.coords)[:-1]
        if shapely.is_ccw(piece.exterior):
            ring = ring[::-1]
        edges = [(ring[i], ring[(i + 1) % len(ring)]) for i in range(len(ring))]
        for triangle in candidates[_bbox_hits(candidates, piece.bounds)]:
            _in_time(deadline)
            clipped = triangle
            for a, b in edges:
                # Mặt phẳng đứng qua cạnh a→b, giữ phía trong (đa giác theo chiều kim đồng hồ).
                direction = b - a
                normal = np.array([-direction[1], direction[0], 0.0])
                clipped = _clip_polygon(clipped, normal, normal[:2] @ a)
                if len(clipped) < 3:
                    break
            if len(clipped) < 3:
                continue
            low, high = min(low, clipped[:, 2].min()), max(high, clipped[:, 2].max())
            flat = Polygon(clipped[:, :2])
            if flat.is_valid and flat.area > 0:
                shapes.append(flat)
    if not np.isfinite(low):
        return 0.0, (0.0, 0.0)
    area = shapely.union_all(shapes).area if shapes else 0.0
    return area, (float(low), float(high))


def _bbox_hits(triangles: np.ndarray, bounds: tuple[float, float, float, float]) -> np.ndarray:
    x0, y0, x1, y1 = bounds
    lo, hi = triangles.min(axis=1), triangles.max(axis=1)
    return (lo[:, 0] <= x1) & (hi[:, 0] >= x0) & (lo[:, 1] <= y1) & (hi[:, 1] >= y0)


def _convex_pieces(polygon: Polygon) -> list[Polygon]:
    if polygon.equals(polygon.convex_hull):
        return [polygon]
    pieces = shapely.constrained_delaunay_triangles(polygon)
    return [p for p in shapely.get_parts(pieces) if p.area > 0]


# --- Thể tích -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Convex:
    points: np.ndarray  # đỉnh
    planes: np.ndarray  # mỗi dòng (a, b, c, d): a·x + b·y + c·z + d <= 0 ở bên trong
    edges: np.ndarray  # chỉ số cặp đỉnh

    @classmethod
    def of(cls, points: np.ndarray) -> _Convex | None:
        try:
            hull = ConvexHull(points)
        except QhullError:
            return None  # phẳng: thể tích 0
        edges = set()
        for simplex in hull.simplices:
            for i in range(3):
                a, b = sorted((simplex[i], simplex[(i + 1) % 3]))
                edges.add((a, b))
        return cls(points, hull.equations, np.array(sorted(edges)))

    def inside(self, points: np.ndarray, tol: float = 1e-9) -> np.ndarray:
        return np.all(points @ self.planes[:, :3].T + self.planes[:, 3] <= tol, axis=1)


def _segment_plane_points(a: _Convex, b: _Convex) -> list[np.ndarray]:
    """Giao các cạnh của `a` với các mặt phẳng của `b`, chỉ giữ điểm nằm trong `b`."""
    found = []
    p, q = a.points[a.edges[:, 0]], a.points[a.edges[:, 1]]
    normals, offsets = b.planes[:, :3], b.planes[:, 3]
    dp = p @ normals.T + offsets
    dq = q @ normals.T + offsets
    crossing = (dp * dq) < 0
    for edge, plane in zip(*np.nonzero(crossing), strict=True):
        t = dp[edge, plane] / (dp[edge, plane] - dq[edge, plane])
        point = p[edge] + (q[edge] - p[edge]) * t
        if b.inside(point[None, :], tol=1e-7)[0]:
            found.append(point)
    return found


def _intersection_volume(a: _Convex, b: _Convex) -> float:
    candidates = [a.points[b.inside(a.points)], b.points[a.inside(b.points)]]
    extra = _segment_plane_points(a, b) + _segment_plane_points(b, a)
    if extra:
        candidates.append(np.array(extra))
    points = np.vstack([c for c in candidates if len(c)]) if any(len(c) for c in candidates) else None
    if points is None or len(points) < 4:
        return 0.0
    try:
        return float(ConvexHull(points).volume)
    except QhullError:
        return 0.0


def _prisms(obstruction: Obstruction) -> list[_Convex]:
    out = []
    for piece in _convex_pieces(obstruction.footprint):
        ring = np.asarray(piece.exterior.coords)[:-1]
        bottom = np.column_stack([ring, np.full(len(ring), obstruction.z_min)])
        top = np.column_stack([ring, np.full(len(ring), obstruction.z_max)])
        convex = _Convex.of(np.vstack([bottom, top]))
        if convex is not None:
            out.append(convex)
    return out


def _overlap_volume(mesh: trimesh.Trimesh, obstruction: Obstruction, deadline: float = math.inf) -> float:
    prisms = _prisms(obstruction)
    lows = np.array([p.points.min(axis=0) for p in prisms]).reshape(-1, 3)
    highs = np.array([p.points.max(axis=0) for p in prisms]).reshape(-1, 3)
    triangles = mesh.triangles
    x0, y0, x1, y1 = obstruction.footprint.bounds
    # Điểm tham chiếu ở tâm hộp bao lưới: tứ diện có dấu nối nó với từng tam giác.
    reference = mesh.bounds.mean(axis=0)
    total = 0.0
    for triangle in triangles:
        tetra = np.vstack([reference, triangle])
        lo, hi = tetra.min(axis=0), tetra.max(axis=0)
        if lo[0] > x1 or hi[0] < x0 or lo[1] > y1 or hi[1] < y0:
            continue
        if lo[2] > obstruction.z_max or hi[2] < obstruction.z_min:
            continue
        sign = np.sign(np.linalg.det(tetra[1:] - reference))
        if sign == 0:
            continue
        convex = _Convex.of(tetra)
        if convex is None:
            continue
        for i in np.flatnonzero(((lows <= hi) & (highs >= lo)).all(axis=1)):
            _in_time(deadline)
            prism = prisms[i]
            total += sign * _intersection_volume(convex, prism)
    return max(0.0, total)
