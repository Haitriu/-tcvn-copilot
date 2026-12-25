"""Xưởng 3D: bản xem từng bộ phận, ước tính uốn (so công thức sức bền), sửa bằng lời và xuất tệp."""

import base64
import io
import json
import re
import zipfile
from copy import deepcopy
from xml.etree import ElementTree

import numpy as np
import pytest
import trimesh
from app.drawing.parsers.ifc import parse_ifc
from app.drawing.samples import build_model
from app.infra import router as infra_router
from app.infra.bridge import bridge_meshes
from app.infra.declare import BridgeForm, declare
from app.infra.export import to_3mf, to_step, to_stl
from app.infra.models import BoxShape
from app.infra.shape import girder_rings, section_properties
from app.infra.strength import StrengthInput, estimate
from app.infra.words import CommandError, ask_ai, read_command
from app.llm.base import FakeLLM, LLMError
from fastapi.testclient import TestClient
from shapely.geometry import Polygon
from shapely.ops import unary_union

from tests.conftest import login_headers
from tests.test_infra_declare import _FORM, _SKETCH, _project, client  # noqa: F401 — fixture dùng chung
from tests.test_infra_shape import BOX, DETAIL, _built, _road

E, GAMMA = 30_000.0, 25.0


# --- Bản xem -------------------------------------------------------------------------------------


def _mesh(item: dict) -> trimesh.Trimesh:
    vertices = np.frombuffer(base64.b64decode(item["positions"]), "<f4").reshape(-1, 3)
    return trimesh.Trimesh(vertices, np.frombuffer(base64.b64decode(item["indices"]), "<u4").reshape(-1, 3), process=False)


def test_preview_shows_every_part_and_saves_nothing(client: TestClient) -> None:  # noqa: F811
    path = _project(client, _SKETCH) + "/infra/bridge"
    model = client.post(path + "/preview", json=DETAIL)
    assert model.status_code == 200, model.text
    model = model.json()
    assert client.get(path).json()["bridges"] == [] and client.get(path + "/versions").json() == []
    labels = [p["label"] for p in model["pieces"]]
    assert len({p["id"] for p in model["pieces"]}) == len(labels) == 3 + 2 + 2 * 4 + 2 * 3 + 2
    assert {"Nhịp 2", "Thân trụ 1", "Xà mũ trụ 2", "Bệ trụ 1", "Cọc mố 2", "Lan can phải", "Cầu dẫn 1"} <= set(labels)
    for piece in model["pieces"]:
        assert _mesh(piece).volume == pytest.approx(piece["volume_m3"], rel=1e-3)
    assert [round(j["sta"]) for j in model["joints"]] == [245, 275, 325, 355]
    assert model["ground"] == pytest.approx(6 - 6.5)
    layers = {x["name"]: _mesh(x) for x in model["layers"]}
    assert set(layers) == {"mat_duong", "vach"}
    assert (layers["mat_duong"].face_normals[:, 2] > 0.9).all()
    width = layers["mat_duong"].area / (model["path"][-1]["sta"] - model["path"][0]["sta"])
    assert width == pytest.approx(14, rel=0.01)


@pytest.mark.parametrize("taper", [0, 40])
def test_deck_widens_without_a_hole_and_survives_ifc(client: TestClient, taper: float) -> None:  # noqa: F811
    change = {"sta": 290, "taper": taper, "lanes": 3, "lane_width": 3.5, "shoulder_width": 1}
    path = _project(client, {**_SKETCH, "section_changes": [change]}) + "/infra/bridge"
    preview = client.post(path + "/preview", json=DETAIL)
    assert preview.status_code == 200, preview.text
    layers = {x["name"]: _mesh(x) for x in preview.json()["layers"]}
    parts = [Polygon(t[:, :2]) for name in ("mat_duong", "le") for t in layers[name].triangles]
    whole = unary_union([p.buffer(1e-3) for p in parts])
    assert whole.geom_type == "Polygon" and not whole.interiors
    path_sta = [p["sta"] for p in preview.json()["path"]]
    after = path_sta[-1] - 290
    expected = 14 * (290 - path_sta[0]) + 23 * after - 9 * taper / 2
    assert sum(p.area for p in parts) == pytest.approx(expected, rel=0.004)
    assert client.post(path, json=DETAIL).status_code == 200
    project = path.removesuffix("/infra/bridge")
    data = client.get(project + "/infra.ifc")
    assert data.status_code == 200, data.text
    road = parse_ifc(data.content, build_model(True).project)
    assert road.typical_sections[-1].sta_from == 290 + taper
    assert any(s.tapered() for s in road.typical_sections) == bool(taper)


def test_saved_bridge_can_be_opened_and_old_versions_listed(client: TestClient) -> None:  # noqa: F811
    path = _project(client, _SKETCH) + "/infra/bridge"
    assert client.post(path + "/preview").status_code == 409
    assert client.post(path, json=_FORM).status_code == 200
    assert client.post(path, json=DETAIL).status_code == 200
    assert len(client.post(path + "/preview").json()["pieces"]) == 21
    versions = client.get(path + "/versions").json()
    assert [v["current"] for v in versions] == [True, False]
    assert versions[1]["form"]["spans"][0]["shape"] is None and versions[1]["declared_by"] == "ky-su"


def test_bad_draft_is_explained(client: TestClient) -> None:  # noqa: F811
    path = _project(client, _SKETCH) + "/infra/bridge"
    form = deepcopy(DETAIL)
    form["pier"]["cap"]["across"] = 3
    for name, body in (("preview", form), ("strength", {"form": form, "given": _given().model_dump()}), ("export?format=stl", form)):
        reply = client.post(f"{path}/{name}", json=body)
        assert reply.status_code == 422 and "Xà mũ" in reply.json()["detail"], name


def test_viewer_can_look_but_not_save(client: TestClient) -> None:  # noqa: F811
    path = _project(client, _SKETCH) + "/infra/bridge"
    client.headers.update(login_headers(client, "nguoi-xem"))
    assert client.post(path + "/preview", json=DETAIL).status_code == 200
    assert client.post(path, json=DETAIL).status_code == 403


# --- Ước tính uốn --------------------------------------------------------------------------------


def _given(**changes: object) -> StrengthInput:
    return StrengthInput(**{"scheme": "simple", "e_mpa": E, "density_kn_m3": 0, **changes})


def _bridge(lengths: tuple[float, ...], shape: dict | None = BOX):  # type: ignore[no-untyped-def]
    form = {**deepcopy(_FORM), "sta_from": 240, "approach_start": None, "approach_end": None,
            "spans": [{"length": n, "girder_type": "x", "deck_depth": 1.8, "shape": shape} for n in lengths]}
    infra = declare(_road(), BridgeForm.model_validate(form), note="thử")[0]
    section = section_properties(*girder_rings(BoxShape(**shape) if shape else None, 7, 7, 1.8))
    return infra, infra.structures[0], section


def test_simple_span_matches_the_textbook() -> None:
    infra, bridge, p = _bridge((40,))
    ei, w, load = E * 1000 * p.inertia, 80.0, 600.0
    r = estimate(infra, bridge, _given(live_kn_m=w))
    assert r.spans[0].deflection_mm == pytest.approx(5 * w * 40**4 / 384 / ei * 1000, rel=1e-3)
    assert r.spans[0].moment_max_knm == pytest.approx(w * 40**2 / 8, rel=1e-3)
    assert r.spans[0].tension_mpa == pytest.approx(w * 200 * (1.8 - p.centroid) / p.inertia / 1000, abs=0.01)
    assert r.reactions_kn == pytest.approx([w * 20] * 2, rel=1e-3)
    truck = estimate(infra, bridge, _given(truck_kn=load))
    assert truck.spans[0].deflection_mm == pytest.approx(load * 40**3 / 48 / ei * 1000, abs=0.01)
    assert truck.spans[0].moment_max_knm == pytest.approx(load * 40 / 4, rel=1e-3)
    assert truck.reactions_kn == pytest.approx([load] * 2)
    assert len(truck.truck_sta) == len(truck.truck_deflection_mm) == 25


@pytest.mark.parametrize("count", [10, 16, 48, 200])
def test_truck_reaches_the_middle_of_every_span(count: int) -> None:
    length, truck = 160 / count, 60_000
    infra, bridge, _ = _bridge((length,) * count)
    r = estimate(infra, bridge, _given(truck_kn=truck))
    assert [s.moment_max_knm for s in r.spans] == pytest.approx([truck * length / 4] * count, rel=1e-3)
    assert r.reactions_kn == pytest.approx([truck] * (count + 1), rel=1e-3)
    assert max(max(row) for row in r.truck_deflection_mm) > 0.8 * max(r.deflection_mm) > 0
    assert len(r.truck_sta) * len(r.sta) < 130_000
    joined = estimate(infra, bridge, _given(scheme="continuous", truck_kn=truck))
    assert min(s.moment_max_knm for s in joined.spans) > truck * length / 8


def test_two_continuous_spans_match_the_textbook() -> None:
    infra, bridge, p = _bridge((30, 30))
    w = 100.0
    r = estimate(infra, bridge, _given(scheme="continuous", live_kn_m=w))
    assert min(r.moment_min_knm) == pytest.approx(-w * 30**2 / 8, rel=1e-3)
    assert r.moment_max_knm[24] == pytest.approx(-w * 30**2 / 8, rel=1e-3)
    assert r.reactions_kn == pytest.approx([3 / 8 * w * 30, 10 / 8 * w * 30, 3 / 8 * w * 30], rel=1e-3)
    assert r.tension_mpa[24] == pytest.approx(w * 112.5 * p.centroid / p.inertia / 1000, rel=1e-3)
    assert r.spans[0].deflection_mm == pytest.approx(w * 30**4 / 184.6 / (E * 1000 * p.inertia) * 1000, rel=5e-3)


def test_joint_shows_the_weaker_of_two_unequal_spans() -> None:
    infra, bridge, deep = _bridge((30, 30))
    bridge.spans[1].deck_depth = 1.2
    shallow = section_properties(*girder_rings(bridge.spans[1].shape, 7, 7, 1.2))
    r = estimate(infra, bridge, _given(scheme="continuous", live_kn_m=100))
    moment = -r.moment_min_knm[24]
    assert r.tension_mpa[24] == pytest.approx(moment * shallow.centroid / shallow.inertia / 1000, rel=1e-3)
    assert r.tension_mpa[24] > moment * deep.centroid / deep.inertia / 1000


def test_truck_on_one_span_does_not_bend_a_separate_span() -> None:
    infra, bridge, _ = _bridge((30, 30))
    simple = estimate(infra, bridge, _given(truck_kn=500))
    at = simple.truck_sta.index(255)
    assert max(simple.truck_deflection_mm[at][:25]) > 0 and max(np.abs(simple.truck_deflection_mm[at][25:])) == 0
    joined = estimate(infra, bridge, _given(scheme="continuous", truck_kn=500))
    assert min(joined.truck_deflection_mm[at][25:]) < 0
    assert max(simple.reactions_kn) == pytest.approx(500)


def test_self_weight_and_missing_shape_are_reported() -> None:
    infra, bridge, p = _bridge((40,))
    assert estimate(infra, bridge, _given(density_kn_m3=GAMMA)).spans[0].self_weight_kn == pytest.approx(p.area * GAMMA * 40, rel=1e-4)
    infra, bridge, _ = _bridge((40,), None)
    r = estimate(infra, bridge, _given(density_kn_m3=GAMMA))
    assert any("khối đặc" in n for n in r.notes) and any("không kết luận" in n for n in r.notes)
    assert "đạt chuẩn" not in json.dumps(r.model_dump(), ensure_ascii=False)


def test_strength_api_needs_the_users_own_numbers(client: TestClient) -> None:  # noqa: F811
    path = _project(client, _SKETCH) + "/infra/bridge/strength"
    ok = client.post(path, json={"form": DETAIL, "given": _given(density_kn_m3=GAMMA, truck_kn=300).model_dump()})
    assert ok.status_code == 200 and len(ok.json()["spans"]) == 3
    assert client.post(path, json={"form": DETAIL, "given": {"scheme": "simple"}}).status_code == 422


# --- Sửa bằng lời --------------------------------------------------------------------------------


def _get(form: BridgeForm, path: str) -> object:
    at: object = form.model_dump()
    for key in path.split("."):
        at = at[int(key)] if key.isdigit() else at[key]  # type: ignore[index]
    return at


@pytest.mark.parametrize(("text", "expected"), [
    ("nhịp 2 dài 55 m", {"spans.1.length": 55, "spans.0.length": 30}),
    ("Nhịp giữa dài thêm 5m", {"spans.1.length": 55}),
    ("tăng nhịp 1 lên 35,5 m", {"spans.0.length": 35.5}),
    ("giảm nhịp cuối xuống còn 25 m", {"spans.2.length": 25}),
    ("giảm nhịp cuối 5 m", {"spans.2.length": 25}),
    ("tất cả các nhịp dài 40m", {"spans.0.length": 40, "spans.1.length": 40, "spans.2.length": 40}),
    ("nhịp 1 đến 2 cao 1,9 m", {"spans.0.deck_depth": 1.9, "spans.1.deck_depth": 1.9, "spans.2.deck_depth": 1.6}),
    ("dầm cao thêm 20 cm", {"spans.0.deck_depth": 1.8, "spans.1.deck_depth": 2.2}),
    ("sườn nhịp 1 dày 45cm", {"spans.0.shape.web": 0.45, "spans.0.deck_depth": 1.6}),
    ("nhịp 1 có 2 khoang", {"spans.0.shape.cells": 2, "spans.0.length": 30}),
    ("bản đáy nhịp 3 dày 250 mm", {"spans.2.shape.bottom_slab": 0.25}),
    ("trụ rộng 1,6 m", {"pier.across": 1.6, "pier.along": 1.4}),
    ("trụ có 3 cột", {"pier.columns": 3}),
    ("khoảng cách cột trụ 4 m", {"pier.spacing": 4}),
    ("trụ chữ nhật", {"pier.round": False}),
    ("xà mũ cao 1.5 m", {"pier.cap.depth": 1.5}),
    ("đường kính cọc 1,2 m", {"pier.foundation.piles.diameter": 1.2, "abutment.foundation.piles.diameter": 1.0}),
    ("cọc mố dài 25 m", {"abutment.foundation.piles.length": 25, "pier.foundation.piles.length": 20}),
    ("bệ trụ dày 2 m", {"pier.foundation.depth": 2}),
    ("lan can cao 1,1 m", {"barrier.height": 1.1}),
    ("mố dài 5 m", {"abutment.length": 5}),
    ("bớt nhịp 2 đi 5 m", {"spans.0.length": 30, "spans.1.length": 45, "spans.2.length": 30}),
    ("nhịp 2 dài hơn 5 m", {"spans.1.length": 55}),
    ("nhịp 2 ngắn lại 5 m", {"spans.1.length": 45}),
    ("nhịp 2 cao hơn 20 cm", {"spans.1.deck_depth": 2.2, "spans.1.length": 50}),
    ("nhịp 3 nên dài khoảng 55 m", {"spans.2.length": 55, "ground_m": DETAIL["ground_m"]}),
    ("bề ngang trụ 3 m", {"pier.across": 3, "pier.foundation.across": DETAIL["pier"]["foundation"]["across"]}),
    ("bệ rộng 9 m", {"pier.foundation.across": 9}),
    ("lớp bê tông bản trên nhịp 1 dày 30 cm", {"spans.0.shape.top_slab": 0.3, "pier.foundation.depth": DETAIL["pier"]["foundation"]["depth"]}),
    ("nền ở cao độ 5,5 m", {"ground_m": 5.5}),
    ("nhip 2 dai 55 m", {"spans.1.length": 55}),
    ("be tru day 2 m", {"pier.foundation.depth": 2}),
    ("mo dai 5 m", {"abutment.length": 5}),
    ("cầu dẫn đầu dài 80 m", {"approach_start.length": 80, "approach_end.length": 60}),
    ("giảm chiều cao dầm nhịp 2 10%", {"spans.1.deck_depth": 1.8}),
    ("nhịp 2 dài 55 m, trụ rộng 1,6 m và lan can cao 1 m", {"spans.1.length": 55, "pier.across": 1.6, "barrier.height": 1}),
])
def test_plain_sentences(text: str, expected: dict[str, float]) -> None:
    result = read_command(BridgeForm.model_validate(DETAIL), text)
    assert result.unread == [] and result.by == "rules" and result.changes
    for path, value in expected.items():
        assert _get(result.form, path) == pytest.approx(value), path


def test_spans_can_be_added_and_removed_by_words() -> None:
    form = BridgeForm.model_validate(DETAIL)
    more = read_command(form, "thêm 2 nhịp 35 m").form
    assert [s.length for s in more.spans] == [30, 50, 30, 35, 35] and more.spans[-1].shape == form.spans[-1].shape
    assert [s.length for s in read_command(form, "thêm một nhịp ở đầu cầu dài 20 m").form.spans] == [20, 30, 50, 30]
    assert [s.length for s in read_command(form, "bỏ nhịp 2").form.spans] == [30, 30]
    assert [s.length for s in form.spans] == [30, 50, 30]


def test_changes_show_old_and_new_values() -> None:
    change = read_command(BridgeForm.model_validate(DETAIL), "nhịp 2 dài 55,5 m").changes[0]
    assert (change.label, change.old, change.new) == ("Chiều dài nhịp 2", "50 m", "55,5 m")


@pytest.mark.parametrize(("text", "message"), [
    ("nhịp 9 dài 40 m", "chỉ có 3 nhịp"),
    ("nhịp 2 giảm 60 m", "không hợp lệ"),
    ("trụ có 2,5 cột", "số nguyên"),
    ("trụ 2 rộng 1,6 m", "dùng chung"),
])
def test_sentences_that_cannot_be_applied(text: str, message: str) -> None:
    with pytest.raises(CommandError, match=message):
        read_command(BridgeForm.model_validate(DETAIL), text)


def test_missing_part_is_not_invented_by_words() -> None:
    with pytest.raises(CommandError, match="chưa khai báo chiều cao xà mũ"):
        read_command(BridgeForm.model_validate(_FORM), "xà mũ cao 1 m")


@pytest.mark.parametrize("text", ["làm cầu đẹp hơn", "nhịp 2 rộng 12 m", "nhịp 3 dài gấp 2 lần", "mố cao 5 m",
                                  "bỏ nhịp 2 dài 30 m", "đừng cho nhịp 2 dài 55 m", "dầm cao lên 20 cm", "lý trình đầu cầu 1.250 m", "nhịp 2", "nhịp 2 dài 50 hoặc 60 m", "sơn màu xanh"])
def test_unclear_sentences_change_nothing(text: str) -> None:
    form = BridgeForm.model_validate(DETAIL)
    result = read_command(form, text)
    assert (result.unread, result.changes, result.form) == ([text], [], form)


def test_ai_reads_what_the_rules_cannot() -> None:
    form = BridgeForm.model_validate(DETAIL)
    llm = FakeLLM(responses=['{"ops":[{"op":"set","path":"spans.1.deck_depth","value":2.4},{"op":"add_span","value":30,"at":"start"}]}'])
    result = ask_ai(llm, form, "cho nhịp giữa trông dày dặn hơn", model="m")
    assert result.by == "ai" and [s.length for s in result.form.spans] == [30, 30, 50, 30] and result.form.spans[2].deck_depth == 2.4
    assert result.changes[0].label == "Chiều cao kết cấu nhịp 2"
    assert ask_ai(FakeLLM(responses=['{"ops":[]}']), form, "chào", model="m").unread == ["chào"]


@pytest.mark.parametrize("reply", [
    '{"ops":[{"op":"set","path":"id","value":1}]}',
    '{"ops":[{"op":"set","path":"spans.9.length","value":1}]}',
    '{"ops":[{"op":"set","path":"spans.0.length","value":-4}]}',
    '{"ops":[{"op":"set","path":"pier.round","value":3}]}',
    '{"ops":[{"op":"xoa","path":"pier"}]}',
    "xong rồi",
])
def test_ai_cannot_leave_the_allowed_list(reply: str) -> None:
    with pytest.raises(LLMError):
        ask_ai(FakeLLM(responses=[reply, reply]), BridgeForm.model_validate(DETAIL), "sửa", model="m")


def test_command_api_uses_ai_only_when_needed(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    path = _project(client, _SKETCH) + "/infra/bridge/command"
    plain = client.post(path, json={"form": DETAIL, "text": "làm cầu đẹp hơn"}).json()
    assert plain["unread"] == ["làm cầu đẹp hơn"]

    class Reader:
        calls = 0

        def generate(self, *args: object, **kwargs: object) -> object:
            Reader.calls += 1
            return FakeLLM(responses=['{"ops":[{"op":"set","path":"barrier.height","value":1.0}]}']).generate(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(infra_router, "provider_for", lambda *a: Reader())
    assert client.post(path, json={"form": DETAIL, "text": "nhịp 2 dài 52 m"}).json()["by"] == "rules" and Reader.calls == 0
    ai = client.post(path, json={"form": DETAIL, "text": "lan can cao ngang ngực người"}).json()
    assert ai["by"] == "ai" and ai["form"]["barrier"]["height"] == 1.0 and Reader.calls == 1


# --- Xuất tệp ------------------------------------------------------------------------------------


def test_stl_and_3mf_are_scaled_to_millimetres() -> None:
    pieces = _built()[2].pieces
    volume = sum(p.mesh.volume for p in pieces) * (1000 / 200) ** 3
    stl = trimesh.load(io.BytesIO(to_stl(pieces, 200)), file_type="stl")
    assert stl.volume == pytest.approx(volume, rel=1e-3) and stl.bounds[0] == pytest.approx((0, 0, 0), abs=1e-3)
    archive = zipfile.ZipFile(io.BytesIO(to_3mf(pieces, 200)))
    assert archive.testzip() is None
    ns = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
    root = ElementTree.fromstring(archive.read("3D/3dmodel.model"))
    assert root.get("unit") == "millimeter" and len(root.findall(".//m:item", ns)) == len(pieces) == 21
    total = 0.0
    for item in root.findall(".//m:object", ns):
        points = np.array([[float(v.get(a)) for a in "xyz"] for v in item.findall(".//m:vertex", ns)])
        faces = np.array([[int(t.get(a)) for a in ("v1", "v2", "v3")] for t in item.findall(".//m:triangle", ns)])
        total += trimesh.Trimesh(points, faces, process=False).volume
    assert total == pytest.approx(volume, rel=1e-3)


def test_step_is_a_closed_boundary_model() -> None:
    pieces = _built()[2].pieces
    text = to_step(pieces, "Cầu C1").decode("ascii")
    lines = dict(re.findall(r"^#(\d+)=(.*);$", text, re.MULTILINE))
    assert {r for body in lines.values() for r in re.findall(r"#(\d+)", body)} <= set(lines)
    used: dict[str, list[str]] = {}
    for body in lines.values():
        if m := re.fullmatch(r"ORIENTED_EDGE\('',\*,\*,#(\d+),(\.[TF]\.)\)", body):
            used.setdefault(m[1], []).append(m[2])
    assert used and all(sorted(signs) == [".F.", ".T."] for signs in used.values())
    # 3 dầm, 2 thân trụ mỗi trụ 2 cột, 2 xà mũ, 2 mố, 4 bệ, 24 cọc, 2 cầu dẫn, lan can tách theo từng cột ống.
    solids = [b for b in lines.values() if b.startswith("MANIFOLD_SOLID_BREP")]
    assert sum("Nh\\X2\\1ECB" in b for b in solids) == 3 and len(solids) > 40
    # Bệ là hộp: đúng 6 mặt, không phải 12 tam giác.
    footing = next(b for b in solids if "'B\\X2\\1EC7" in b)
    shell = lines[re.search(r",#(\d+)\)$", footing)[1]]
    assert len(re.findall(r"#\d+", shell)) == 6


def test_export_api(client: TestClient) -> None:  # noqa: F811
    path = _project(client, _SKETCH) + "/infra/bridge"
    assert client.post(path + "/export?format=step").status_code == 409
    for kind, start in (("stl", b""), ("3mf", b"PK"), ("step", b"ISO-10303-21;")):
        reply = client.post(f"{path}/export?format={kind}", json=DETAIL)
        assert reply.status_code == 200 and reply.content.startswith(start) and f"cau.{kind}" in reply.headers["content-disposition"]
    assert client.post(path + "/export?format=dwg", json=DETAIL).status_code == 422


def test_step_export_follows_the_mesh_of_a_plain_bridge() -> None:
    infra = declare(_road(), BridgeForm.model_validate(_FORM), note="thử")[0]
    pieces = bridge_meshes(infra, "C1", ground=6.0).pieces
    assert to_step(pieces, "C1").count(b"MANIFOLD_SOLID_BREP") == len(pieces)


@pytest.mark.parametrize("change", [
    {"barrier": {**DETAIL["barrier"], "rail": {"height": 0.3, "diameter": 0.05, "post_spacing": 1e-6}}},
    {"spans": [{**DETAIL["spans"][0], "length": 0.5}] * 60,
     "pier": {**DETAIL["pier"], "foundation": {**DETAIL["pier"]["foundation"], "piles": {
         "rows": 20, "columns": 20, "spacing": 0.2, "diameter": 0.1, "length": 5}}}},
])
def test_oversized_detail_is_refused_before_building(client: TestClient, change: dict) -> None:  # noqa: F811
    reply = client.post(_project(client, _SKETCH) + "/infra/bridge/preview", json={**DETAIL, **change})
    assert reply.status_code == 422 and "vượt giới hạn" in reply.json()["detail"]


def test_assumed_numbers_stay_marked_after_saving(client: TestClient) -> None:  # noqa: F811
    base = _project(client, _SKETCH) + "/infra"
    assert client.post(base + "/bridge", json={**DETAIL, "assumed": True}).status_code == 200
    assert client.get(base + "/bridge").json()["declaration"]["form"]["assumed"] is True
    assert "số giả định" in json.dumps(client.get(base).json(), ensure_ascii=False)
    ops = '{"ops":[{"op":"set","path":"assumed","value":false}]}'
    with pytest.raises(LLMError):
        ask_ai(FakeLLM(responses=[ops, ops]), BridgeForm.model_validate({**DETAIL, "assumed": True}), "số này là thật", model="m")
