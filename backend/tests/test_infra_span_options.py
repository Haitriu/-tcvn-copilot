"""Thử cách chia nhịp (CCR-022): giữ hai đầu cầu, không trụ trong lòng đường, khối lượng đúng bằng bản dựng 3D."""

from copy import deepcopy
from itertools import accumulate, pairwise

import pytest
from app.drawing.geometry import elev_at
from app.infra import span_options
from app.infra.bridge import BridgeBuildError
from app.infra.declare import BridgeForm
from app.infra.span_options import SpanOptions, SpanOptionsRequest, find_layouts
from fastapi.testclient import TestClient

from tests.test_infra_declare import _SKETCH, _project, client  # noqa: F401 — fixture dùng chung
from tests.test_infra_shape import BEAMS, BOX, DETAIL, _built, _road

START, TOTAL, CAP = 245.0, 110.0, 1.8


def _form(**changes: object) -> dict:
    form = deepcopy(DETAIL) | changes
    for span in form["spans"]:
        span["shape"] = BOX
    return form


def _find(form: dict | None = None, *, sta: float = 300, width: float = 24, depth: float = 2.0, wall: float | None = None) -> SpanOptions:
    request = SpanOptionsRequest(form=BridgeForm.model_validate(form or _form()), clear_sta=sta, clear_width=width, depth_max=depth, wall_max=wall)
    return find_layouts(_road(), request)


def _volumes(form: dict) -> dict[str, float]:
    total = dict.fromkeys(("deck", "body", "pile", "barrier", "approach"), 0.0)
    for piece in _built(form)[2].pieces:
        total[{"pier": "body", "abutment": "body", "footing": "body"}.get(piece.kind, piece.kind)] += piece.mesh.volume
    return total


def _applied(option: span_options.SpanLayout) -> dict:
    form = _form()
    form["spans"] = [{"length": s, "deck_depth": d, "girder_type": "Dầm hộp", "shape": BOX} for s, d in zip(option.spans, option.depths, strict=True)]
    form["sta_from"] = option.sta_from
    form["approach_start"]["length"], form["approach_end"]["length"] = option.approach_start_m, option.approach_end_m
    form["pier"]["foundation"]["piles"] = form["pier"]["foundation"]["piles"] | {"length": option.pier_pile_m}
    form["abutment"]["foundation"]["piles"] = form["abutment"]["foundation"]["piles"] | {"length": option.abutment_pile_m}
    return form


def test_layouts_keep_the_ends_and_the_road_below_clear() -> None:
    found = _find()
    assert found.current.spans == [30, 50, 30] and len(found.options) > 5
    assert len({tuple(o.spans) for o in found.options}) == len(found.options)
    for option in found.options:
        assert sum(option.spans) == pytest.approx(TOTAL, abs=1e-6) and min(option.spans) >= 10 - 1e-9
        assert option.spans != found.current.spans and max(option.depths) <= 2.0
        for joint in list(accumulate(option.spans))[:-1]:  # cả bề dày xà mũ nằm ngoài lòng đường 288 tới 312
            assert START + joint + CAP / 2 <= 288 + 1e-6 or START + joint - CAP / 2 >= 312 - 1e-6


def test_volumes_are_those_of_the_3d_model_after_applying() -> None:
    found = _find()
    assert found.current.volumes == pytest.approx(_volumes(_form()), abs=0.002)
    for option in (found.options[0], max(found.options, key=lambda o: o.abutment_pile_m)):
        assert option.volumes == pytest.approx(_volumes(_applied(option)), abs=0.002)


def test_depth_follows_the_users_own_spans() -> None:
    for option in _find(depth=3.0).options:
        for length, depth in zip(option.spans, option.depths, strict=True):
            wanted = 1.6 if length <= 30 else 1.6 + 0.4 * (length - 30) / 20 if length <= 50 else length * 2 / 50
            assert wanted - 1e-6 <= depth < wanted + 0.05  # làm tròn lên 5 cm


def test_longer_span_needs_the_users_permission_and_longer_piles() -> None:
    assert max(max(o.spans) for o in _find(depth=2.0).options) <= 50
    longest = max(_find(depth=3.0).options, key=lambda o: max(o.spans))
    assert max(longest.spans) > 70 and longest.pier_pile_m > 20
    decks = [p.mesh.volume for p in _built(_applied(longest))[2].pieces if p.kind == "deck"]
    before = [p.mesh.volume for p in _built(_form())[2].pieces if p.kind == "deck"]
    heavier = max(map(sum, pairwise(decks))) / max(map(sum, pairwise(before)))
    assert 20 * heavier <= longest.pier_pile_m < 20 * heavier + 0.5
    # Nhịp ngắn hơn thì không bớt cọc.
    assert all(o.pier_pile_m >= 20 and o.abutment_pile_m >= 20 for o in _find().options)


def test_declared_depth_off_the_5_cm_grid_is_accepted() -> None:
    form = _form()
    for span in form["spans"]:
        span["deck_depth"] = 1.62
    found = _find(form, depth=1.62)
    assert found.options and {d for o in found.options for d in o.depths} == {1.62}
    form["spans"][1]["deck_depth"] = 2.02
    assert max(max(o.spans) for o in _find(form, depth=2.02).options) == 50


def test_longer_span_never_gets_a_shallower_girder() -> None:
    form = _form()
    for span, depth in zip(form["spans"], (2.2, 2.0, 2.2), strict=True):  # nhịp 30 m đang khai dầm cao hơn nhịp 50 m
        span["deck_depth"] = depth
    assert all(d == pytest.approx(2.2) for o in _find(form, depth=2.2).options for d in o.depths)


def test_abutment_piles_follow_the_heavier_end() -> None:
    form = _form()
    form["spans"] = [form["spans"][0] | {"length": n} for n in (20, 50, 40)]
    found = _find(form, sta=290)
    decks = [p.mesh.volume for p in _built(form)[2].pieces if p.kind == "deck"]
    for option in found.options:
        ends = [p.mesh.volume for p in _built(_applied(option))[2].pieces if p.kind == "deck"]
        grown = 20 * max(1, max(ends[0], ends[-1]) / max(decks[0], decks[-1]))
        assert grown - 1e-6 <= option.abutment_pile_m < grown + 0.5


def test_off_centre_road_gives_unequal_sides() -> None:
    found = _find(sta=270, width=20)
    assert any(o.spans[0] != o.spans[-1] for o in found.options)
    for option in found.options:
        assert not any(260 - CAP / 2 + 1e-6 < START + j < 280 + CAP / 2 - 1e-6 for j in list(accumulate(option.spans))[:-1])


@pytest.mark.parametrize(("change", "message"), [
    ({"sta": 250}, "nằm ngoài cầu"), ({"depth": 1.0}, "thấp hơn mọi dầm"), ({"form": _form(pier=None)}, "khai báo trụ trước"),
    ({"form": _form(id="")}, "thiếu mã cầu"), ({"form": _form(ground_m=None)}, "cao độ nền"),
])
def test_bad_input_is_explained(change: dict, message: str) -> None:
    with pytest.raises(BridgeBuildError, match=message):
        _find(**change)


def test_notes_say_what_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    form = _form()
    form["spans"][0]["shape"] = BEAMS
    form["pier"]["foundation"] = None
    notes = " ".join(_find(form).notes)
    assert "nhiều loại dầm" in notes and "Chưa khai cọc cho trụ" in notes and "Chưa kiểm khả năng chịu lực" in notes
    assert "mới thử" not in notes
    monkeypatch.setattr(span_options, "LIMIT", 3)
    few = _find()
    assert len(few.options) == 3 and "mới thử 3 cách" in " ".join(few.notes)


def test_shorter_bridge_keeps_the_far_ends_and_the_road_clear() -> None:
    found = _find(wall=6.5)
    short = [o for o in found.options if sum(o.spans) < TOTAL - 1e-6]
    assert short and any(sum(o.spans) == pytest.approx(TOTAL) for o in found.options)
    road = _road()
    for o in short:
        end = o.sta_from + sum(o.spans)
        assert (o.sta_from - o.approach_start_m, end + o.approach_end_m) == pytest.approx((START - 60, START + TOTAL + 60), abs=1e-6)
        assert found.current.wall_m <= o.wall_m <= 6.5
        assert o.wall_m == pytest.approx(max(elev_at(road, o.sta_from), elev_at(road, end)) - 6, abs=0.006)
        assert o.sta_from + 2 <= 288 and end - 2 >= 312  # mố dài 4 m không lấn vào đường
        for joint in list(accumulate(o.spans))[:-1]:
            assert o.sta_from + joint + CAP / 2 <= 288 + 1e-6 or o.sta_from + joint - CAP / 2 >= 312 - 1e-6
    # Nhịp chính ngắn nhất ôm sát lòng đường cộng xà mũ, làm tròn nửa mét: 287 tới 313.
    joints = [[o.sta_from + j for j in accumulate(o.spans, initial=0)] for o in short]
    assert any(287 in j and 313 in j for j in joints)
    # Khối lượng báo trước vẫn đúng bằng bản dựng lại, kể cả lan can và cọc suy theo tỉ lệ.
    for o in (min(short, key=lambda o: sum(o.spans)), max(short, key=lambda o: o.abutment_pile_m + o.pier_pile_m)):
        assert o.volumes == pytest.approx(_volumes(_applied(o)), abs=0.002)
    assert "đắp cao và dài hơn" in " ".join(found.notes)


def test_too_tall_wall_gives_a_longer_bridge() -> None:
    now = _find().current
    limit = now.wall_m - 1
    found = _find(wall=limit)
    road, joined = _road(), " ".join(found.notes)
    assert found.options and "kéo dài ra" in joined and "ngắn hơn" not in joined.lower().replace("ngắn hơn thì không giảm", "")
    for o in found.options:
        end = o.sta_from + sum(o.spans)
        assert sum(o.spans) > TOTAL + 1 and o.wall_m <= limit + 0.006
        assert (o.sta_from - o.approach_start_m, end + o.approach_end_m) == pytest.approx((START - 60, START + TOTAL + 60), abs=1e-6)
        # Dài vừa đủ: lùi vào nửa mét ở đầu cao hơn thì khối đắp lại vượt mức.
        assert max(elev_at(road, o.sta_from + 0.5), elev_at(road, end - 0.5)) - 6 > limit
        for joint in list(accumulate(o.spans))[:-1]:
            assert o.sta_from + joint + CAP / 2 <= 288 + 1e-6 or o.sta_from + joint - CAP / 2 >= 312 - 1e-6
    longest = max(found.options, key=lambda o: o.pier_pile_m)
    assert longest.volumes == pytest.approx(_volumes(_applied(longest)), abs=0.002)


def test_one_tall_end_moves_out_while_the_other_may_move_in() -> None:
    form, road = _form(sta_from=START - 20), _road()
    low, high = (elev_at(road, s) - 6 for s in (START - 20, START - 20 + TOTAL))
    limit = high - 0.5
    assert low < limit
    found = _find(form, wall=limit)
    assert all(o.wall_m <= limit + 0.006 for o in found.options)
    ends = [(o.sta_from, o.sta_from + sum(o.spans)) for o in found.options]
    assert min(b for _, b in ends) > START - 20 + TOTAL + 1 and max(a for a, _ in ends) > START - 20


def test_wall_that_cannot_be_lowered_is_said_not_hidden() -> None:
    for form, wall in ((_form(), 0.01), (_form(approach_start=None), 1.0)):
        found = _find(form, wall=wall)
        assert "Không hạ được khối đắp" in " ".join(found.notes)
        assert {round(sum(o.spans), 2) for o in found.options} == {TOTAL}


def test_tall_wall_stops_at_the_road_below() -> None:
    ends = [(o.sta_from, o.sta_from + sum(o.spans)) for o in _find(wall=20).options]
    assert max(a for a, _ in ends) == pytest.approx(286) and min(b for _, b in ends) == pytest.approx(314)


def test_end_without_an_approach_does_not_move() -> None:
    options = _find(_form(approach_start=None), wall=6.5).options
    assert {o.sta_from for o in options} == {START} and any(sum(o.spans) < TOTAL - 1 for o in options)
    none = _find(_form(approach_start=None, approach_end=None), wall=6.5)
    assert {round(sum(o.spans), 2) for o in none.options} == {TOTAL} and "Chưa thử được cầu ngắn hơn" in " ".join(none.notes)
    assert "cầu ngắn hơn" not in " ".join(_find().notes).lower()


def test_api_saves_nothing(client: TestClient) -> None:  # noqa: F811
    path = _project(client, _SKETCH) + "/infra/bridge"
    body = {"form": _form(), "clear_sta": 300, "clear_width": 24, "depth_max": 2}
    reply = client.post(path + "/spans", json=body)
    assert reply.status_code == 200, reply.text
    assert reply.json()["options"] and client.get(path).json()["bridges"] == []
    assert client.post(path + "/spans", json=body | {"clear_sta": 0}).status_code == 422
    client.headers.pop("Authorization")
    assert client.post(path + "/spans", json=body).status_code == 401
