"""Dựng nháp cầu vượt từ một câu: đọc câu, tính trắc dọc và nối với tuyến, luật, cầu thật của hệ thống."""

from itertools import accumulate

import numpy as np
import pytest
from app.drawing.checks import run_checks
from app.drawing.geo import from_wgs84, to_wgs84
from app.drawing.geometry import elev_at
from app.drawing.models import Project
from app.drawing.rules import PACKS, load_rules
from app.drawing.sketch import build_sketch
from app.infra import router as infra_router
from app.infra.bridge import deck_points
from app.infra.brief import (
    SPEEDS,
    Brief,
    BriefFields,
    BriefRequest,
    ask_ai,
    make_plan,
    place_names,
    read_brief,
)
from app.infra.declare import declare
from app.infra.words import CommandError
from app.llm.base import FakeLLM, LLMError, LLMUnavailable
from fastapi.testclient import TestClient

from tests.conftest import login_headers
from tests.test_infra_declare import client  # noqa: F401 — fixture dùng chung

CRS = "EPSG:5897"
START = (105.8186, 21.0047)
FULL = "Vẽ cầu vượt 5 nhịp, nhịp giữa 50 m, nhịp biên 30 m, 4 làn xe, tĩnh không 4,75 m tại Ngã Tư Sở"


def _said(brief: Brief) -> dict:
    return {k: getattr(brief.fields, k) for k in brief.said}


@pytest.mark.parametrize(
    ("text", "said"),
    [
        (FULL, {"spans": [30, 30, 50, 30, 30], "lanes": 2, "clearance": 4.75}),
        ("cầu vượt 3 nhịp 30m, 2 làn mỗi chiều, tốc độ 60 km/h", {"spans": [30] * 3, "lanes": 2, "speed": 60}),
        ("cau vuot nhip 30+40+40+30, le 2 m, dai phan cach 1 m, do doc 5%",
         {"spans": [30, 40, 40, 30], "shoulder_width": 2, "median_width": 1, "grade_pct": 5}),
        ("cầu dài 170 m, dầm cao 1,8 m, cao độ nền 5 m, làn rộng 3,5 m",
         {"spans": [34] * 5, "deck_depth": 1.8, "ground_m": 5, "lane_width": 3.5}),
        ("cầu vượt 3 nhịp 30 m, bán kính cong 250 m", {"spans": [30] * 3, "radius": 250}),
        ("cầu vượt 3 nhịp 30 m, siêu cao 4%, đoạn nối siêu cao 40 m", {"spans": [30] * 3, "superelevation": 4, "runoff": 40}),
        ("cau vuot 3 nhip 30 m, ban kinh 120 m sieu cao 3,5 phan tram doan noi dai 30 m, do doc 5%",
         {"spans": [30] * 3, "radius": 120, "superelevation": 3.5, "runoff": 30, "grade_pct": 5}),
        ("Tôi muốn xây một cầu vượt năm nhịp, mỗi nhịp dài 35 mét và tĩnh không 475 cm", {"spans": [35] * 5, "clearance": 4.75}),
    ],
)
def test_sentence_gives_only_what_was_said(text: str, said: dict) -> None:
    brief = read_brief(text)
    assert _said(brief) == said
    assert brief.unread == [] and brief.by == "rules"


def test_place_is_kept_for_the_user_and_clearance_is_never_guessed() -> None:
    brief = read_brief("xây cầu vượt bắc qua 1 đoạn đường từ Láng qua Nguyễn Trãi")
    assert brief.place == "bắc qua 1 đoạn đường từ Láng qua Nguyễn Trãi"
    assert brief.said == [] and brief.unread == [] and brief.fields.clearance is None
    assert brief.names == ["đường Láng", "đường Nguyễn Trãi"]
    assert read_brief(FULL).place == "tại Ngã Tư Sở"
    assert read_brief(FULL).names == ["Ngã Tư Sở"]


@pytest.mark.parametrize(
    ("place", "names"),
    [
        ("", []),
        ("Từ Láng qua Nguyễn Trãi", ["đường Láng", "đường Nguyễn Trãi"]),
        ("tại Bắc Từ Liêm", ["Bắc Từ Liêm"]),
        ("qua đường Láng", ["đường Láng"]),
        ("bắc qua Nguyễn Trãi", ["đường Nguyễn Trãi"]),
        ("bắc qua sông Tô Lịch", ["sông Tô Lịch"]),
        ("từ phố Huế đến Hồ Gươm", ["phố Huế", "Hồ Gươm"]),
        ("tại ngã tư Láng và Nguyễn Trãi", ["đường Láng", "đường Nguyễn Trãi"]),
        ("tại nút giao Mai Dịch", ["nút giao Mai Dịch"]),
        ("đoạn đường Trường Chinh giao với Tôn Thất Tùng", ["đường Trường Chinh", "đường Tôn Thất Tùng"]),
        ("tu Lang den Nguyen Trai", ["đường Lang", "đường Nguyen Trai"]),
        ("bắc qua một đoạn đường", []),
    ],
)
def test_place_is_split_into_searchable_names(place: str, names: list[str]) -> None:
    assert place_names(place) == names


@pytest.mark.parametrize("text", ["cầu vượt đẹp như cầu Rồng", "3 nhịp 30 m sơn màu 5", "cầu vượt có 7 trụ"])
def test_unknown_parts_are_listed(text: str) -> None:
    assert read_brief(text).unread == [text]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("cầu vượt 3 làn", "2 làn mỗi chiều"),
        ("vẽ nhà phố 2 tầng", "mới dựng được cầu vượt"),
        ("cầu vượt 4 nhịp, nhịp giữa 50 m", "không có nhịp giữa"),
        ("cầu vượt 3 nhịp 30 m, cầu dài 100 m", "khác chiều dài cầu 100 m"),
        ("cầu vượt 2 nhịp 30+30+30", "liệt kê 3 chiều dài"),
        ("cầu vượt tốc độ 45", "20, 30, 40"),
        ("cầu vượt 2 nhịp 300 m", "từ 5 đến 200 m"),
        ("cầu vượt tĩnh không 90 m", "Tĩnh không không được quá 30"),
        ("tĩnh không 4,5 m, tĩnh không 5 m", "hai giá trị khác nhau"),
    ],
)
def test_contradictions_are_explained(text: str, message: str) -> None:
    with pytest.raises(CommandError) as error:
        read_brief(text)
    assert message in str(error.value)


def _request(length: float | None = None, **fields: object) -> BriefRequest:
    base = read_brief(FULL).fields.model_dump() | fields
    points = []
    if length:
        x, y = from_wgs84(CRS, START)
        points = [START, to_wgs84(CRS, (x + length * 0.6, y - length * 0.8))]
    return BriefRequest(fields=BriefFields.model_validate(base), crs=CRS, points=points)


CASES = [
    *({"speed": v, "lane_width": 3.75, "grade_pct": 4} for v in SPEEDS),
    {"spans": [40] * 10},  # cầu dài: mặt cầu phải có đoạn bằng, nếu không hai mố chìm xuống đất
    {"spans": [10], "clearance": 2, "deck_depth": 0.5},  # cầu thấp: chiều dài đoạn dốc tối thiểu quyết định
    {"spans": [30] * 5, "clearance": 2.5},  # mố còn nằm trên dốc nhưng quá sát đất
    {"spans": [60, 30, 30]},  # nhịp chính ở đầu cầu
    {"spans": [90], "clearance": 5, "deck_depth": 4.2, "grade_pct": 6},
    {"spans": [20], "clearance": 2.5, "ground_m": -3, "shoulder_width": 2, "median_width": 1},
]


@pytest.mark.parametrize("fields", CASES, ids=str)
def test_draft_keeps_clearance_and_vertical_rules(fields: dict) -> None:
    needed = make_plan(_request(**fields)).needed_m
    request = _request(needed + 0.5, **fields)
    plan, f = make_plan(request), request.fields
    assert plan.needed_m == needed and plan.sketch and plan.bridge
    road = build_sketch(plan.sketch, Project(name="t", crs=CRS, design_speed_kmh=f.speed, road_class="do_thi", terrain="dong_bang"))
    rules = load_rules(PACKS["do_thi"], allow_unverified=True)
    assert [v.rule_id for v in run_checks(road, rules, allow_unverified=True) if v.rule_id[0] in "VHX"] == []

    infra, build = declare(road, plan.bridge, note="t")
    ends = list(accumulate(f.spans, initial=plan.bridge.sta_from))
    main = max(range(len(f.spans)), key=lambda i: f.spans[i] - abs(i - (len(f.spans) - 1) / 2) / 1000)
    under = [elev_at(road, ends[main] + f.spans[main] * i / 40) - f.deck_depth - f.ground_m for i in range(41)]
    assert min(under) >= f.clearance - 1e-6
    assert min(under) < f.clearance + 0.05, "không nâng cầu cao hơn cần thiết"
    assert max(elev_at(road, s) for s in ends) <= plan.crest_m + 0.02
    for end in (ends[0], ends[-1]):
        assert elev_at(road, end) - f.deck_depth >= f.ground_m + 1 - 1e-6
    assert plan.grade_pct <= f.grade_pct
    assert infra.structures and build


def _bent(*moves: tuple[float, float], **fields: object) -> BriefRequest:
    """Tuyến qua các điểm cách nhau (Đông, Bắc) mét."""
    x, y = from_wgs84(CRS, START)
    points = [START]
    for dx, dy in moves:
        x, y = x + dx, y + dy
        points.append(to_wgs84(CRS, (x, y)))
    return _request(**fields).model_copy(update={"points": points})


@pytest.mark.parametrize("speed", SPEEDS)
@pytest.mark.parametrize("moves", [((700, 0), (650, 250)), ((600, 0), (500, 200), (700, -100)), ((900, 0), (900, 40))], ids=["ngoặt", "chữ S", "hơi lệch"])
def test_bends_get_curves_that_pass_the_rules(speed: int, moves: tuple) -> None:
    request = _bent(*moves, speed=speed, lane_width=3.75, grade_pct=4)
    plan = make_plan(request)
    assert plan.sketch and plan.bridge and len(plan.curves) == len(moves) - 1
    road = build_sketch(plan.sketch, Project(name="t", crs=CRS, design_speed_kmh=speed, road_class="do_thi", terrain="dong_bang"))
    rules = load_rules(PACKS["do_thi"], allow_unverified=True)
    assert [v.rule_id for v in run_checks(road, rules, allow_unverified=True) if v.rule_id[0] in "VHX"] == []
    assert not any("gãy góc" in w for w in road.source.warnings)
    last = road.alignment.horizontal[-1]
    assert plan.length_m == pytest.approx(last.sta_start + last.length, abs=0.1)
    needs_tilt = min(c.radius for c in plan.curves) < {r.check: r for r in rules}["superelevation"].thresholds[str(speed)]["for_radius"]
    assert bool(plan.notes) == needs_tilt
    declare(road, plan.bridge, note="t")


def test_radius_is_as_large_as_the_bend_allows() -> None:
    wide = make_plan(_bent((700, 0), (650, 250))).curves[0]
    assert wide.radius == 600 and wide.spiral == 0, "đủ chỗ thì dùng mức không cần siêu cao"
    tight = make_plan(_bent((300, 0), (0, 400))).curves[0]  # góc vuông: tiếp tuyến dài bằng bán kính, chừa 5 m
    assert tight.radius == 295
    said = make_plan(_bent((300, 0), (0, 400), radius=120))
    assert said.curves[0].radius == 120 and "siêu cao" in said.notes[0]


@pytest.mark.parametrize(
    ("moves", "fields", "message"),
    [
        (((300, 0), (0, 40)), {}, "Chỗ ngoặt thứ 1 không đủ chỗ cho bán kính tối thiểu 60 m"),
        (((300, 0), (0, 400)), {"radius": 500}, "bán kính 500 m đã nói, chỉ vừa khoảng 295 m"),
        (((300, 0), (-290, 20)), {}, "quay đầu"),
    ],
)
def test_impossible_bends_are_explained(moves: tuple, fields: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        make_plan(_bent(*moves, **fields))


TIGHT = ((300, 0), (0, 400))


@pytest.mark.parametrize("fields", [
    {"radius": 200, "superelevation": 6, "runoff": 40},
    {"radius": 120, "superelevation": 4, "runoff": 50, "median_width": 1, "shoulder_width": 1},
    {"superelevation": 5, "speed": 60, "lane_width": 3.75},  # có chuyển tiếp nên không cần chiều dài đoạn nối
    {"radius": 60, "superelevation": 6, "runoff": 20, "spans": [30, 40, 30]},  # cong ngắn: cầu dài hơn đường cong
    {"radius": 200, "superelevation": 6, "runoff": 40, "spans": [30] * 5, "clearance": 3},  # mố sát đất vì mặt cầu nghiêng
], ids=str)
def test_tilted_deck_keeps_clearance_under_its_low_edge(fields: dict) -> None:
    moves = ((900, 0), (300, 850)) if fields.get("speed") == 60 else ((420, 0), (0, 420))
    request = _bent(*moves, **fields)
    plan, f = make_plan(request), request.fields
    assert plan.sketch and plan.bridge and plan.notes == [] and plan.curves[0].superelevation == f.superelevation
    road = build_sketch(plan.sketch, Project(name="t", crs=CRS, design_speed_kmh=f.speed, road_class="do_thi", terrain="dong_bang"))
    rules = load_rules(PACKS["do_thi"], allow_unverified=True)
    found = [v.rule_id for v in run_checks(road, rules, allow_unverified=True) if v.rule_id[0] in "VHX"]
    assert found == [] and road.alignment.superelevation
    declare(road, plan.bridge, note="t")
    ends = list(accumulate(f.spans, initial=plan.bridge.sta_from))
    main = max(range(len(f.spans)), key=lambda i: f.spans[i] - abs(i - (len(f.spans) - 1) / 2) / 1000)
    # Đo trên mặt cắt thật của bản mặt cầu, không dùng lại công thức của bản nháp.
    lowest = min(float(p[2]) for i in range(41) for p in deck_points(road, ends[main] + f.spans[main] * i / 40, f.deck_depth, None)[2])
    assert f.clearance - 1e-6 <= lowest - f.ground_m < f.clearance + 0.12
    low = {s: min(float(p[2]) for p in deck_points(road, s, f.deck_depth, None)[2]) for s in (*ends, *np.linspace(0, plan.length_m - 1, 200))}
    assert min(low[ends[0]], low[ends[-1]]) >= f.ground_m + 1 - 1e-6, "mép thấp ở mố không chìm xuống đất"
    assert min(low.values()) + f.deck_depth >= f.ground_m + 0.5 - 1e-6, "mép thấp của nền đường vẫn cao hơn đất"
    flat = make_plan(_bent(*moves, **{**fields, "superelevation": None, "runoff": None}))
    assert plan.crest_m > flat.crest_m + 0.2 and flat.notes


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"radius": 200, "superelevation": 4}, "Chỗ ngoặt thứ 1 không có chuyển tiếp. Hãy nhập chiều dài đoạn nối"),
        ({"radius": 200, "runoff": 40}, "chưa có siêu cao"),
        ({"radius": 60, "superelevation": 4, "runoff": 100}, "đoạn nối siêu cao 100 m dài hơn đường cong 94.2 m"),
        ({"radius": 290, "superelevation": 4, "runoff": 40}, "290 m đã nói kèm đoạn nối siêu cao, chỉ vừa khoảng 275 m"),
    ],
)
def test_superelevation_problems_are_explained(fields: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        make_plan(_bent(*TIGHT, **fields))


def test_superelevation_only_goes_where_it_is_needed() -> None:
    fit = make_plan(_bent(*TIGHT, superelevation=4, runoff=40)).curves[0]
    assert (fit.radius, fit.superelevation, fit.runoff) == (275, 4, 40), "bán kính nhường chỗ cho nửa đoạn nối"
    wide = make_plan(_bent((700, 0), (650, 250), superelevation=4, runoff=40))
    assert wide.curves[0].superelevation is None and "chưa được dùng" in wide.notes[0]
    fast = make_plan(_bent((900, 0), (300, 850), superelevation=4, runoff=40, speed=60))
    assert fast.curves[0].runoff is None and "trùng với chuyển tiếp" in fast.notes[0]


def test_short_route_only_reports_the_length() -> None:
    plan = make_plan(_request(200))
    assert plan.length_m == pytest.approx(200, abs=0.1) and plan.needed_m > 400
    assert plan.sketch is None and plan.bridge is None


def test_ai_adds_only_numbers_written_in_the_sentence() -> None:
    text = "cầu vượt 3 nhịp 30 m, xe chạy vù vù cỡ 60"
    first = read_brief(text)
    assert first.unread == ["xe chạy vù vù cỡ 60"]
    llm = FakeLLM(responses=['{"speed": 60, "spans": [99], "clearance": 4.75}'])
    brief = ask_ai(llm, text, first, model="m")
    assert brief.by == "ai" and brief.fields.speed == 60
    assert brief.fields.spans == [30, 30, 30], "số người dùng đã nói rõ không bị AI thay"
    assert brief.fields.clearance is None, "số không có trong câu bị bỏ"
    assert ask_ai(FakeLLM(responses=["{}"]), text, first, model="m") == first
    with pytest.raises(LLMError):
        ask_ai(FakeLLM(responses=["x", '{"id": 1}']), text, first, model="m")


def test_brief_api(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    client.headers.update(login_headers(client, "ky-su"))
    brief = client.post("/drawing/brief", json={"text": FULL}).json()
    body = {"fields": brief["fields"], "crs": CRS}
    needed = client.post("/drawing/brief/plan", json=body).json()["needed_m"]
    points = _request(needed + 20).model_dump()["points"]
    plan = client.post("/drawing/brief/plan", json={**body, "points": points}).json()
    project = client.post("/drawing/projects", json={
        "name": "Câu", "crs": CRS, "design_speed_kmh": 40, "terrain": "dong_bang", "road_class": "do_thi"}).json()["id"]
    path = f"/drawing/projects/{project}"
    assert client.post(path + "/sketch", json=plan["sketch"]).status_code == 200
    client.post(path + "/process")
    saved = client.post(path + "/infra/bridge", json=plan["bridge"])
    assert saved.status_code == 200, saved.text

    assert client.post("/drawing/brief", json={"text": "cầu vượt 3 làn"}).status_code == 422
    for change in ({"fields": {**brief["fields"], "clearance": None}}, {"crs": "EPSG:4326", "points": points},
                   {"points": [[2.3, 48.8], [2.4, 48.8]]}):
        assert client.post("/drawing/brief/plan", json={**body, **change}).status_code == 422

    class Broken:
        def generate(self, *args: object, **kwargs: object) -> object:
            raise LLMUnavailable("hết hạn mức")

    monkeypatch.setattr(infra_router, "provider_for", lambda *a: Broken())
    reply = client.post("/drawing/brief", json={"text": "cầu vượt đẹp như cầu Rồng"})
    assert reply.status_code == 200 and reply.json()["unread"]
