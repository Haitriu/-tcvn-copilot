"""Hình dạng chi tiết của cầu: dầm hộp, dầm chữ I, trụ có xà mũ, bệ, cọc và lan can. Đáp án tính tay."""

from copy import deepcopy
from math import cos, pi, radians, sin

import numpy as np
import pytest
import trimesh
from app.drawing.geometry import point_at, tangent_at
from app.drawing.models import Project
from app.drawing.sketch import Sketch, build_sketch
from app.infra.bridge import BridgeBuildError, bridge_meshes, build_bridge, corridor_origin
from app.infra.clearance import Obstruction, bridge_parts, check
from app.infra.declare import BridgeForm, declare
from app.infra.ifc import export_ifc
from app.infra.models import BeamShape, BoxShape
from app.infra.section import cross_section, section_dxf
from app.infra.shape import SIDES, girder_rings, section_properties
from fastapi.testclient import TestClient
from shapely import polygonize, unary_union
from shapely.geometry import LineString, Polygon, box
from trimesh.intersections import mesh_plane

from tests.test_infra_declare import _CRS, _FORM, _SKETCH, _project, client  # noqa: F401 — fixture dùng chung
from tests.test_infra_section import _GROUND, _curved

BOX = {"kind": "box", "top_width": 4.4, "bottom_width": 3.6, "top_slab": 0.25, "edge_slab": 0.2, "bottom_slab": 0.22, "web": 0.4}
BEAMS = {"kind": "beams", "count": 3, "spacing": 2.2, "slab": 0.2, "top_flange": 0.8, "top_thick": 0.15, "web": 0.2,
         "bottom_flange": 0.6, "bottom_thick": 0.25}
PILES = {"rows": 2, "columns": 3, "spacing": 2.5, "diameter": 1.0, "length": 20}
DETAIL = {
    **deepcopy(_FORM),
    "pier": {"type": "Trụ hai cột", "along": 1.4, "across": 1.4, "columns": 2, "spacing": 3.6, "round": True,
             "cap": {"along": 1.8, "across": 6.4, "depth": 1.2},
             "foundation": {"along": 5, "across": 7.5, "depth": 1.5, "cover": 0.5, "piles": PILES}},
    "abutment": {"type": "Mố chữ U", "length": 4.0,
                 "foundation": {"along": 5, "across": 7.5, "depth": 1.5, "cover": 0.5, "piles": PILES}},
    "barrier": {"height": 0.8, "width": 0.4, "rail": {"height": 0.3, "diameter": 0.1, "post_spacing": 2}},
}
for _span, _shape in zip(DETAIL["spans"], (BOX, BEAMS, BOX), strict=True):
    _span["shape"] = _shape
_CIRCLE = SIDES / 2 * sin(2 * pi / SIDES) / 4  # diện tích đa giác thay hình tròn đường kính 1


def _road():  # type: ignore[no-untyped-def]
    project = Project(name="Cầu vượt", crs=_CRS, design_speed_kmh=80, terrain="dong_bang", road_class="do_thi")
    return build_sketch(Sketch.model_validate(_SKETCH), project)


def _built(form: dict = DETAIL):  # type: ignore[no-untyped-def]
    infra, build = declare(_road(), BridgeForm.model_validate(form), note="thử")
    return infra, build, bridge_meshes(infra, "C1", ground=form["ground_m"])


def test_box_area_and_inertia_match_a_hand_calculation() -> None:
    # Hộp chữ nhật thẳng để tính tay: cánh 8 x 0,2; hộp 4 x 1,8 rỗng 3 x 1,4.
    shape = BoxShape(top_width=4, bottom_width=4, top_slab=0.2, edge_slab=0.2, bottom_slab=0.2, web=0.5)
    p = section_properties(*girder_rings(shape, 4, 4, 1.8))
    slab, webs, bottom = 8 * 0.2, 2 * 0.5 * 1.4, 4 * 0.2
    area = slab + webs + bottom
    y = (slab * 0.1 + webs * 0.9 + bottom * 1.7) / area
    inertia = (8 * 0.2**3 + 1 * 1.4**3 + 4 * 0.2**3) / 12 + slab * (y - 0.1) ** 2 + webs * (y - 0.9) ** 2 + bottom * (y - 1.7) ** 2
    assert (p.area, p.centroid, p.inertia) == pytest.approx((area, y, inertia), rel=1e-9)


def test_two_cells_and_beams_area() -> None:
    two = BoxShape(top_width=4, bottom_width=4, top_slab=0.2, edge_slab=0.2, bottom_slab=0.2, web=0.5, cells=2)
    assert section_properties(*girder_rings(two, 4, 4, 1.8)).area == pytest.approx(1.6 + 0.8 + 3 * 0.5 * 1.4)
    beams = section_properties(*girder_rings(BeamShape(**BEAMS), 3.5, 3.5, 2.0))
    assert beams.area == pytest.approx(7 * 0.2 + 3 * (0.8 * 0.15 + 0.6 * 0.25 + 0.2 * (2 - 0.2 - 0.15 - 0.25)))


def test_solid_slab_is_unchanged_without_a_shape() -> None:
    p = section_properties(*girder_rings(None, 3, 4, 1.5))
    assert (p.area, p.centroid, p.inertia) == pytest.approx((10.5, 0.75, 7 * 1.5**3 / 12))


def test_every_piece_is_closed_and_has_the_calculated_volume() -> None:
    _, build, built = _built()
    assert build.warnings == []
    assert all(p.mesh.is_volume for p in built.pieces if p.kind != "barrier")
    volume = {(p.kind, p.part, p.owner, p.index): p.mesh.volume for p in built.pieces}
    # Tuyến gãy góc giữa nhịp nên hai đoạn chồng nhau một ít ở góc gãy, chênh dưới 0,2%.
    widths = 7, 7  # hai làn 3,5 m mỗi bên
    for i, (length, depth, shape) in enumerate(((30, 1.6, BoxShape(**BOX)), (50, 2.0, BeamShape(**BEAMS)), (30, 1.6, BoxShape(**BOX)))):
        assert volume["deck", "", "", i] == pytest.approx(section_properties(*girder_rings(shape, *widths, depth)).area * length, rel=2e-3)
    for owner in ("pier", "abutment"):
        for i in (0, 1):
            assert volume["footing", "", owner, i] == pytest.approx(5 * 7.5 * 1.5)
            assert volume["pile", "", owner, i] == pytest.approx(6 * _CIRCLE * 20)
    assert volume["pier", "cap", "", 0] == pytest.approx(1.8 * 6.4 * 1.2)
    assert build.parts == {"deck": 3, "pier": 2, "abutment": 2, "approach": 2, "barrier": 2, "footing": 4, "pile": 4}


def test_levels_of_a_detailed_pier() -> None:
    _, _, built = _built()
    level = {(p.kind, p.part): p.mesh.bounds[:, 2] + built.origin[2] for p in built.pieces
             if p.index == 0 and (p.kind == "pier" or p.owner == "pier")}
    assert level["footing", ""] == pytest.approx((6 - 0.5 - 1.5, 6 - 0.5))
    assert level["pile", ""] == pytest.approx((6 - 2 - 20, 6 - 2))
    assert level["pier", "stem"][0] == pytest.approx(5.5)
    assert level["pier", "stem"][1] == pytest.approx(level["pier", "cap"][0])
    assert np.ptp(level["pier", "cap"]) == pytest.approx(1.2)


def test_detail_does_not_move_the_deck_envelope() -> None:
    plain = deepcopy(DETAIL)
    for span in plain["spans"]:
        del span["shape"]
    a, b = ([p.mesh.bounds for p in _built(f)[2].pieces if p.kind == "deck"] for f in (DETAIL, plain))
    assert np.allclose(a, b, atol=1e-9)


def test_detailed_section_matches_a_cut_through_the_curved_mesh() -> None:
    infra, road, bridge = _curved()
    for span, shape in zip(bridge.spans, (BoxShape(**BOX), BeamShape(**BEAMS), BoxShape(**BOX, cells=2)), strict=True):
        span.shape = shape
    form = BridgeForm.model_validate(DETAIL)
    for pier in bridge.piers:
        pier.footprint, pier.columns, pier.spacing, pier.cap = (1.4, 1.6), 2, 3.6, form.pier.cap
        pier.foundation = form.pier.foundation
    for abutment in bridge.abutments:
        abutment.foundation = form.abutment.foundation
    bridge.barrier = form.barrier.model_copy(update={"rail": None})
    built = bridge_meshes(infra, "C", ground=_GROUND, step=0.25)
    offset = np.array((*point_at(road, road.alignment.start_station), corridor_origin(road)[2]))
    a, seen, hollow = bridge.sta_from, set(), 0
    for sta in (a - 31.3, a - 1.2, a + 1.1, a + 17.7, a + 39.2, a + 41.03, a + 61.9, a + 84.1, a + 119.3):
        xy, b = point_at(road, sta), radians(tangent_at(road, sta))
        section = cross_section(road, sta, bridge, _GROUND)
        for kind in ("deck", "pier", "abutment", "approach", "barrier", "footing", "pile"):
            shapes = []
            for piece in (p for p in built.pieces if p.kind == kind):
                lines = mesh_plane(piece.mesh, (sin(b), cos(b), 0), (*(np.array(xy) - offset[:2]), 0)) + offset
                flat = [LineString([(round((p[0] - xy[0]) * cos(b) - (p[1] - xy[1]) * sin(b), 6), round(p[2], 6)) for p in seg])
                        for seg in lines]
                flat = [s for s in flat if s.length > 1e-9 and abs(s.centroid.x) < 60]
                shapes += [g for g in polygonize([unary_union(flat)]).geoms] if flat else []
            # Khoang rỗng cũng thành một mặt khi ghép cạnh, nên bỏ mặt nằm trong lỗ của mặt khác.
            voids = [Polygon(h) for s in shapes for h in s.interiors]
            expected = unary_union([s for s in shapes if not any(v.contains(s.representative_point()) for v in voids)])
            got = unary_union([Polygon(x.outline, x.holes) for x in section.bodies if x.kind == kind])
            assert got.symmetric_difference(expected).area < 0.03, (kind, sta - a)
            hollow += sum(len(x.holes) for x in section.bodies)
            if not got.is_empty:
                seen.add(kind)
        assert all(x.area_m2 == pytest.approx(Polygon(x.outline, x.holes).area) for x in section.bodies)
    assert seen == {"deck", "pier", "abutment", "approach", "barrier", "footing", "pile"} and hollow
    assert section_dxf(section).startswith(b"  0\nSECTION")


def _change(path: str, value: object) -> dict:
    form = deepcopy(DETAIL)
    *keys, last = path.split(".")
    at = form
    for key in keys:
        at = at[int(key) if key.isdigit() else key]
    at[last] = value
    return form


@pytest.mark.parametrize(("path", "value", "message"), [
    ("spans.0.shape.top_width", 14.0, "phải nhỏ hơn mặt cầu"),
    ("spans.0.shape.bottom_width", 4.5, "không rộng hơn"),
    ("spans.0.shape.edge_slab", 0.3, "không dày hơn"),
    ("spans.0.shape.web", 1.9, "không còn khoang rỗng"),
    ("spans.0.shape.bottom_slab", 1.4, "nhỏ hơn chiều cao"),
    ("spans.1.shape.spacing", 0.8, "khoảng cách dầm"),
    ("spans.1.shape.count", 7, "không nằm vừa"),
    ("spans.1.shape.web", 0.6, "sườn phải mỏng"),
    ("pier.spacing", 1.4, "Khoảng cách cột"),
    ("pier.spacing", None, "khoảng cách cột trụ"),
    ("pier.cap.across", 4.9, "không phủ hết"),
    ("pier.cap.along", 1.3, "không hẹp hơn cột"),
    ("pier.cap.depth", 30, "Không còn chỗ"),
    ("pier.foundation.across", 4.9, "nhỏ hơn chân trụ"),
    ("pier.foundation.piles.spacing", 1.0, "đường kính cọc"),
    ("abutment.foundation.piles.columns", 4, "không nằm vừa dưới bệ"),
    ("barrier.width", 7, "không nằm vừa mặt cầu"),
    ("barrier.rail.diameter", 0.4, "Ống lan can"),
])
def test_impossible_dimensions_are_refused(path: str, value: object, message: str) -> None:
    with pytest.raises(BridgeBuildError, match=message):
        _built(_change(path, value))


def test_object_inside_the_void_does_not_touch_the_girder() -> None:
    infra, build, built = _built()
    deck = built.pieces[0].mesh
    road = infra.road_view("A1")
    parts = bridge_parts(build, "C1")
    x, y = point_at(road, 260)
    x0, y0 = point_at(road, road.alignment.start_station)
    low, high = np.array(trimesh.intersections.mesh_plane(deck, (1, 0, 0), (x - x0, 0, 0)))[..., 2].min() + build.origin[2], None
    high = low + 1.6
    plan = box(x - x0 - 0.3, y - y0 - 0.3, x - x0 + 0.3, y - y0 + 0.3)
    inside = check("deck", parts["C1/deck"], Obstruction("ong", plan, low + 0.5, low + 0.8))
    assert (inside.geometric_result, inside.overlap_m3) == ("no_intersection", 0)
    through = check("deck", parts["C1/deck"], Obstruction("cot", plan, low - 1, high + 1))
    assert through.overlap_m3 == pytest.approx(0.36 * (0.25 + 0.22), rel=0.02)


def test_ifc_lists_each_kind_of_part_once() -> None:
    text = export_ifc(_built()[0], ground=6.0).decode()
    count = {name: text.count(f"={name}(") for name in ("IFCBEAM", "IFCSLAB", "IFCCOLUMN", "IFCFOOTING", "IFCPILE", "IFCRAILING")}
    assert count == {"IFCBEAM": 5, "IFCSLAB": 0, "IFCCOLUMN": 2, "IFCFOOTING": 4, "IFCPILE": 4, "IFCRAILING": 2}
    assert text.count(".PIERCAP.") == 2
    guids = [line.split("(", 1)[1][1:23] for line in text.splitlines() if "=IFC" in line and "('" in line.split("=", 1)[1][:40]]
    assert len({g for g in guids if len(g) == 22}) > 20


def test_api_keeps_the_detail(client: TestClient) -> None:  # noqa: F811
    path = _project(client, _SKETCH)
    saved = client.post(path + "/infra/bridge", json=DETAIL)
    assert saved.status_code == 200, saved.text
    form = client.get(path + "/infra/bridge").json()["declaration"]["form"]
    assert form["spans"][0]["shape"] == {**BOX, "cells": 1}
    assert form["pier"]["foundation"]["piles"] == PILES and form["barrier"] == DETAIL["barrier"]
    bad = client.post(path + "/infra/bridge", json=_change("spans.1.shape.count", 7))
    assert bad.status_code == 422 and "Nhịp 2: Dầm chữ I" in bad.json()["detail"]


def test_build_without_ground_still_has_deck_and_barrier() -> None:
    infra = _built()[0]
    build = build_bridge(infra, "C1")
    assert build.parts == {"deck": 3, "barrier": 2}
