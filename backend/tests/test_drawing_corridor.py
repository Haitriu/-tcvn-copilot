from io import BytesIO

import numpy as np
import pytest
import trimesh
from app.drawing.corridor import build_corridor
from app.drawing.geo import DEM, FakeDEM
from app.drawing.geometry import elev_at, point_at
from app.drawing.models import Superelevation
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.samples import DEFAULT_DIR


def test_corridor_round_trip() -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_mau.xml")
    data, rows = build_corridor(model, DEM())
    scene = trimesh.load(BytesIO(data), file_type="glb")
    assert set(scene.geometry) == {"mat_duong", "le", "dai_phan_cach", "taluy"}
    assert len({tuple(m.visual.vertex_colors[0]) for m in scene.geometry.values()}) == 4
    lon, lat, height = scene.metadata["origin"]
    assert (lon, lat) == pytest.approx((105.905, 20.60), abs=1e-6)
    vertices = scene.geometry["dai_phan_cach"].vertices
    for sta in (150, 845, 2500):
        xy = np.subtract(point_at(model, sta), point_at(model, 0))
        i = np.linalg.norm(vertices[:, :2] - xy, axis=1).argmin()
        assert vertices[i, :2] == pytest.approx(xy, abs=0.001)
        assert vertices[i, 2] + height == pytest.approx(elev_at(model, sta), abs=0.01)
    assert rows[0]["delta"] == pytest.approx(12 - rows[0]["dem"])
    assert rows[0]["left_toe"] is not None
    assert rows[-1]["sta"] == 5000
    assert any(row["sta"] == 802.5 for row in rows)


@pytest.mark.parametrize("ground", [None, 5, 20])
def test_slopes_and_missing_ground(ground: float | None) -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_mau.xml")
    data, rows = build_corridor(model, FakeDEM(ground) if ground else None, step=100)
    scene = trimesh.load(BytesIO(data), file_type="glb")
    edge = 2.5 + 2 * 3.75 + 3
    z = -0.02 * 2 * 3.75
    toe = scene.geometry["taluy"].vertices
    left = toe[(toe[:, 0] == 0) & (toe[:, 1] > edge)][0]
    if ground is None:
        assert rows[0]["delta"] is None and rows[0]["left_toe"] is None
        assert any("3 m" in w for w in model.source.warnings)
        assert left == pytest.approx([0, edge + 3, z - 2])
    else:
        width = abs(ground - 12 - z) * (1.5 if ground < 12 else 1)
        assert left == pytest.approx([0, edge + width, ground - 12], abs=0.005)


def test_interpolate_superelevation() -> None:
    model = parse_landxml(DEFAULT_DIR / "tuyen_mau.xml")
    model.alignment.superelevation = [
        Superelevation(sta=s, left_pct=v, right_pct=-v) for s, v in [(0, 2), (200, 6)]
    ]
    data, _ = build_corridor(model, step=100)
    vertices = trimesh.load(BytesIO(data), file_type="glb").geometry["mat_duong"].vertices
    for offset in (10, -10):
        z = vertices[(vertices[:, 0] == 100) & (vertices[:, 1] == offset), 2]
        assert z[0] == pytest.approx(8 + offset * 0.04)
