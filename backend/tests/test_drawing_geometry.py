from math import cos, degrees, dist, sin

import pytest
from app.drawing.geometry import curvature_at, elev_at, grade_at, point_at, sample_stations, tangent_at
from app.drawing.models import Arc, RoadModel, Spiral


@pytest.fixture
def road() -> RoadModel:
    return RoadModel.model_validate(
        {
            "project": {
                "name": "T",
                "crs": "EPSG:5897",
                "design_speed_kmh": 100,
                "road_class": "cao_toc",
                "terrain": "dong_bang",
            },
            "alignment": {
                "start_station": 0,
                "horizontal": [
                    {"type": "line", "sta_start": 0, "length": 100, "start": (-100, 0), "bearing_deg": 90}
                ],
                "vertical": [
                    {"sta": 0, "elev": 10},
                    {"sta": 100, "elev": 14, "curve_length": 80, "curve_type": "parabola"},
                    {"sta": 200, "elev": 12},
                ],
                "superelevation": [],
            },
            "typical_sections": [],
            "source": {"file": "", "format": "", "warnings": []},
        }
    )


@pytest.mark.parametrize("direction,sign", [("left", 1), ("right", -1)])
def test_arc(road: RoadModel, direction: str, sign: int) -> None:
    road.alignment.horizontal.append(Arc(type="arc", sta_start=100, length=200, radius=100, dir=direction))
    stations = sample_stations(road)
    assert stations == sorted(set(stations))
    assert stations[:21] == list(range(0, 101, 5))
    assert stations[21] == 102.5 and stations[-1] == 300
    for sta in stations[20:]:
        angle = (sta - 100) / 100
        xy = point_at(road, sta)
        assert abs(dist(xy, (0, sign * 100)) - 100) < 0.001
        assert dist(xy, (100 * sin(angle), sign * 100 * (1 - cos(angle)))) < 0.001
        assert tangent_at(road, sta) == pytest.approx((90 - sign * degrees(angle)) % 360)
        assert curvature_at(road, sta) == sign / 100


def test_fresnel_in_and_out(road: RoadModel) -> None:
    road.alignment.horizontal.extend(
        [
            Spiral(type="spiral", sta_start=100, length=100, A=200),
            Arc(type="arc", sta_start=200, length=100, radius=400, dir="left"),
            Spiral(type="spiral", sta_start=300, length=100, A=200),
        ]
    )
    # Đảo chiều clothoid ra và xoay theo tiếp tuyến cuối.
    rotation = complex(cos(0.5), sin(0.5))
    end = complex(*point_at(road, 400))
    for s in range(0, 101, 5):
        x = s - s**5 / (40 * 200**4) + s**9 / (3456 * 200**8)
        y = s**3 / (6 * 200**2) - s**7 / (336 * 200**6)
        assert dist(point_at(road, 100 + s), (x, y)) < 0.001
        assert abs(end - complex(*point_at(road, 400 - s)) - rotation * complex(x, -y)) < 0.001
        for sta in (100 + s, 400 - s):
            assert curvature_at(road, sta) == pytest.approx(s / 40000)
    assert tangent_at(road, 400) == pytest.approx(90 - degrees(0.5))


@pytest.mark.parametrize(
    "sta,z,g", [(0, 10, 4), (60, 12.4, 4), (100, 13.4, 1), (140, 13.2, -2), (200, 12, -2)]
)
def test_parabola(road: RoadModel, sta: float, z: float, g: float) -> None:
    assert elev_at(road, sta) == pytest.approx(z, abs=0.0001)
    assert grade_at(road, sta) == pytest.approx(g)


def test_bounds_and_north(road: RoadModel) -> None:
    road.alignment.horizontal[0].bearing_deg = 0
    assert tangent_at(road, 50) == 0
    assert point_at(road, 50) == pytest.approx((-100, 50))
    for fn in (point_at, tangent_at, curvature_at, elev_at, grade_at):
        with pytest.raises(ValueError, match="phạm vi"):
            fn(road, -1)
