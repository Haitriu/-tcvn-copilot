"""Khai báo cầu bằng biểu mẫu trên tuyến tự vẽ có đỉnh trắc dọc."""

import io
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from math import cos, dist, radians, sin
from urllib.parse import unquote

import numpy as np
import pytest
import trimesh
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.geo import from_wgs84, grid_convergence, to_wgs84
from app.drawing.geometry import elev_at, point_at, tangent_at
from app.drawing.models import Project, RoadModel
from app.drawing.samples import build_model
from app.drawing.sketch import Sketch, build_sketch
from app.infra.clearance import Obstruction, bridge_parts, check
from app.infra.declare import BridgeForm, declare
from app.infra.models import Bridge, InfraModel, infra_from_road
from app.infra.site_check import ClearanceRequest, check_site
from fastapi.testclient import TestClient
from shapely.geometry import box
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user
from tests.test_infra_site_check import _road, _site

_ROOT = "/drawing/projects"
_CRS = "EPSG:5897"
# Gần Ngã Tư Sở, Hà Nội. Tọa độ và mọi kích thước là số giả định để thử.
_POINTS = [[105.8180, 21.0052], [105.8205, 21.0033], [105.8224, 21.0016]]
_SKETCH = {
    "source": "map", "points": _POINTS, "confirmed": True, "lanes": 2, "lane_width": 3.5, "z_start": 6.5, "z_end": 6.5,
    "profile": [
        {"sta": 120, "elev": 6.5, "curve_length": 40},
        {"sta": 300, "elev": 14.0, "curve_length": 100},
        {"sta": 480, "elev": 6.5, "curve_length": 40},
    ],
}
_FORM = {
    "id": "C1", "sta_from": 245.0,
    "spans": [
        {"length": 30, "girder_type": "Dầm hộp", "deck_depth": 1.6},
        {"length": 50, "girder_type": "Dầm hộp", "deck_depth": 2.0},
        {"length": 30, "girder_type": "Dầm hộp", "deck_depth": 1.6},
    ],
    "pier": {"type": "Trụ đặc", "along": 2.0, "across": 6.0},
    "abutment": {"type": "Mố chữ U", "length": 4.0},
    "approach_start": {"type": "Tường chắn", "length": 60},
    "approach_end": {"type": "Tường chắn", "length": 60},
    "ground_m": 6.0,
}


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "ky-su", "contributor")
    make_user(db, "nguoi-xem", "viewer")
    with TestClient(create_app(settings)) as c:
        c.headers.update(login_headers(c, "ky-su"))
        yield c


def _project(client: TestClient, sketch: dict | None = None) -> str:
    body = {"name": "Cầu vượt", "crs": _CRS, "design_speed_kmh": 80, "terrain": "dong_bang"}
    path = f"{_ROOT}/{client.post(_ROOT, json=body).json()['id']}"
    if sketch:
        assert client.post(path + "/sketch", json=sketch).status_code == 200
        assert client.post(path + "/process").status_code == 200
    return path


@pytest.fixture
def path(client: TestClient) -> str:
    return _project(client, _SKETCH)


def _glb(response) -> dict[str, trimesh.Trimesh]:
    assert response.status_code == 200, response.text
    return dict(trimesh.load_scene(io.BytesIO(response.content), file_type="glb").geometry)


def _solids(mesh: trimesh.Trimesh) -> list[trimesh.Trimesh]:
    mesh = mesh.copy()
    mesh.merge_vertices()
    return list(mesh.split(only_watertight=True))


# --- Trắc dọc của tuyến tự vẽ ---------------------------------------------------------------------------------


def test_profile_points_shape_the_sketched_road(client: TestClient, path: str) -> None:
    road = RoadModel.model_validate(client.get(path + "/model").json()["model"])
    assert [v.elev for v in road.alignment.vertical] == [6.5, 6.5, 14.0, 6.5, 6.5]
    assert elev_at(road, 210) == pytest.approx(10.25)  # giữa dốc lên, ngoài hai đường cong
    grade = 7.5 / 180
    assert elev_at(road, 300) == pytest.approx(14 - 2 * grade * 100 / 8)  # đỉnh parabol
    assert "3 đỉnh người dùng nhập" in road.source.warnings[0]


def test_sketch_without_profile_keeps_the_straight_grade(client: TestClient) -> None:
    sketch = {k: v for k, v in _SKETCH.items() if k != "profile"} | {"z_end": 9.5}
    model = client.get(_project(client, sketch) + "/model").json()["model"]
    assert [v["elev"] for v in model["alignment"]["vertical"]] == [6.5, 9.5]
    assert "Cao độ nội suy thẳng, mặt đường phẳng" in model["source"]["warnings"][0]


@pytest.mark.parametrize(
    ("profile", "message"),
    [
        ([{"sta": 300, "elev": 9}, {"sta": 200, "elev": 9}], "tăng dần"),
        ([{"sta": 200, "elev": 9}, {"sta": 200, "elev": 8}], "tăng dần"),
        ([{"sta": 0, "elev": 9}], "ngoài tuyến"),
        ([{"sta": 5000, "elev": 9}], "ngoài tuyến"),
        ([{"sta": 200, "elev": 9, "curve_length": 120}, {"sta": 300, "elev": 8, "curve_length": 90}], "đỉnh 1 và đỉnh 2"),
        ([{"sta": 30, "elev": 9, "curve_length": 80}], "đầu tuyến và đỉnh 1"),
    ],
)
def test_bad_profile_is_explained(client: TestClient, profile: list[dict], message: str) -> None:
    response = client.post(_project(client) + "/sketch", json=_SKETCH | {"profile": profile})
    assert response.status_code == 422 and message in response.json()["detail"]


def test_touching_curves_are_allowed(client: TestClient) -> None:
    profile = [{"sta": 200, "elev": 9, "curve_length": 100}, {"sta": 300, "elev": 8, "curve_length": 100}]
    path = _project(client, _SKETCH | {"profile": profile})
    road = RoadModel.model_validate(client.get(path + "/model").json()["model"])
    assert elev_at(road, 250) == pytest.approx(8.5)


# --- Khai báo cầu ---------------------------------------------------------------------------------------------


def test_declared_bridge_has_every_part_at_the_real_place(client: TestClient, path: str) -> None:
    response = client.post(path + "/infra/bridge", json=_FORM)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["parts"] == {"deck": 3, "pier": 2, "abutment": 2, "approach": 2}
    assert (body["sta_from"], body["sta_to"], body["placed"], body["warnings"]) == (245, 355, True, [])

    glb = client.get(path + "/structures/C1/bridge.glb", params={"ground_m": 6})
    parts = _glb(glb)
    assert {k: len(_solids(m)) for k, m in parts.items()} == {"deck": 3, "pier": 2, "abutment": 2, "approach": 2}

    road = RoadModel.model_validate(client.get(path + "/model").json()["model"])
    height = float(glb.headers["X-Origin-Height"])
    x0, y0 = from_wgs84(_CRS, (float(glb.headers["X-Origin-Lon"]), float(glb.headers["X-Origin-Lat"])))
    deck = parts["deck"].vertices + (x0, y0, height)
    # Mặt cầu tại đỉnh dốc đúng trắc dọc dưới 1 cm, và trụ đứng từ nền lên tới đáy dầm.
    crest = point_at(road, 300)
    near = deck[np.hypot(*(deck[:, :2] - crest).T) < 7.2]  # hai mép mặt đường 14 m
    assert near[:, 2].max() == pytest.approx(elev_at(road, 300), abs=0.01)
    piers = sorted(_solids(parts["pier"]), key=lambda m: dist(m.centroid[:2], (0, 0)))
    for mesh, sta in zip(piers, (275, 325), strict=True):
        assert dist(mesh.centroid[:2] + (x0, y0), point_at(road, sta)) < 0.01
        assert mesh.bounds[0][2] + height == pytest.approx(6.0, abs=1e-3)
        assert mesh.bounds[1][2] + height == pytest.approx(elev_at(road, sta) - 2.0, abs=1e-3)
    # Đầu cầu đúng tọa độ thật: trung điểm hai mép đầu bản mặt trùng điểm lý trình 245 trên tuyến.
    start = np.array(point_at(road, 245))
    edge = deck[np.argsort(np.hypot(*(deck[:, :2] - start).T))]
    edge = edge[np.abs(np.hypot(*(edge[:, :2] - start).T) - 7) < 0.01]
    assert dist(edge[:, :2].mean(axis=0), start) < 0.01
    lon, lat, elev = json.loads(glb.headers["X-Bridge-Line"])[0]
    assert dist(from_wgs84(_CRS, (lon, lat)), start) < 0.01 and elev == pytest.approx(elev_at(road, 245), abs=1e-3)
    # Tuyến gãy tại đỉnh bình đồ trong phạm vi cầu: mặt cầu phải đi qua đỉnh, không cắt góc.
    kink = road.alignment.horizontal[1]
    assert 245 < kink.sta_start < 355
    assert (np.abs(np.hypot(*(deck[:, :2] - kink.start).T) - 7) < 0.01).sum() >= 4


def test_convergence_matches_the_centerline(client: TestClient, path: str) -> None:
    """Xoay GLB theo góc hội tụ thì điểm cuối tuyến trong hệ Đông, Bắc thật trùng kinh, vĩ độ của nó."""
    headers = client.get(path + "/corridor.glb").headers
    gamma = float(headers["X-Grid-Convergence"])
    assert 0.2 < gamma < 0.4  # kinh tuyến trục 105 độ, Ngã Tư Sở ở phía đông
    (lon1, lat1), (lon2, lat2) = _POINTS[0], _POINTS[-1]
    assert grid_convergence(_CRS, (lon1, lat1)) == pytest.approx(gamma, abs=1e-6)
    a, b = (np.array(from_wgs84(_CRS, p)) for p in (_POINTS[0], _POINTS[-1]))
    grid = b - a
    g = radians(gamma)
    east = grid[0] * np.cos(g) + grid[1] * np.sin(g)
    north = -grid[0] * np.sin(g) + grid[1] * np.cos(g)
    # Bán kính cong elip WGS84 tại vĩ độ giữa.
    phi = radians((lat1 + lat2) / 2)
    w = 1 - 0.00669438 * np.sin(phi) ** 2
    true = (radians(lon2 - lon1) * 6378137 / w**0.5 * cos(phi), radians(lat2 - lat1) * 6378137 * (1 - 0.00669438) / w**1.5)
    assert dist((east, north), true) < 0.15  # còn tỷ lệ lưới 0,9999
    assert dist(grid, true) > 2  # không xoay thì lệch hơn 2 m


def test_clearance_and_ifc_work_right_away(client: TestClient, path: str) -> None:
    client.post(path + "/infra/bridge", json=_FORM)
    lon, lat = _POINTS[1]
    d = 0.00004
    box = [[lon - d, lat - d], [lon + d, lat - d], [lon + d, lat + d], [lon - d, lat + d]]
    body = {
        "use_site": False, "ground_m": 6,
        "obstructions": [{"id": "Xe cao", "footprint": box, "z_min": 6, "z_max": 13},
                         {"id": "Xe thấp", "footprint": box, "z_min": 6, "z_max": 8}],
    }
    report = client.post(path + "/clearance", json=body)
    assert report.status_code == 200, report.text
    decks = {f["obstruction_id"]: f for f in report.json()["findings"] if f["part_id"].endswith("deck")}
    assert decks["Xe cao"]["geometric_result"] == "intersects"
    assert decks["Xe thấp"]["geometric_result"] == "no_intersection"
    assert decks["Xe thấp"]["vertical_gap_m"] > 2

    ifc = client.get(path + "/infra.ifc", params={"placed": True, "ground_m": 6})
    text = ifc.content.decode()
    assert ifc.status_code == 200 and text.startswith("ISO-10303-21")
    assert (text.count("IFCCOLUMN("), text.count("IFCEARTHWORKSFILL(")) == (2, 2)
    assert text.count("IFCSLAB(") == 3


def test_model_says_who_declared_it_and_what_is_not_checked(client: TestClient, path: str) -> None:
    client.post(path + "/infra/bridge", json=_FORM)
    design = InfraModel.model_validate(client.get(path + "/infra").json())
    placed = InfraModel.model_validate(client.get(path + "/infra", params={"placed": True}).json())
    assert placed == design  # phép đặt đồng nhất
    note = design.source.warnings[-1]
    assert "ky-su" in note and "Chưa tính kết cấu" in note and "khả năng chịu lực" in note
    revision = client.get(path + "/infra/bridge").json()["declaration"]["road_revision"]
    assert revision in note


def test_changing_the_road_flags_the_old_bridge(client: TestClient, path: str) -> None:
    client.post(path + "/infra/bridge", json=_FORM)
    state = client.get(path + "/infra/bridge").json()
    assert (state["road_changed"], state["note"], state["bridges"]) == (False, None, ["C1"])
    assert state["declaration"]["form"]["ground_m"] == 6 and len(state["declaration"]["form"]["spans"]) == 3
    old = state["declaration"]["road_revision"]
    before = client.get(path + "/structures/C1/bridge.glb", params={"ground_m": 6}).content

    client.post(path + "/sketch", json=_SKETCH | {"z_start": 7.0})
    state = client.get(path + "/infra/bridge").json()
    assert state["road_changed"] and old[:8] in state["note"]
    # Cầu cũ vẫn xem được nguyên trạng, không tự chạy theo tuyến mới.
    assert client.get(path + "/structures/C1/bridge.glb", params={"ground_m": 6}).content == before
    assert client.get(path + "/infra/road.glb").status_code == 409
    # Tuyến mới chưa có kết quả thì chưa khai báo được cầu trên nó.
    assert client.post(path + "/infra/bridge", json=_FORM).status_code == 409
    client.post(path + "/process")
    assert client.post(path + "/infra/bridge", json=_FORM).json()["road_changed"] is False


def test_uploaded_json_replaces_the_declaration(client: TestClient, path: str) -> None:
    client.post(path + "/infra/bridge", json=_FORM)
    client.put(path + "/infra", json=client.get(path + "/infra").json())
    state = client.get(path + "/infra/bridge").json()
    assert (state["declaration"], state["placed"], state["bridges"]) == (None, False, ["C1"])


def test_project_without_bridge(client: TestClient, path: str) -> None:
    assert client.get(path + "/infra/bridge").json() == {
        "bridges": [], "placed": False, "declaration": None, "road_changed": False, "note": None,
    }
    assert client.get(path + "/infra/road.glb").status_code == 409


def test_road_view_beside_the_bridge_has_no_embankment_on_it(client: TestClient, path: str) -> None:
    client.post(path + "/infra/bridge", json=_FORM)
    road = RoadModel.model_validate(client.get(path + "/model").json()["model"])
    parts = _glb(client.get(path + "/infra/road.glb"))
    x0, y0 = point_at(road, 0)
    faces = parts["taluy"].triangles.mean(axis=1)[:, :2] + (x0, y0)
    end = road.alignment.horizontal[-1].sta_start + road.alignment.horizontal[-1].length
    line = {s: point_at(road, s) for s in np.arange(0, end, 1.0)}
    stations = [min(line, key=lambda s: dist(line[s], f)) for f in faces]
    # Cầu và cầu dẫn chiếm 185 đến 415; mái đất chạy sát hai đầu nhưng không vào trong.
    assert not [s for s in stations if 187 < s < 413]
    assert max(s for s in stations if s < 300) >= 180 and min(s for s in stations if s > 300) <= 420
    full = _glb(client.get(path + "/corridor.glb"))
    assert parts["mat_duong"].area == pytest.approx(full["mat_duong"].area, rel=1e-3)


# --- Từ chối số liệu thiếu hoặc sai ----------------------------------------------------------------------------


def _without(*keys: object) -> dict:
    form = deepcopy(_FORM)
    target = form
    for key in keys[:-1]:
        target = target[key]
    del target[keys[-1]]
    return form


@pytest.mark.parametrize(
    ("form", "message"),
    [
        (_without("id"), "thiếu mã cầu"),
        (_without("sta_from"), "thiếu lý trình đầu cầu"),
        (_FORM | {"spans": []}, "thiếu danh sách nhịp"),
        (_without("spans", 1, "length"), "thiếu chiều dài nhịp 2"),
        (_without("spans", 1, "deck_depth"), "thiếu chiều cao kết cấu nhịp 2"),
        (_without("spans", 0, "girder_type"), "thiếu loại dầm nhịp 1"),
        (_without("pier", "across"), "thiếu kích thước trụ ngang tuyến"),
        (_without("abutment", "length"), "thiếu chiều dài mố"),
        (_without("approach_end", "type"), "thiếu loại cầu dẫn cuối"),
        (_FORM | {"pier": {"type": "Trụ", "along": 0, "across": 6}}, "trụ dọc tuyến phải lớn hơn 0"),
        (_FORM | {"sta_from": 480}, "vượt ra ngoài tuyến"),
        (_FORM | {"sta_from": 30}, "Cầu và cầu dẫn chiếm lý trình -30.00"),
        (_FORM | {"ground_m": 12}, "Đất nền cao hơn"),
    ],
)
def test_incomplete_or_impossible_form_is_422_and_saves_nothing(
    client: TestClient, path: str, form: dict, message: str
) -> None:
    response = client.post(path + "/infra/bridge", json=form)
    assert response.status_code == 422 and message in response.json()["detail"]
    assert client.get(path + "/infra/bridge").json()["bridges"] == []


def test_all_missing_fields_are_listed_together(client: TestClient, path: str) -> None:
    detail = client.post(path + "/infra/bridge", json={"spans": [{}]}).json()["detail"]
    for name in ("mã cầu", "lý trình đầu cầu", "chiều dài nhịp 1", "loại dầm nhịp 1", "chiều cao kết cấu nhịp 1"):
        assert name in detail


def test_optional_parts_left_out_are_reported_not_invented(client: TestClient, path: str) -> None:
    form = {k: _FORM[k] for k in ("id", "sta_from", "spans", "ground_m")}
    body = client.post(path + "/infra/bridge", json=form).json()
    assert body["parts"] == {"deck": 3}
    assert any("trụ" in w for w in body["warnings"]) and any("mố" in w for w in body["warnings"])
    body = client.post(path + "/infra/bridge", json=_FORM | {"ground_m": None}).json()
    assert body["parts"] == {"deck": 3} and any("đất nền" in w for w in body["warnings"])
    glb = client.get(path + "/structures/C1/bridge.glb")
    assert "đất nền" in unquote(glb.headers["X-Build-Warnings"])


@pytest.mark.parametrize(("field", "message"), [("vertical", "trắc dọc"), ("sections", "mặt cắt ngang")])
def test_road_without_profile_or_section_is_explained(
    client: TestClient, path: str, monkeypatch: pytest.MonkeyPatch, field: str, message: str
) -> None:
    from app.drawing import pipeline

    original = pipeline.result_for

    def bare(store, key):
        result = original(store, key)
        if field == "vertical":
            result.model.alignment.vertical = []
        else:
            result.model.typical_sections = []
        return result

    monkeypatch.setattr(pipeline, "result_for", bare)
    response = client.post(path + "/infra/bridge", json=_FORM)
    assert response.status_code == 422 and message in response.json()["detail"]


def test_roles(client: TestClient, path: str) -> None:
    viewer = login_headers(client, "nguoi-xem")
    assert client.post(path + "/infra/bridge", headers=viewer, json=_FORM).status_code == 403
    assert client.get(path + "/infra/bridge", headers=viewer).status_code == 200
    assert client.get(path + "/infra/bridge", headers={"Authorization": ""}).status_code == 401


def test_deck_follows_a_sharp_profile_vertex() -> None:
    """Đỉnh trắc dọc không có đường cong nằm giữa hai bước lấy mẫu vẫn phải có trên mặt cầu."""
    from app.infra.bridge import bridge_meshes

    road = build_model(clean=True)
    road.alignment.vertical = [
        road.alignment.vertical[0].model_copy(update={"sta": s, "elev": z, "curve_length": None})
        for s, z in ((0, 10), (132.5, 16), (4000, 10))
    ]
    infra = infra_from_road(road)
    infra.structures = [Bridge(id="C", alignment_id="A1", sta_from=100, sta_to=160,
                               spans=[{"length": 60, "girder_type": "x", "deck_depth": 1}])]
    built = bridge_meshes(infra, "C")
    vertices = built.pieces[0].mesh.vertices
    x = point_at(road, 132.5)[0] - point_at(road, 0)[0]  # tuyến mẫu mở đầu bằng đoạn thẳng hướng Đông
    at_vertex = np.abs(vertices[:, 0] - x) < 0.01
    assert at_vertex.sum() == 4 and vertices[at_vertex, 2].max() == vertices[:, 2].max()


def _across(infra: InfraModel, sta: float) -> list[list[float]]:
    """Đường thẳng cắt vuông góc tim cầu tại một lý trình."""
    road = infra.road_view("A1")
    (x, y), bearing = point_at(road, sta), radians(tangent_at(road, sta))
    return [list(to_wgs84(_CRS, (x + t * cos(bearing), y - t * sin(bearing)))) for t in (-40, 40)]


@pytest.mark.parametrize(("sta", "part"), [(275, "C1/pier"), (246, "C1/abutment"), (215, "C1/approach")])
def test_part_standing_on_a_road_intersects_it(client: TestClient, path: str, sta: float, part: str) -> None:
    client.post(f"{path}/infra/bridge", json=_FORM).raise_for_status()
    infra = InfraModel.model_validate(client.get(f"{path}/infra?placed=true").json())
    report = check_site(infra, ClearanceRequest(ground_m=6.0), _site(roads=[_road(*_across(infra, sta))], buildings=[]))
    results = {f.part_id: f.geometric_result for f in report.findings}
    assert results[part] == "intersects"
    assert any("chưa có bề rộng" in w for w in report.warnings)


def test_every_part_is_a_solid_and_its_overlap_volume_is_exact() -> None:
    project = Project(name="x", crs=_CRS, design_speed_kmh=40, terrain="dong_bang", road_class="do_thi")
    _, build = declare(build_sketch(Sketch.model_validate(_SKETCH), project), BridgeForm.model_validate(_FORM), note="thử")
    parts = bridge_parts(build, "C1")
    assert {k.split("/")[1] for k in parts} == {"deck", "pier", "abutment", "approach"}
    for key, mesh in parts.items():
        assert mesh.is_volume, key
        for solid in mesh.split():
            x0, y0, z0, x1, y1, z1 = solid.bounds.ravel()
            whole = Obstruction("bao trùm", box(x0 - 1, y0 - 1, x1 + 1, y1 + 1), z0 - 1, z1 + 1)
            assert check(key, solid, whole).overlap_m3 == pytest.approx(solid.volume, rel=1e-4), key
    # Trụ 2 × 6 m, vật cản trùm cả mặt bằng từ nền 6 m tới 8 m: 24 m³ mỗi trụ.
    pier = parts["C1/pier"].split()[0]
    x0, y0, _, x1, y1, _ = pier.bounds.ravel()
    assert check("C1/pier", pier, Obstruction("v", box(x0 - 1, y0 - 1, x1 + 1, y1 + 1), 6, 8)).overlap_m3 == pytest.approx(24, rel=1e-4)


def test_results_from_an_outdated_bridge_say_so(client: TestClient, path: str) -> None:
    client.post(f"{path}/infra/bridge", json=_FORM).raise_for_status()
    urls = [f"{path}/infra.ifc?placed=true", f"{path}/structures/C1/bridge.glb"]
    assert not any("Tuyến đã đổi" in unquote(client.get(u).headers["X-Build-Warnings"]) for u in urls)
    client.post(f"{path}/sketch", json={**_SKETCH, "lanes": 3}).raise_for_status()
    client.post(f"{path}/process").raise_for_status()
    assert all("Tuyến đã đổi" in unquote(client.get(u).headers["X-Build-Warnings"]) for u in urls)
    assert "Tuyến đã đổi" in client.post(f"{path}/clearance", json={}).json()["warnings"][0]


def test_simultaneous_declarations_do_not_mix(client: TestClient, path: str) -> None:
    def declare_as(name: str) -> int:
        return client.post(f"{path}/infra/bridge", json={**_FORM, "id": name}).status_code

    with ThreadPoolExecutor(4) as pool:
        assert set(pool.map(declare_as, ["AAA", "BBB"] * 4)) == {200}
    design, placed = (client.get(f"{path}/infra?placed={flag}").json()["structures"][0]["id"] for flag in ("false", "true"))
    assert design == placed == client.get(f"{path}/infra/bridge").json()["declaration"]["form"]["id"]


@pytest.mark.parametrize("ground", ["nan", "inf", "-inf"])
def test_ground_level_must_be_finite(client: TestClient, path: str, ground: str) -> None:
    client.post(f"{path}/infra/bridge", json=_FORM).raise_for_status()
    assert client.get(f"{path}/structures/C1/bridge.glb?ground_m={ground}").status_code == 422
    assert client.get(f"{path}/infra.ifc?ground_m={ground}").status_code == 422


def test_uploaded_model_errors_are_422_not_500(client: TestClient, path: str) -> None:
    parts = {"pier": None, "abutment": None, "approach_start": None, "approach_end": None}
    client.post(f"{path}/infra/bridge", json={**_FORM, **parts}).raise_for_status()
    infra = client.get(f"{path}/infra").json()
    assert client.put(f"{path}/infra", json={**infra, "project": {**infra["project"], "crs": "abc"}}).status_code == 422
    bridge = infra["structures"][0]
    outside = {**bridge, "sta_from": 9000, "sta_to": 9000 + bridge["sta_to"] - bridge["sta_from"]}
    huge = {**bridge, "sta_to": bridge["sta_from"] + 1e6, "spans": [{**bridge["spans"][0], "length": 1e6}]}
    for changed in (outside, huge):
        client.put(f"{path}/infra", json={**infra, "structures": [changed]}).raise_for_status()
        assert client.get(f"{path}/structures/C1/bridge.glb?ground_m=6").status_code == 422
