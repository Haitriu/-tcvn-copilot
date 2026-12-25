"""Mặt cắt ngang tính từ mô hình. Đáp án: tính tay trên tuyến thẳng, và cắt lưới GLB trên tuyến cong."""

import io
from itertools import pairwise
from math import cos, radians, sin

import ezdxf
import numpy as np
import pytest
from app.drawing.geometry import elev_at, point_at, tangent_at
from app.drawing.models import Superelevation
from app.drawing.samples import build_model
from app.infra.bridge import BridgeBuildError, bridge_meshes, corridor_origin
from app.infra.models import Bridge, infra_from_road
from app.infra.section import cross_section, section_dxf
from shapely import polygonize, unary_union
from shapely.geometry import LineString, Polygon
from trimesh.intersections import mesh_plane

from tests.test_infra_declare import _FORM, _SKETCH, _project, client  # noqa: F401 — fixture dùng chung

_GROUND = -20.0


def _curved() -> tuple:
    """Cầu ba nhịp trên đoạn cong có siêu cao của tuyến mẫu, trụ thứ hai nằm giữa cung."""
    road = build_model()
    arc = next(e for e in road.alignment.horizontal if e.type == "arc")
    start = round(arc.sta_start + arc.length / 2 - 60, 2)
    # Tuyến mẫu chỉ có dốc hai mái, nên thêm siêu cao đổi dần dọc cầu: trái cao, phải thấp.
    tilt = [Superelevation(sta=start - 60, left_pct=2, right_pct=-3), Superelevation(sta=start + 130, left_pct=6, right_pct=-5)]
    road = road.model_copy(update={"alignment": road.alignment.model_copy(update={"superelevation": tilt})})
    bridge = Bridge(
        id="C", alignment_id="A", sta_from=start, sta_to=start + 120,
        spans=[{"length": n, "girder_type": "I", "deck_depth": d} for n, d in ((40, 1.5), (45, 2.2), (35, 1.8))],
        piers=[{"sta": start + 40, "type": "Trụ", "footprint": (3, 9)}, {"sta": start + 85, "type": "Trụ", "footprint": (3, 9)}],
        abutments=[{"sta": start, "type": "Mố", "length": 4}, {"sta": start + 120, "type": "Mố", "length": 4}],
        approaches=[{"sta_from": start - 50, "sta_to": start, "type": "Đắp"}],
    )
    infra = infra_from_road(road)
    infra = infra.model_copy(update={"structures": [bridge.model_copy(update={"alignment_id": infra.alignments[0].id})]})
    return infra, infra.road_view(infra.alignments[0].id), infra.structures[0]


def test_section_matches_a_cut_through_the_curved_mesh() -> None:
    infra, road, bridge = _curved()
    built = bridge_meshes(infra, "C", ground=_GROUND, step=0.25)
    offset = np.array((*point_at(road, road.alignment.start_station), corridor_origin(road)[2]))
    a = bridge.sta_from
    seen = set()
    for sta in (a - 31.3, a - 1.2, a + 1.1, a + 17.7, a + 39.2, a + 41.03, a + 61.9, a + 84.1, a + 119.3):
        xy, b = point_at(road, sta), radians(tangent_at(road, sta))
        section = cross_section(road, sta, bridge, _GROUND)
        for kind in ("deck", "pier", "abutment", "approach"):
            shapes = []
            for piece in (p for p in built.pieces if p.kind == kind):
                lines = mesh_plane(piece.mesh, (sin(b), cos(b), 0), (*(np.array(xy) - offset[:2]), 0)) + offset
                flat = [LineString([(round((p[0] - xy[0]) * cos(b) - (p[1] - xy[1]) * sin(b), 6), round(p[2], 6)) for p in seg]) for seg in lines]
                shapes += list(polygonize([g for g in [unary_union([s for s in flat if s.length > 1e-9])]]).geoms) if flat else []
            expected = unary_union(shapes)
            got = unary_union([Polygon(x.outline) for x in section.bodies if x.kind == kind])
            assert got.symmetric_difference(expected).area < 0.02, (kind, sta - a)
            if not got.is_empty:
                seen.add(kind)
    assert seen == {"deck", "pier", "abutment", "approach"}


def test_straight_section_has_hand_computed_corners(client) -> None:  # noqa: F811
    path = _project(client, _SKETCH)
    assert client.post(path + "/infra/bridge", json=_FORM).status_code == 200
    # Trụ 1 tại 275 rộng 6 m dọc 2 m; mỗi bên hai làn 3,5 m, mặt đường phẳng; bản 1,6 rồi 2,0 m.
    body = client.get(path + "/cross-section", params={"sta": 274.5, "structure": "C1", "ground_m": 6}).json()
    z = body["axis_elev"]
    deck, pier = body["bodies"]
    assert np.allclose(deck["outline"], [(-7, z), (7, z), (7, z - 1.6), (-7, z - 1.6)])
    assert deck["area_m2"] == pytest.approx(14 * 1.6) and deck["label"].startswith("Nhịp 1")
    assert pier["kind"] == "pier" and [p[0] for p in pier["outline"]] == pytest.approx([-3, 3, 3, -3])
    assert pier["outline"][2][1] == 6
    assert [(s["side"], s["end"][0]) for s in body["surface"]] == [
        ("left", pytest.approx(-3.5)), ("left", pytest.approx(-7)), ("right", pytest.approx(3.5)), ("right", pytest.approx(7))]

    joint = client.get(path + "/cross-section", params={"sta": 275, "structure": "C1", "ground_m": 6}).json()
    assert joint["bodies"][0]["label"].startswith("Nhịp 2") and any("nối hai nhịp" in w for w in joint["warnings"])
    assert joint["bodies"][0]["outline"][2][1] == pytest.approx(joint["bodies"][1]["outline"][0][1])  # dầm kê đúng đỉnh trụ
    after = client.get(path + "/cross-section", params={"sta": 325, "structure": "C1", "ground_m": 6}).json()
    assert after["bodies"][0]["label"].startswith("Nhịp 2")  # nhịp dày hơn nằm trước vị trí nối
    no_ground = client.get(path + "/cross-section", params={"sta": 275, "structure": "C1"}).json()
    assert [b["kind"] for b in no_ground["bodies"]] == ["deck"] and any("Thiếu cao độ" in w for w in no_ground["warnings"])
    outside = client.get(path + "/cross-section", params={"sta": 100, "structure": "C1", "ground_m": 6}).json()
    assert outside["bodies"] == [] and outside["warnings"] == []


def test_errors_and_dxf(client) -> None:  # noqa: F811
    path = _project(client, _SKETCH)
    assert client.get(path + "/cross-section", params={"sta": 99999}).status_code == 422
    assert client.get(path + "/cross-section", params={"sta": 10, "structure": "X"}).status_code == 409
    assert client.get(path + "/cross-section", params={"sta": "nan"}).status_code == 422
    plain = client.get(path + "/cross-section", params={"sta": 10})
    assert plain.status_code == 200 and plain.json()["bodies"] == [] and len(plain.json()["surface"]) == 4
    client.post(path + "/infra/bridge", json=_FORM)
    assert client.get(path + "/cross-section", params={"sta": 10, "structure": "X"}).status_code == 404
    response = client.get(path + "/cross-section.dxf", params={"sta": 300, "structure": "C1", "ground_m": 6})
    doc = ezdxf.read(io.StringIO(response.content.decode()))
    ring = doc.modelspace().query('LWPOLYLINE[layer=="BAN-MAT-CAU"]').first
    assert doc.units == 6 and ring.closed and max(p[0] for p in ring.get_points()) == pytest.approx(7)


def test_superelevation_and_repeated_lanes_follow_the_road() -> None:
    _, road, bridge = _curved()
    sta = bridge.sta_from + 10
    section = cross_section(road, sta, bridge, _GROUND)
    left = [s for s in section.surface if s.side == "left"]
    assert left[0].start == (0, elev_at(road, sta)) and all(p.end == q.start for p, q in pairwise(left))
    assert section.bodies[0].outline[0] == pytest.approx(left[-1].end)
    assert "khoang rỗng" in section.warnings[-1]
    assert b"BAN-MAT-CAU" in section_dxf(section)


def test_missing_sizes_are_reported_not_guessed() -> None:
    _, road, bridge = _curved()
    bare = bridge.model_copy(update={
        "spans": [s.model_copy(update={"deck_depth": None}) for s in bridge.spans],
        "piers": [p.model_copy(update={"footprint": None}) for p in bridge.piers],
        "abutments": [p.model_copy(update={"length": None}) for p in bridge.abutments]})
    section = cross_section(road, bridge.sta_from + 40, bare, _GROUND)
    assert section.bodies == [] and sum("thiếu" in w for w in section.warnings) == 6
    with pytest.raises(BridgeBuildError, match="ngoài tuyến"):
        cross_section(road, -5000)
