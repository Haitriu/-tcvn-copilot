"""Đào đắp sơ bộ: đối chiếu với diện tích hình thang tính tay."""

from math import cos, radians, sin

import pytest
from app.drawing.earthwork import earthwork
from app.drawing.geo import from_wgs84
from app.drawing.models import (
    Alignment,
    Line,
    Project,
    RoadModel,
    SectionElement,
    Source,
    TypicalSection,
    VerticalPoint,
)

_CRS = "EPSG:5897"
_LENGTH = 400.0
_WIDTH = 20.0  # 2 làn 3,75 m mỗi bên cộng lề 2,5 m


def _road(z0: float, z1: float, *, sta_to: float = _LENGTH) -> RoadModel:
    x, y = from_wgs84(_CRS, (105.9, 20.6))
    return RoadModel(
        project=Project(name="t", crs=_CRS, design_speed_kmh=80, road_class="cao_toc", terrain="dong_bang"),
        alignment=Alignment(
            start_station=0,
            horizontal=[Line(type="line", sta_start=0, length=_LENGTH, start=(x, y), bearing_deg=30)],
            vertical=[VerticalPoint(sta=0, elev=z0), VerticalPoint(sta=_LENGTH, elev=z1)],
            superelevation=[],
        ),
        typical_sections=[
            TypicalSection(
                sta_from=0,
                sta_to=sta_to,
                elements=[
                    SectionElement(name="lan_xe", side="both", count=2, width=3.75),
                    SectionElement(name="lan_dung_khan_cap", side="both", width=2.5),
                ],
                cut_slope="1:1",
                fill_slope="1:1.5",
            )
        ],
        source=Source(file="t.xml", format="continuous", warnings=[]),
    )


def _flat(height):
    return lambda lon, lat: height


def test_uniform_fill_and_cut_match_trapezoid() -> None:
    fill = earthwork(_road(12, 12), _flat(10))
    assert fill.fill_m3 == pytest.approx((_WIDTH * 2 + 1.5 * 2**2) * _LENGTH, rel=1e-6)
    assert fill.cut_m3 == 0 and fill.covered_m == pytest.approx(_LENGTH)
    cut = earthwork(_road(7, 7), _flat(10))
    assert cut.cut_m3 == pytest.approx((_WIDTH * 3 + 1.0 * 3**2) * _LENGTH, rel=1e-6)
    assert cut.fill_m3 == 0


def test_slope_foot_between_samples_is_not_rounded() -> None:
    # Chân mái cách mép 1,5 × 1,7 = 2,55 m, không trùng bước lấy mẫu 1 m.
    result = earthwork(_road(11.7, 11.7), _flat(10))
    assert result.fill_m3 == pytest.approx((_WIDTH * 1.7 + 1.5 * 1.7**2) * _LENGTH, rel=1e-6)


def test_grade_from_cut_to_fill_keeps_both_volumes() -> None:
    result = earthwork(_road(8, 12), _flat(10), step=5)
    half = _LENGTH / 2
    # Độ sâu tăng đều 0..2 m trên mỗi nửa tuyến: ∫(B·h + m·h²) = L/2·(B·h/2 + m·h²/3)
    assert result.fill_m3 == pytest.approx(half * (_WIDTH * 1 + 1.5 * 4 / 3), rel=2e-3)
    assert result.cut_m3 == pytest.approx(half * (_WIDTH * 1 + 1.0 * 4 / 3), rel=2e-3)


def test_side_hill_has_cut_and_fill_in_one_section() -> None:
    model = _road(10, 10)
    x0, y0 = model.alignment.horizontal[0].start

    def hillside(lon: float, lat: float) -> float:
        x, y = from_wgs84(_CRS, (lon, lat))
        b = radians(30)
        return 10 + 0.2 * ((x - x0) * cos(b) - (y - y0) * sin(b))  # đất cao dần về bên phải

    result = earthwork(model, hillside)
    # Trong nền: tam giác đáy 10 m, cao 2 m. Ngoài nền: mái gặp đất dốc cùng chiều.
    cut = 10 * 2 / 2 + 2 * (2 / (1 - 0.2)) / 2
    fill = 10 * 2 / 2 + 2 * (2 / (1 / 1.5 - 0.2)) / 2
    assert result.cut_m3 == pytest.approx(cut * _LENGTH, rel=1e-3)
    assert result.fill_m3 == pytest.approx(fill * _LENGTH, rel=1e-3)


def test_missing_terrain_is_reported_not_counted_as_zero() -> None:
    assert earthwork(_road(12, 12), _flat(None)) is None
    assert earthwork(_road(150, 150), _flat(0)) is None  # mái đắp 225 m vượt phạm vi dò
    half = earthwork(_road(12, 12, sta_to=200), _flat(10))
    assert half.covered_m < half.length_m == pytest.approx(_LENGTH)
    plan_only = _road(12, 12)
    plan_only.alignment.vertical = []
    assert earthwork(plan_only, _flat(10)) is None


def test_bridge_stretch_has_no_earthwork_but_counts_as_known() -> None:
    road = _road(12, 12)
    per_metre = _WIDTH * 2 + 1.5 * 2**2
    held = earthwork(road, _flat(10), skip=[(103, 217)])  # không trùng bước lấy mẫu
    assert held.fill_m3 == pytest.approx(per_metre * (_LENGTH - 114), rel=1e-6)
    assert held.covered_m == pytest.approx(_LENGTH)
    # Hai cầu liền nhau và cầu ở ngay đầu, cuối tuyến.
    parts = earthwork(road, _flat(10), skip=[(0, 50), (100, 150), (150, 170), (390, 400)])
    assert parts.fill_m3 == pytest.approx(per_metre * (_LENGTH - 130), rel=1e-6)
    assert parts.covered_m == pytest.approx(_LENGTH)
    whole = earthwork(road, _flat(10), skip=[(0, 400)])
    assert (whole.fill_m3, whole.covered_m) == (0, pytest.approx(_LENGTH))


def test_missing_terrain_under_the_bridge_does_not_matter() -> None:
    road = _road(12, 12)
    x0, y0 = road.alignment.horizontal[0].start

    def river(lon: float, lat: float) -> float | None:
        x, y = from_wgs84(_CRS, (lon, lat))
        along = (x - x0) * sin(radians(30)) + (y - y0) * cos(radians(30))
        return None if 120 < along < 180 else 10

    assert earthwork(road, river).covered_m < _LENGTH - 50
    assert earthwork(road, river, skip=[(100, 200)]).covered_m == pytest.approx(_LENGTH)
