"""Bản dựng cầu cho Xưởng 3D: từng bộ phận là một lưới riêng kèm tên, thể tích và mặt đường trên cầu.

Cùng hình học với GLB, IFC và mặt cắt. Lưới gửi dạng nhị phân base64 để trình duyệt dựng thẳng, không cần
bộ đọc GLB. Tọa độ: Đông, Bắc, cao độ (m), gốc tại đầu tuyến.
"""

import base64
from math import cos, radians, sin
from typing import Literal

import numpy as np
from pydantic import BaseModel

from app.drawing.corridor import _GROUPS
from app.drawing.geo import grid_convergence
from app.drawing.geometry import elev_at, point_at, tangent_at
from app.drawing.models import RoadModel
from app.infra.bridge import BridgePiece, Ground, _section_at, _stations, barrier_range, bridge_meshes
from app.infra.models import Bridge, InfraModel
from app.infra.section import _surface

type XYZ = tuple[float, float, float]
_LIFT = 0.02  # mặt đường nâng lên mặt cầu để không nhấp nháy, chỉ khi hiển thị
_MATERIAL = {"approach": "soil", "pile": "concrete_dark", "footing": "concrete_dark", "barrier": "concrete_light"}
_AROUND = 60.0  # đoạn đường vẽ thêm ngoài cầu (m)


class Mesh(BaseModel):
    positions: str  # float32, base64
    indices: str  # uint32, base64


class StudioPiece(Mesh):
    id: str
    kind: str
    part: str
    owner: str
    index: int
    label: str
    material: str
    volume_m3: float


class StudioLayer(Mesh):
    name: Literal["mat_duong", "le", "dai_phan_cach", "vach"]


class PathPoint(BaseModel):
    sta: float
    at: XYZ
    bearing: float  # độ, theo chiều kim đồng hồ từ trục Bắc lưới


class StudioModel(BaseModel):
    id: str
    pieces: list[StudioPiece]
    layers: list[StudioLayer]
    path: list[PathPoint]  # tim mặt đường, cả đoạn ngoài cầu
    joints: list[PathPoint]  # mép các nhịp, gồm hai đầu cầu
    one_way: bool  # xe chỉ đi theo chiều lý trình tăng
    width: tuple[float, float]  # bề rộng mặt cầu trái, phải tại đầu cầu
    ground: float | None  # cao độ nền so với gốc
    origin: XYZ  # kinh độ, vĩ độ, cao độ thật của gốc
    convergence: float
    warnings: list[str]


def _pack(vertices: np.ndarray, faces: np.ndarray) -> dict[str, str]:
    return {"positions": base64.b64encode(np.asarray(vertices, "<f4").tobytes()).decode(),
            "indices": base64.b64encode(np.asarray(faces, "<u4").tobytes()).decode()}


def label(piece: BridgePiece) -> str:
    n = piece.index + 1
    if piece.kind == "barrier":
        return f"Lan can {('trái', 'phải')[piece.index]}"
    if piece.kind in ("footing", "pile"):
        return f"{'Bệ' if piece.kind == 'footing' else 'Cọc'} {'trụ' if piece.owner == 'pier' else 'mố'} {n}"
    if piece.kind == "pier":
        return f"{'Xà mũ trụ' if piece.part == 'cap' else 'Thân trụ'} {n}"
    return {"deck": "Nhịp", "abutment": "Mố", "approach": "Cầu dẫn"}[piece.kind] + f" {n}"


def piece_id(piece: BridgePiece) -> str:
    return "/".join(x for x in (piece.owner, piece.kind, str(piece.index), piece.part) if x)


def _point(road: RoadModel, sta: float, offset: np.ndarray) -> PathPoint:
    at = np.array((*point_at(road, sta), elev_at(road, sta))) - offset
    return PathPoint(sta=round(sta, 4), at=tuple(np.round(at, 4).tolist()), bearing=tangent_at(road, sta))


class _Quads:
    def __init__(self) -> None:
        self.vertices: list[np.ndarray] = []
        self.faces: list[tuple[int, int, int]] = []

    def add(self, a: np.ndarray, b: np.ndarray, c: np.ndarray, d: np.ndarray) -> None:
        n = len(self.vertices)
        self.vertices += [a, b, c, d]
        # Mặt trên quay lên trời dù dải nằm bên trái hay bên phải tim.
        up = np.cross(b - a, c - a)[2] > 0
        self.faces += [(n, n + 1, n + 2), (n, n + 2, n + 3)] if up else [(n, n + 2, n + 1), (n, n + 3, n + 2)]


def _layers(road: RoadModel, stations: list[float], offset: np.ndarray) -> list[StudioLayer]:
    """Dải mặt đường và vạch kẻ. Vạch chỉ để dễ nhìn, không phải thiết kế báo hiệu."""
    quads: dict[str, _Quads] = {}

    def bands(strips: list) -> list[tuple[str, tuple[float, float], tuple[float, float]]]:
        """Mỗi phía đủ ba dải theo thứ tự từ tim ra; dải không có thì rộng 0, để chỗ đổi mặt cắt không bị hở."""
        found = []
        for side in ("left", "right"):
            mine = [s for s in strips if s.side == side]
            at = mine[0].start if mine else (0.0, 0.0)
            for name in ("dai_phan_cach", "mat_duong", "le"):
                same = [s for s in mine if _GROUPS[s.name] == name]
                found.append((name, same[0].start, same[-1].end) if same else (name, at, at))
                at = found[-1][2]
        return found

    def cut(sta: float) -> tuple[list, list[tuple[float, float, bool]], object]:
        strips = _surface(road, sta)
        x, y = point_at(road, sta)
        b = radians(tangent_at(road, sta))

        def at(p: tuple[float, float], up: float = _LIFT) -> np.ndarray:
            return np.array((x + cos(b) * p[0], y - sin(b) * p[0], p[1] + up)) - offset

        lanes = sorted(((min(s.start[0], s.end[0]), max(s.start[0], s.end[0]), s) for s in strips if s.name == "lan_xe"),
                       key=lambda t: t[0])
        halves = any(e.name == "lan_xe" and e.side == "center" and (e.count or 1) % 2 for e in _section_at(road, sta).elements)
        marks = []
        for i, (low, high, s) in enumerate(lanes):
            left, right = (s.start, s.end) if s.start[0] < s.end[0] else (s.end, s.start)
            if i == 0 or low - lanes[i - 1][1] > 1e-6:
                marks.append((left, 0.15, False))
            if halves and abs(high) < 1e-6:
                continue  # tim đường nằm giữa một làn, không có vạch
            joined = i + 1 < len(lanes) and lanes[i + 1][0] - high <= 1e-6
            marks.append((right, 0.0 if joined else -0.15, joined))
        return bands(strips) if strips else [], marks, at

    before = None
    for i, sta in enumerate(stations):
        now = cut(sta)
        if before and len(before[0]) == len(now[0]):
            for (name, a, b), (_, c, d) in zip(before[0], now[0], strict=True):
                if a != b or c != d:
                    quads.setdefault(name, _Quads()).add(before[2](a), before[2](b), now[2](d), now[2](c))
            if len(before[1]) == len(now[1]):
                for (p, inset, dashed), (q, _, _) in zip(before[1], now[1], strict=True):
                    if dashed and i % 3 == 0:
                        continue
                    low, high = (inset, inset + 0.12 * (1 if inset > 0 else -1)) if inset else (-0.06, 0.06)
                    a, b, c, d = (at((z[0] + w, z[1]), _LIFT * 1.6) for at, z, w in
                                  ((before[2], p, low), (before[2], p, high), (now[2], q, high), (now[2], q, low)))
                    quads.setdefault("vach", _Quads()).add(a, b, c, d)
        before = now
    return [StudioLayer(name=name, **_pack(np.array(q.vertices), np.array(q.faces))) for name, q in quads.items()]


def studio_model(infra: InfraModel, bridge_id: str, ground: Ground = None, notes: list[str] | None = None) -> StudioModel:
    built = bridge_meshes(infra, bridge_id, ground=ground)
    bridge = next(s for s in infra.structures if s.id == bridge_id)
    assert isinstance(bridge, Bridge)
    road = infra.road_view(bridge.alignment_id)
    offset = np.array((*point_at(road, road.alignment.start_station), built.origin[2]))
    lines, vertical = road.alignment.horizontal, road.alignment.vertical
    low, high = barrier_range(bridge)
    low = max(low - _AROUND, road.alignment.start_station, vertical[0].sta)
    high = min(high + _AROUND, lines[-1].sta_start + lines[-1].length, vertical[-1].sta)
    covered = [s for s in _stations(road, low, high, 2.5) if any(t.sta_from <= s <= t.sta_to for t in road.typical_sections)]
    joints, at = [bridge.sta_from], bridge.sta_from
    for span in bridge.spans:
        joints.append(at := at + span.length)
    first = _surface(road, bridge.sta_from)
    return StudioModel(
        id=bridge.id,
        pieces=[
            StudioPiece(id=piece_id(p), kind=p.kind, part=p.part, owner=p.owner, index=p.index, label=label(p),
                        material=_MATERIAL.get(p.kind, "concrete"), volume_m3=round(float(p.mesh.volume), 3),
                        **_pack(p.mesh.vertices, p.mesh.faces))
            for p in built.pieces
        ],
        one_way=_section_at(road, bridge.sta_from).one_way(),
        layers=_layers(road, covered, offset),
        path=[_point(road, s, offset) for s in covered],
        joints=[_point(road, s, offset) for s in joints],
        width=(max((-p.end[0] for p in first if p.side == "left"), default=0), max((p.end[0] for p in first if p.side == "right"), default=0)),
        ground=float(ground) - built.origin[2] if isinstance(ground, (int, float)) else None,
        origin=built.origin,
        convergence=grid_convergence(infra.project.crs, built.origin[:2]),
        warnings=(notes or []) + built.warnings,
    )



