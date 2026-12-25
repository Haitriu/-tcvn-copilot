"""Mặt cắt dọc cầu. Đáp án: tính tay trên tuyến thẳng, và mặt cắt ngang tại cùng lý trình trên tuyến cong."""

import io

import ezdxf
import numpy as np
import pytest
from app.drawing.geometry import elev_at
from app.infra.bridge import BridgeBuildError, _frame
from app.infra.long_section import LongSection, _station_of, long_section
from app.infra.models import BoxShape, Foundation, PierCap, Piles
from app.infra.section import cross_section
from shapely.geometry import LineString, Polygon

from tests.test_infra_declare import _FORM, _SKETCH, _project, client  # noqa: F401 — fixture dùng chung
from tests.test_infra_section import _GROUND, _curved


def _heights(rings: list, at: float) -> list[tuple[float, float]]:
    """Các khoảng cao độ trên đường thẳng đứng tại một hoành độ, gộp mọi hình."""
    found = []
    for outline, holes in rings:
        hit = Polygon(outline, holes).intersection(LineString([(at, -500), (at, 500)]))
        found += [(g.bounds[1], g.bounds[3]) for g in getattr(hit, "geoms", [hit]) if g.length > 1e-6]
    return sorted(found)


def _detailed() -> tuple:
    _, road, bridge = _curved()
    foundation = Foundation(along=5, across=8, depth=1.5, cover=1, piles=Piles(rows=2, columns=3, spacing=2.5, diameter=1, length=12))
    piers = [p.model_copy(update={"footprint": (1.6, 1.6), "columns": 2, "spacing": 5.0, "cap": PierCap(along=2.2, across=9, depth=1.2),
                                  "foundation": foundation}) for p in bridge.piers]
    box = BoxShape(top_width=6, bottom_width=5, top_slab=0.25, edge_slab=0.2, bottom_slab=0.25, web=0.4)
    spans = [bridge.spans[0], bridge.spans[1].model_copy(update={"shape": box}), bridge.spans[2]]
    return road, bridge.model_copy(update={"piers": piers, "spans": spans})


@pytest.mark.parametrize("offset", [0.0, 2.5, -3.1])
def test_long_and_cross_sections_agree_on_a_curve(offset: float) -> None:
    """Hai mặt cắt gặp nhau trên một đường thẳng đứng, nên phải cắt cùng các khoảng cao độ."""
    road, bridge = _detailed()
    section = long_section(road, bridge, _GROUND, offset)
    a, kinds = bridge.sta_from, set()
    for sta in (a - 31.3, a - 1.2, a + 1.1, a + 17.7, a + 39.4, a + 41.03, a + 61.9, a + 84.6, a + 86.9, a + 119.3):
        cross = cross_section(road, sta, bridge, _GROUND)
        for kind in ("deck", "pier", "abutment", "approach", "footing", "pile"):
            expected = _heights([(b.outline, b.holes) for b in cross.bodies if b.kind == kind], offset)
            got = _heights([(b.outline, []) for b in section.bodies if b.kind == kind and b.cut], sta)
            assert len(got) == len(expected), (kind, sta - a)
            for g, e in zip(got, expected, strict=True):
                assert g == pytest.approx(e, abs=2e-3), (kind, sta - a)
            if got:
                kinds.add(kind)
    assert {"deck", "abutment", "approach", "footing"} <= kinds
    slabs = [b for b in section.bodies if b.label.startswith("Nhịp 2")]
    assert len(slabs) == (1 if offset == -3.1 else 2)  # trong hộp thì tách bản trên và bản đáy
    assert ("pier" in kinds) and (offset != 2.5 or "pile" in kinds)


@pytest.mark.parametrize("offset", [-3.1, 0.0, 2.5])
def test_surface_follows_the_tilted_road(offset: float) -> None:
    road, bridge = _detailed()
    section = long_section(road, bridge, None, offset)
    for sta in (bridge.sta_from, bridge.sta_from + 60, bridge.sta_to):
        strips = [(b.start, b.end) for b in cross_section(road, sta).surface]
        a, b = next((a, b) for a, b in strips if min(a[0], b[0]) <= offset <= max(a[0], b[0]))
        expected = a[1] + (b[1] - a[1]) * (offset - a[0]) / (b[0] - a[0])
        assert np.interp(sta, [p[0] for p in section.surface], [p[1] for p in section.surface]) == pytest.approx(expected, abs=1e-3)


def test_station_of_a_point_beside_a_curve() -> None:
    road, bridge = _detailed()
    sta = bridge.sta_from + 60
    center, _, right = _frame(road, sta)
    point = center + right * 9
    assert _station_of(road, (point[0], point[1]), sta + 2.5) == pytest.approx(sta, abs=1e-5)


def test_columns_beside_the_cut_are_shown_behind_it() -> None:
    road, bridge = _detailed()
    middle = long_section(road, bridge, _GROUND, 0)
    stems = [b for b in middle.bodies if b.label.endswith("thân")]
    assert [b.cut for b in stems] == [False, False] and all(b.area_m2 is None for b in stems)  # tim cầu đi giữa hai cột
    assert all(abs(max(p[0] for p in b.outline) - min(p[0] for p in b.outline) - 1.6) < 0.05 for b in stems)
    through = [b for b in long_section(road, bridge, _GROUND, 2.5).bodies if b.label.endswith("thân")]
    assert [b.cut for b in through] == [True, True]
    outside = [b for b in long_section(road, bridge, _GROUND, 4.2).bodies if b.label.endswith("thân")]
    assert outside == []  # cả hai cột nằm phía trước mặt cắt


def test_straight_bridge_matches_hand_numbers(client) -> None:  # noqa: F811
    path = _project(client, _SKETCH)
    query = {"structure": "C1", "ground_m": 6}
    assert client.get(path + "/bridge-section", params=query).status_code == 409
    assert client.post(path + "/infra/bridge", json=_FORM).status_code == 200
    body = LongSection.model_validate(client.get(path + "/bridge-section", params=query).json())
    first, second = body.spans[0], body.spans[1]
    assert first.sta_to == second.sta_from == 275
    # Bản 1,6 rồi 2,0 m; trụ 1 tại 275, dọc 2 m, từ nền 6 m lên đáy dầm dày hơn.
    pier = next(b for b in body.bodies if b.label.startswith("Trụ 1"))
    assert [p[0] for p in pier.outline] == pytest.approx([274, 276, 276, 274], abs=1e-3)
    top = np.interp(275, [p[0] for p in body.surface], [p[1] for p in body.surface])
    assert pier.outline[0][1] == pytest.approx(top - 2.0, abs=1e-3) and pier.outline[2][1] == 6
    for span, depth in ((first, 1.6), (second, 2.0)):
        stations = np.linspace(span.sta_from, span.sta_to, 201)
        lowest = min(np.interp(stations, [p[0] for p in body.surface], [p[1] for p in body.surface]))
        assert span.depth_m == depth and span.soffit_m == pytest.approx(lowest - depth, abs=1e-3)
        assert span.clear_m == pytest.approx(span.soffit_m - 6)
        deck = next(b for b in body.bodies if b.label.startswith(f"Nhịp {span.index}"))
        assert deck.area_m2 == pytest.approx((span.sta_to - span.sta_from) * depth)

    bare = client.get(path + "/bridge-section", params={"structure": "C1"}).json()
    assert {b["kind"] for b in bare["bodies"]} == {"deck"} and any("Thiếu cao độ" in w for w in bare["warnings"])
    assert all(s["clear_m"] is None for s in bare["spans"])
    assert client.get(path + "/bridge-section", params={"structure": "X"}).status_code == 404
    out = client.get(path + "/bridge-section", params={**query, "offset": 7})
    assert out.status_code == 422 and "ngoài mặt cầu" in out.json()["detail"]
    high = client.get(path + "/bridge-section", params={**query, "ground_m": 500})
    assert high.status_code == 422 and "Đất nền cao hơn" in high.json()["detail"]
    assert client.get(path + "/bridge-section", params={**query, "offset": "nan"}).status_code == 422

    drawing = ezdxf.read(io.StringIO(client.get(path + "/bridge-section.dxf", params=query).content.decode()))
    ring = drawing.modelspace().query('LWPOLYLINE[layer=="TRU"]').first
    assert drawing.units == 6 and ring.closed and max(p[0] for p in ring.get_points()) == pytest.approx(276, abs=1e-3)


def test_missing_sizes_are_reported_not_guessed() -> None:
    _, road, bridge = _curved()
    bare = bridge.model_copy(update={
        "spans": [s.model_copy(update={"deck_depth": None}) for s in bridge.spans],
        "piers": [p.model_copy(update={"footprint": None}) for p in bridge.piers],
        "abutments": [p.model_copy(update={"length": None}) for p in bridge.abutments], "approaches": []})
    section = long_section(road, bare, _GROUND)
    assert section.bodies == [] and sum("thiếu" in w for w in section.warnings) == 7
    assert section.surface[0] == pytest.approx((bridge.sta_from, elev_at(road, bridge.sta_from)), abs=1e-6)
    with pytest.raises(BridgeBuildError, match="ngoài tuyến"):
        long_section(road, bridge.model_copy(update={"approaches": [bridge.approaches[0].model_copy(update={"sta_from": -5000})]}))
