"""Đặt công trình lên bản đồ: sai số biến đổi dưới 1 cm, khớp tim đường, xoay và nâng."""

from math import atan2, degrees

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.geo import from_wgs84, to_wgs84
from app.drawing.geometry import elev_at, point_at, tangent_at
from app.drawing.samples import build_model
from app.infra import infra_from_road
from app.infra.placement import (
    Placement,
    PlacementError,
    apply_placement,
    from_snap,
    from_two_anchors,
    snap_to_road,
)
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

CRS = "EPSG:5897"
TOL = 0.01  # 1 cm
TRUTH = Placement(CRS, rotation_deg=37.0, translation=(1234.567, -8901.234), lift_m=2.5)


def _lonlat(point: tuple[float, float]) -> tuple[float, float]:
    return to_wgs84(CRS, TRUTH.to_world_xy(point))


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


LOCAL = ((100.0, 50.0), (700.0, 450.0))  # cách nhau đúng 721,110 m


def test_two_anchors_recover_the_true_transform_within_one_centimetre() -> None:
    world = (_lonlat(LOCAL[0]), _lonlat(LOCAL[1]))
    solved = from_two_anchors(CRS, LOCAL, world, lift_m=2.5)
    assert solved.rotation_deg == pytest.approx(37.0, abs=1e-6)
    assert solved.residual_m < TOL
    for x in range(-500, 1500, 137):
        for y in range(-300, 900, 211):
            assert _dist(solved.to_world_xy((x, y)), TRUTH.to_world_xy((x, y))) < TOL
    assert _dist(from_wgs84(CRS, solved.to_lonlat(LOCAL[1])), TRUTH.to_world_xy(LOCAL[1])) < TOL


def test_anchor_distances_that_disagree_are_rejected_not_rescaled() -> None:
    world = (_lonlat(LOCAL[0]), _lonlat((LOCAL[1][0] + 1.0, LOCAL[1][1])))
    with pytest.raises(PlacementError, match="không đổi tỷ lệ"):
        from_two_anchors(CRS, LOCAL, world)
    assert from_two_anchors(CRS, LOCAL, world, tolerance_m=2.0).residual_m < 1.0


@pytest.mark.parametrize(
    "bad",
    [
        {"local": ((1.0, 1.0), (1.0, 1.0))},
        {"local": ((float("nan"), 0.0), (1.0, 1.0))},
        {"rotate_deg": float("inf")},
        {"lift_m": float("nan")},
    ],
)
def test_degenerate_or_non_finite_anchors_are_rejected(bad: dict) -> None:
    world = (_lonlat(LOCAL[0]), _lonlat(LOCAL[1]))
    args = {"crs": CRS, "local": LOCAL, "world_lonlat": world} | bad
    with pytest.raises(PlacementError):
        from_two_anchors(**args)


def test_extra_rotation_pivots_on_the_first_anchor_and_lift_is_kept() -> None:
    world = (_lonlat(LOCAL[0]), _lonlat(LOCAL[1]))
    base = from_two_anchors(CRS, LOCAL, world)
    turned = from_two_anchors(CRS, LOCAL, world, rotate_deg=15.0, lift_m=4.0)
    assert turned.lift_m == 4.0
    assert _dist(turned.to_world_xy(LOCAL[0]), base.to_world_xy(LOCAL[0])) < TOL
    a, b = base.to_world_xy(LOCAL[0]), turned.to_world_xy(LOCAL[1])
    before = base.to_world_xy(LOCAL[1])
    swing = degrees(atan2(b[1] - a[1], b[0] - a[0]) - atan2(before[1] - a[1], before[0] - a[0]))
    assert swing == pytest.approx(15.0, abs=1e-6)
    assert _dist(a, b) == pytest.approx(_dist(a, before), abs=TOL)


def test_applying_a_placement_moves_the_whole_alignment_rigidly() -> None:
    infra = infra_from_road(build_model(clean=True))
    road = infra.road_view("A1")
    placed = apply_placement(infra, TRUTH)
    view = placed.road_view("A1")
    assert placed.project.crs == CRS and infra.project.crs == CRS  # mẫu dựng sẵn cũng ở hệ này
    # Gồm đoạn thẳng, cong chuyển tiếp và cung: mọi lý trình khớp phép biến đổi dưới 1 cm.
    stations = [s * 7.3 for s in range(600)] + [3000 + s * 9.1 for s in range(200)]
    for sta in stations:
        assert _dist(point_at(view, sta), TRUTH.to_world_xy(point_at(road, sta))) < TOL
        expected = TRUTH.bearing(tangent_at(road, sta))
        assert abs((tangent_at(view, sta) - expected + 180) % 360 - 180) < 1e-6
        assert elev_at(view, sta) == pytest.approx(elev_at(road, sta) + 2.5, abs=1e-9)
    # Không đổi lý trình, kích thước hay mặt cắt.
    assert [(e.sta_start, e.length) for e in view.alignment.horizontal] == [
        (e.sta_start, e.length) for e in road.alignment.horizontal
    ]
    assert view.typical_sections == road.typical_sections
    assert point_at(road, 0) == point_at(infra.road_view("A1"), 0)  # bản gốc không bị sửa


def _road_xy() -> tuple[tuple[float, float], tuple[float, float]]:
    return (600_000.0, 2_300_000.0), (600_400.0, 2_300_300.0)  # phương vị = atan2(400, 300)


def _road_lonlat() -> list[tuple[float, float]]:
    return [to_wgs84(CRS, p) for p in _road_xy()]


def test_snap_finds_the_nearest_point_and_the_road_bearing() -> None:
    (x0, y0), _ = _road_xy()
    probe = to_wgs84(CRS, (x0 + 120.0 + 30 * 0.6, y0 + 90.0 - 30 * 0.8))  # cách tim 30 m, chân tại 150 m
    snap = snap_to_road(CRS, _road_lonlat(), probe)
    assert snap.distance_m == pytest.approx(30.0, abs=TOL)
    assert snap.road_bearing_deg == pytest.approx(degrees(atan2(400, 300)), abs=1e-6)
    assert _dist(snap.xy, (x0 + 120.0, y0 + 90.0)) < TOL


def test_snap_clamps_to_the_ends_and_picks_the_closest_segment() -> None:
    _, (x1, y1) = _road_xy()
    beyond = snap_to_road(CRS, _road_lonlat(), to_wgs84(CRS, (x1 + 500.0, y1 + 500.0)))
    assert _dist(beyond.xy, (x1, y1)) < TOL
    bent = [*_road_lonlat(), to_wgs84(CRS, (x1 + 300.0, y1 - 400.0))]
    near_second = snap_to_road(CRS, bent, to_wgs84(CRS, (x1 + 150.0, y1 - 200.0 + 10.0)))
    assert near_second.road_bearing_deg == pytest.approx(degrees(atan2(300, -400)) % 360, abs=1e-6)
    with pytest.raises(PlacementError):
        snap_to_road(CRS, _road_lonlat()[:1], _road_lonlat()[0])


@pytest.mark.parametrize(("orientation", "offset"), [("perpendicular", 90.0), ("parallel", 0.0)])
def test_snapped_placement_lands_on_the_road_with_the_requested_heading(orientation: str, offset: float) -> None:
    infra = infra_from_road(build_model(clean=True))
    road = infra.road_view("A1")
    start, bearing = point_at(road, 0), tangent_at(road, 0)
    snap = snap_to_road(CRS, _road_lonlat(), to_wgs84(CRS, (600_150.0, 2_300_100.0)))
    placement = from_snap(CRS, start, bearing, snap, orientation, lift_m=1.0)
    view = apply_placement(infra, placement).road_view("A1")
    assert _dist(point_at(view, 0), snap.xy) < TOL
    assert tangent_at(view, 0) == pytest.approx((snap.road_bearing_deg + offset) % 360, abs=1e-6)
    assert elev_at(view, 0) == pytest.approx(elev_at(road, 0) + 1.0)
    turned = from_snap(CRS, start, bearing, snap, orientation, rotate_deg=10.0)
    view = apply_placement(infra, turned).road_view("A1")
    assert _dist(point_at(view, 0), snap.xy) < TOL
    assert tangent_at(view, 0) == pytest.approx((snap.road_bearing_deg + offset - 10.0) % 360, abs=1e-6)


@pytest.fixture
def client(settings: Settings, db: Session) -> TestClient:
    make_user(db, "pl-viewer", "viewer")
    return TestClient(create_app(settings))


def test_placement_api_requires_login(client: TestClient) -> None:
    assert client.post("/drawing/placement", json={}).status_code == 401


def test_placement_api_two_anchors_and_snap(client: TestClient) -> None:
    headers = login_headers(client, "pl-viewer")
    world = [list(_lonlat(p)) for p in LOCAL]
    body = {"kind": "two_anchors", "crs": CRS, "local": LOCAL, "world": world, "lift_m": 2.5}
    result = client.post("/drawing/placement", json=body, headers=headers)
    assert result.status_code == 200
    data = result.json()
    assert data["rotation_deg"] == pytest.approx(37.0, abs=1e-6) and data["lift_m"] == 2.5
    assert data["residual_m"] < TOL and data["snapped"] is None
    assert data["anchor_lonlat"] == pytest.approx(list(_lonlat(LOCAL[0])), abs=1e-9)

    snap_body = {
        "kind": "snap", "crs": CRS, "local_point": [0, 0], "local_bearing_deg": 90,
        "road": [list(p) for p in _road_lonlat()], "point": list(to_wgs84(CRS, (600_150.0, 2_300_100.0))),
    }
    snapped = client.post("/drawing/placement", json=snap_body, headers=headers).json()
    assert snapped["snapped"]["distance_m"] < 60 and snapped["anchor_lonlat"] == pytest.approx(
        snapped["snapped"]["lonlat"], abs=1e-9
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"local": [[0, 0], [0, 0]]},
        {"crs": "khong-phai-crs"},
        {"tolerance_m": -1},
        {"world": [[105.8, 21.0], [105.9, 21.0]]},
    ],
)
def test_placement_api_rejects_bad_input_with_422(client: TestClient, bad: dict) -> None:
    headers = login_headers(client, "pl-viewer")
    world = [list(_lonlat(p)) for p in LOCAL]
    body = {"kind": "two_anchors", "crs": CRS, "local": LOCAL, "world": world} | bad
    assert client.post("/drawing/placement", json=body, headers=headers).status_code == 422
