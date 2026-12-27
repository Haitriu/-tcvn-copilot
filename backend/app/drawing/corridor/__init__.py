"""Quét mặt cắt trong hệ trục Đông, Bắc, cao độ (m) của dự án, với gốc tại đầu tuyến."""

from dataclasses import dataclass, field
from itertools import pairwise
from math import cos, isfinite, radians, sin
from typing import TypedDict

import numpy as np
import trimesh

from app.drawing.geo import XY, HeightSource, to_wgs84
from app.drawing.geometry import elev_at, point_at, sample_stations, tangent_at
from app.drawing.models import RoadModel, TypicalSection

type XYZ = tuple[float, float, float]
_COLORS = {
    "mat_duong": (66, 72, 80, 255),
    "le": (149, 151, 152, 255),
    "dai_phan_cach": (104, 156, 82, 255),
    "taluy": (174, 122, 81, 255),
}
_GROUPS = {
    "lan_xe": "mat_duong", "lan_dung_khan_cap": "le", "dai_phan_cach": "dai_phan_cach",
    # Phần đang mở ra hoặc thu lại trong đoạn vuốt nối, chưa phải làn, lề hay dải phân cách đủ rộng.
    "vuot_noi_lan": "mat_duong", "vuot_noi_le": "le", "vuot_noi_phan_cach": "dai_phan_cach",
}
_NO_DEM = "Thiếu DEM tại mái taluy, dùng mái đắp cố định rộng 3 m."
_NO_HIT = "Có mái taluy chưa gặp mặt đất trong phạm vi 50 m."
DEM_WARNING = "DEM mẫu là DSM ~30 m (EGM2008), có thể khác hệ cao độ thiết kế, chỉ dùng cảnh báo sơ bộ."


class CutFill(TypedDict):
    sta: float
    elev: float
    dem: float | None
    delta: float | None
    left_toe: XY | None
    right_toe: XY | None


SEAM = 1e-3  # m, khoảng hở nhỏ thay cho hai mặt cắt trùng lý trình


def _start(model: RoadModel) -> float:
    """Đầu thân đường: đầu tuyến, hoặc chỗ trắc dọc bắt đầu nếu trắc dọc vào muộn."""
    if not model.alignment.vertical:
        raise ValueError("Thiếu trắc dọc")
    return max(model.alignment.start_station, model.alignment.vertical[0].sta)


def mesh_origin(model: RoadModel) -> np.ndarray:
    """Gốc theo hệ tọa độ dự án mà mọi lưới 3D của tuyến (đường, cầu, xưởng, IFC) đều trừ đi."""
    s = _start(model)
    return np.array((*point_at(model, s), elev_at(model, s)))


def corridor_origin(model: RoadModel) -> XYZ:
    s = _start(model)
    return (*to_wgs84(model.project.crs, point_at(model, s)), elev_at(model, s))


def _slope(ratio: str) -> float:
    try:
        rise, run = map(float, ratio.split(":"))
        if rise > 0 and run > 0 and isfinite(rise) and isfinite(run):
            return rise / run
    except ValueError:
        pass
    raise ValueError("Độ dốc mái taluy cần có dạng 1:m với m dương.")


@dataclass
class _Strip:
    vertices: list[XYZ] = field(default_factory=list)
    faces: list[tuple[int, int, int]] = field(default_factory=list)
    previous: int = -2

    def append(self, index: int, inner: XYZ, outer: XYZ) -> None:
        n = len(self.vertices)
        self.vertices.extend((inner, outer))
        if index == self.previous + 1:
            # Dải hẹp về 0 ở một đầu thì chỉ còn một tam giác.
            if self.vertices[n - 2] != self.vertices[n - 1]:
                self.faces.append((n - 2, n, n - 1))
            if inner != outer:
                self.faces.append((n - 1, n, n + 1))
        self.previous = index


def _bands(section: TypicalSection, side: str) -> list[tuple[str, float, float | None]]:
    """Các dải của một phía từ tim ra: nhóm, bề rộng, độ dốc riêng. Dải liền nhau cùng nhóm, cùng dốc được gộp."""
    bands: list[tuple[str, float, float | None]] = []
    for e in sorted(section.elements, key=lambda e: e.side != "center"):
        if e.side not in ("center", "both", side) or e.name not in _GROUPS:
            continue
        group, width = _GROUPS[e.name], e.width * (e.count or 1) / (2 if e.side == "center" else 1)
        if bands and (bands[-1][0], bands[-1][2]) == (group, e.slope_pct):
            bands[-1] = (group, bands[-1][1] + width, e.slope_pct)
        else:
            bands.append((group, width, e.slope_pct))
    return bands


def _taluy(
    edge: XYZ, normal: XY, section: TypicalSection, crs: str, dem: HeightSource | None, warnings: set[str]
) -> tuple[XYZ, XY | None]:
    x, y, z = edge

    def position(d: float) -> XY:
        return x + d * normal[0], y + d * normal[1]

    ground = dem(*to_wgs84(crs, (x, y))) if dem else None
    if ground is not None:
        sign = 1 if ground > z else -1
        grade = sign * _slope(section.cut_slope if sign > 0 else section.fill_slope)
        # Tìm lần đổi dấu đầu tiên, sau đó chia đôi khoảng 2 m đến độ chính xác vài mm.
        for distance in range(2, 51, 2):
            hi = float(distance)
            h = dem(*to_wgs84(crs, position(hi)))
            if h is None:
                break
            if sign * (z + grade * hi - h) < 0:
                continue
            lo = hi - 2
            while hi - lo > 0.005:
                mid = (lo + hi) / 2
                h = dem(*to_wgs84(crs, position(mid)))
                if h is None:
                    break
                if sign * (z + grade * mid - h) >= 0:
                    hi = mid
                else:
                    lo = mid
            else:
                xy = position(hi)
                return (*xy, z + grade * hi), to_wgs84(crs, xy)
            break
        else:
            warnings.add(_NO_HIT)
            return (*position(50), z + 50 * grade), None
    warnings.add(_NO_DEM)
    return (*position(3), z - 3 * _slope(section.fill_slope)), None


def _crossfall(model: RoadModel, sta: float, side: str) -> float | None:
    rows = model.alignment.superelevation
    if not rows:
        return None
    values = [r.left_pct if side == "left" else r.right_pct for r in rows]
    return float(np.interp(sta, [r.sta for r in rows], values))


def half_section(road: RoadModel, section: TypicalSection, sta: float, side: str) -> tuple[float, float]:
    """Bề rộng và độ chênh cao tại mép ngoài của một phía, theo đúng cách thân đường cộng dồn phần tử."""
    pct = _crossfall(road, sta, side)
    width = drop = 0.0
    for element in sorted(section.elements, key=lambda e: e.side != "center"):
        if element.side not in ("center", "both", side) or element.name not in _GROUPS:
            continue
        w = element.width * (element.count or 1)
        if element.side == "center":
            w /= 2
        width += w
        drop += w * (pct if pct is not None else element.slope_pct or 0) / 100
    return width, drop


def typical_at(road: RoadModel, sta: float) -> TypicalSection | None:
    """Mặt cắt với bề rộng tại `sta`. Đúng chỗ hai mặt cắt gặp nhau thì lấy mặt cắt phía sau, như thân đường 3D."""
    here = [s for s in road.typical_sections if s.sta_from <= sta <= s.sta_to]
    found = next((s for s in here if sta < s.sta_to), here[-1] if here else None)
    return found and found.at(sta)


def section_steps(road: RoadModel) -> list[float]:
    """Các lý trình mà bề rộng hoặc độ dốc nhảy bậc giữa hai mặt cắt nối nhau, không phải vuốt nối."""
    found = set()
    for before, after in pairwise(sorted(road.typical_sections, key=lambda s: s.sta_from)):
        sta = after.sta_from
        if before.sta_to != sta:
            continue
        for side in ("left", "right"):
            pairs = zip(half_section(road, before.at(sta), sta, side), half_section(road, after.at(sta), sta, side), strict=True)
            if any(abs(a - b) > 1e-6 for a, b in pairs):
                found.add(sta)
    return sorted(found)


def edges_at(road: RoadModel, sta: float) -> list[tuple[float, float]] | None:
    """Bề rộng và độ chênh cao của mép trái, mép phải; None khi không có mặt cắt ở đó."""
    section = typical_at(road, sta)
    return section and [half_section(road, section, sta, side) for side in ("left", "right")]


@dataclass
class CorridorMeshes:
    """Lưới thân đường theo nhóm, số thực 64 bit, đã trừ gốc đầu tuyến (cùng hệ trục với GLB)."""

    meshes: dict[str, trimesh.Trimesh]
    origin: XYZ
    cut_fill: list[CutFill]
    warnings: set[str]


def corridor_meshes(
    model: RoadModel,
    dem: HeightSource | None = None,
    step: float = 5,
    *,
    no_taluy: tuple[float, float] | None = None,
) -> CorridorMeshes:
    """Như `build_corridor` nhưng trả lưới thay cho GLB và không ghi cảnh báo vào mô hình.

    `no_taluy`: đoạn lý trình là cầu hoặc cầu dẫn, không có mái đất hai bên.
    """
    stations = set(sample_stations(model, step))
    start, end = _start(model), min(max(stations), model.alignment.vertical[-1].sta)
    if end <= start:
        raise ValueError("Trắc dọc nằm ngoài phạm vi bình đồ")
    if (start, end) != (min(stations), max(stations)):
        partly = f"Trắc dọc chỉ phủ từ {start:.1f} m tới {end:.1f} m, nên thân đường 3D chỉ dựng trong khoảng này."
        stations = {start, end, *(s for s in stations if start < s < end)}
    else:
        partly = ""
    stations.update(p.sta for p in model.alignment.superelevation if start < p.sta < end)
    for section in model.typical_sections:
        stations.update(s for s in (section.sta_from, section.sta_to) if start < s < end)
    # Thêm điểm ngay trước chỗ đổi mặt cắt để bề rộng nhảy bậc đúng chỗ, không vát chéo qua cả bước lưới.
    stations.update(s - SEAM for s in section_steps(model) if start < s - SEAM < end)
    if no_taluy:
        # Thêm điểm giữa để mái đất hai đầu đoạn không bị nối liền qua cầu.
        stations.update(s for s in (*no_taluy, sum(no_taluy) / 2) if start < s < end)
    crs = model.project.crs
    origin = corridor_origin(model)
    offset = mesh_origin(model)
    warnings = {DEM_WARNING} if dem else set()
    if partly:
        warnings.add(partly)
    strips: dict[tuple[str, str, int], _Strip] = {}
    used = {_GROUPS[e.name] for section in model.typical_sections for e in section.elements if e.name in _GROUPS}
    cut_fill: list[CutFill] = []

    for index, sta in enumerate(sorted(stations)):
        x, y = point_at(model, sta)
        z = elev_at(model, sta)
        bearing = radians(tangent_at(model, sta))
        ground = dem(*to_wgs84(crs, (x, y))) if dem else None
        row = CutFill(
            sta=sta,
            elev=z,
            dem=ground,
            delta=None if ground is None else z - ground,
            left_toe=None,
            right_toe=None,
        )
        cut_fill.append(row)
        section = next(
            (
                sec
                for sec in model.typical_sections
                if sec.sta_from <= sta < sec.sta_to or sta == end == sec.sta_to
            ),
            None,
        )
        if section is None:
            warnings.add("Thiếu mặt cắt tại một số lý trình, bỏ qua phần lưới tương ứng.")
            continue
        section = section.at(sta)
        for side, sign in (("left", -1), ("right", 1)):
            normal = sign * cos(bearing), -sign * sin(bearing)
            super_pct = _crossfall(model, sta, side)
            inner = (x, y, z)
            bands = _bands(section, side)
            here = {group for group, _, _ in bands}
            # Mặt cắt này không có dải mà nơi khác có: đặt dải rộng 0 để mặt đường không hở ở chỗ đổi mặt cắt.
            if "dai_phan_cach" in used - here:
                bands.insert(0, ("dai_phan_cach", 0.0, None))
            if "le" in used - here:
                bands.append(("le", 0.0, None))
            seen: dict[str, int] = {}
            for group, width, own_slope in bands:
                slope = super_pct if super_pct is not None else own_slope or 0
                outer = (
                    inner[0] + width * normal[0],
                    inner[1] + width * normal[1],
                    inner[2] + width * slope / 100,
                )
                seen[group] = seen.get(group, -1) + 1
                strip = strips.setdefault((side, group, seen[group]), _Strip())
                strip.append(index, inner, outer)
                inner = outer
            if no_taluy and no_taluy[0] < sta < no_taluy[1]:
                continue
            toe, lonlat = _taluy(inner, normal, section, crs, dem, warnings)
            strips.setdefault((side, "taluy", 0), _Strip()).append(index, inner, toe)
            if side == "left":
                row["left_toe"] = lonlat
            else:
                row["right_toe"] = lonlat

    meshes: dict[str, trimesh.Trimesh] = {}
    for name in _COLORS:
        parts = []
        for (side, group, _), strip in strips.items():
            if group != name or not strip.faces:
                continue
            faces = np.asarray(strip.faces)
            if side == "right":
                faces = faces[:, ::-1]
            parts.append(
                trimesh.Trimesh(vertices=np.asarray(strip.vertices) - offset, faces=faces, process=False)
            )
        if parts:
            meshes[name] = trimesh.util.concatenate(parts)
    if not meshes:
        raise ValueError("Thiếu mặt cắt để dựng thân đường.")
    return CorridorMeshes(meshes=meshes, origin=origin, cut_fill=cut_fill, warnings=warnings)


def build_corridor(
    model: RoadModel, dem: HeightSource | None = None, step: float = 5
) -> tuple[bytes, list[CutFill]]:
    """Gốc WGS84 + cao độ nằm trong scene.metadata['origin']. Chân taluy chỉ ghi khi gặp DEM."""
    built = corridor_meshes(model, dem, step)
    scene = trimesh.Scene()
    scene.metadata["origin"] = built.origin
    for name, mesh in built.meshes.items():
        mesh.visual.vertex_colors = _COLORS[name]
        scene.add_geometry(mesh, geom_name=name, node_name=name)
    model.source.warnings.extend(sorted(built.warnings.difference(model.source.warnings)))
    return scene.export(file_type="glb"), built.cut_fill
