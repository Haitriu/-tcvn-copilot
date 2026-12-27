"""Các lỗi tìm ra khi rà phần tìm phương án: áp dụng xong phải dựng được, đúng thứ đã hiện, rẻ hơn thật."""

import pytest
from app.core.config import Settings
from app.drawing import pipeline
from app.drawing.geometry import elev_at
from app.drawing.models import Superelevation, VerticalPoint
from app.drawing.optimize import Bounds, _to_ends, search
from app.drawing.rules import load_rules
from app.drawing.variants_router import Prices, VariantRequest, _cost, _propose
from app.infra.hold import HeldBridge
from fastapi.testclient import TestClient

from tests.test_drawing_optimize import DEFAULT_DIR, _sample, _synthetic
from tests.test_infra_declare import client  # noqa: F401 — fixture dùng chung

PRICES = Prices(cut=80_000, fill=120_000)


def _upload(client: TestClient) -> str:  # noqa: F811
    key = client.post("/drawing/projects", json=_sample().project.model_dump()).json()["id"]
    data = (DEFAULT_DIR / "tuyen_mau.xml").read_bytes()
    assert client.post(f"/drawing/projects/{key}/files", files={"file": ("t.xml", data)}).status_code == 200
    return key


def test_applied_horizontal_variant_can_be_processed(client: TestClient, settings: Settings) -> None:  # noqa: F811
    key = _upload(client)
    root, request = f"/drawing/projects/{key}", {"budget": 400, "bounds": {"ip_shift_max_m": 100}}
    found = client.post(f"{root}/variants", json=request).json()
    first = found["variants"][0]
    assert first["length_after_m"] != first["length_before_m"]
    body = {"revision": found["revision"], "rank": 1, "request": request, "digest": found["digest"]}
    applied = client.post(f"{root}/variants/apply", json=body)
    assert applied.status_code == 201, applied.text
    store = pipeline.LocalStorage(settings.data_dir / "drawing")
    result = pipeline.process_project(store, key, applied.json()["revision"])
    assert len([v for v in result.violations if not v.rule_id.startswith("G-")]) == first["fail_count_after"]


def test_changed_settings_refuse_the_old_variant(client: TestClient) -> None:  # noqa: F811
    key = _upload(client)
    root, request = f"/drawing/projects/{key}", {"budget": 60}
    found = client.post(f"{root}/variants", json=request).json()
    body = {"revision": found["revision"], "rank": 1, "request": request, "digest": found["digest"]}
    project = _sample().project
    changed = client.put(f"{root}/settings", json={
        "design_speed_kmh": 80, "road_class": project.road_class, "terrain": project.terrain, "surface": None, "street": None})
    assert changed.status_code == 200, changed.text
    refused = client.post(f"{root}/variants/apply", json=body)
    assert refused.status_code == 409 and "Hãy tìm lại" in refused.json()["detail"]


def test_ends_are_mapped_exactly_and_overrun_keeps_its_distance() -> None:
    old = _sample()
    new = old.model_copy(deep=True)
    new.alignment.horizontal[-1].length -= 7
    end = old.alignment.horizontal[-1].sta_start + old.alignment.horizontal[-1].length
    mapping = _to_ends(lambda s: s - 7 - 1e-9 if s > 2000 else s, old, new)
    assert mapping(end) == end - 7 and mapping(end - 1e-7) == end - 7 and mapping(end + 100) == pytest.approx(end + 93)
    assert mapping(old.alignment.start_station - 30) == new.alignment.start_station - 30
    assert mapping(old.alignment.start_station) == new.alignment.start_station and mapping(1000) == 1000


def test_prices_do_not_hide_the_best_repair(settings: Settings) -> None:
    model = _sample()
    ask = {"budget": 400, "bounds": Bounds(ip_shift_max_m=100)}
    plain = _propose(settings, model, VariantRequest(**ask), None, [])
    priced = _propose(settings, model, VariantRequest(**ask, prices=PRICES), None, [])
    assert priced.variants[0].score_after <= plain.variants[0].score_after


def test_cheaper_only_by_the_coarse_measure_is_dropped() -> None:
    model, rules = _sample("tuyen_sach.xml"), load_rules(allow_unverified=True)

    def coarse(m) -> float:
        return 100.0 if m is model else 90.0 - 1e-3 * m.alignment.vertical[1].elev

    assert search(model, rules, budget=40, cost=coarse).variants
    assert not search(model, rules, budget=40, cost=coarse, fine_cost=lambda m: 100.0 if m is model else 99.5).variants
    kept = search(model, rules, budget=40, cost=coarse, fine_cost=lambda m: 100.0 if m is model else 95.0).variants
    assert kept and "giảm khoảng 5%" in kept[0].explanation


def test_reported_saving_matches_the_result_table(settings: Settings) -> None:
    model = _sample("tuyen_sach.xml")
    found = _propose(settings, model, VariantRequest(budget=60, prices=PRICES, bounds=Bounds(pvi_elev_delta_max_m=3)), None, [])
    table = _cost(settings, model, PRICES, [], fine=True)
    percent = (table(model) - table(found.variants[0].model)) / table(model) * 100
    assert percent >= 1 and f"giảm khoảng {percent:.0f}%" in found.variants[0].explanation


def _tilted():
    """Đường cong trái R 300 có đoạn nối siêu cao kết thúc sát trước cầu."""
    model = _synthetic()
    rows = [(0, -2, -2), (970, -2, -2), (1030, -6, 6), (1150, -6, 6), (1210, -2, -2), (5000, -2, -2)]
    model.alignment.superelevation = [Superelevation(sta=a, left_pct=b, right_pct=c) for a, b, c in rows]
    pvis = [(0, 12, None), (600, 18, 200), (2500, 18, 200), (3800, 11, 200), (5000, 2, None)]
    model.alignment.vertical = [VerticalPoint(sta=a, elev=b, curve_length=c) for a, b, c in pvis]
    return model


def test_held_bridge_keeps_its_cross_slope(settings: Settings) -> None:
    model = _tilted()
    bridge = HeldBridge("C1", model, 1248, 1228, 1368)
    request = VariantRequest(budget=150, prices=PRICES, bounds=Bounds(pvi_elev_delta_max_m=5))
    found = _propose(settings, model, request, "rev", [bridge])
    assert found.variants
    assert all(max(bridge.drift(v.model)) < 0.02 for v in found.variants)
    # Nghiêng mặt cầu mà tim đứng yên thì vẫn phải báo.
    tilted = model.model_copy(deep=True)
    tilted.alignment.superelevation[-2].right_pct = 2
    assert elev_at(tilted, 1300) == elev_at(model, 1300) and bridge.drift(tilted)[1] > 0.1
