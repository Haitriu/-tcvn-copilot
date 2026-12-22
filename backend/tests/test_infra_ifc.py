"""Xuất IFC 4.3: đọc lại tệp bằng một trình đọc STEP tối thiểu viết riêng ở đây, không dùng mã của bộ ghi."""

import math
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote

import numpy as np
import pytest
import trimesh
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.geometry import elev_at, point_at, tangent_at
from app.drawing.models import Arc, Line
from app.drawing.parsers.landxml import parse_landxml
from app.infra import infra_from_road
from app.infra.bridge import bridge_meshes, build_bridge
from app.infra.ifc import build_ifc, export_ifc, step_real, step_string, vertical_segments
from app.infra.models import AlignmentEntry, Bridge, InfraModel
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "drawing"
GROUND = 5.0
_GUID = re.compile(r"[0-3][0-9A-Za-z_$]{21}")
_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"
_ROOTED = re.compile(
    r"IFC(PROJECT|SITE|ROAD|BRIDGE|BRIDGEPART|ALIGNMENT|ALIGNMENTHORIZONTAL|ALIGNMENTVERTICAL|ALIGNMENTSEGMENT"
    r"|REFERENT|SLAB|COLUMN|BUILDINGELEMENTPROXY|PAVEMENT|EARTHWORKSFILL|PROPERTYSET|REL[A-Z]+)"
)
_ELEMENTS = {"IFCSLAB", "IFCCOLUMN", "IFCBUILDINGELEMENTPROXY", "IFCPAVEMENT", "IFCEARTHWORKSFILL"}


# --- Trình đọc STEP tối thiểu ------------------------------------------------------------------


@dataclass(frozen=True)
class R:
    id: int


@dataclass(frozen=True)
class E:
    value: str


@dataclass(frozen=True)
class T:
    name: str
    value: object


UNSET, DERIVED = "$", "*"


@dataclass
class Entity:
    id: int
    name: str
    args: list


def _decode(raw: str) -> str:
    out, i = [], 0
    while i < len(raw):
        if raw.startswith("\\X2\\", i) or raw.startswith("\\X4\\", i):
            width = 4 if raw[i + 2] == "2" else 8
            end = raw.index("\\X0\\", i)
            hexes = raw[i + 4 : end]
            assert len(hexes) % width == 0
            out.extend(chr(int(hexes[k : k + width], 16)) for k in range(0, len(hexes), width))
            i = end + 4
        elif raw.startswith("\\X\\", i):
            out.append(chr(int(raw[i + 3 : i + 5], 16)))
            i += 5
        elif raw.startswith("\\\\", i):
            out.append("\\")
            i += 2
        elif raw.startswith("''", i):
            out.append("'")
            i += 2
        else:
            assert raw[i] != "\\", f"Gạch chéo lẻ trong chuỗi: {raw!r}"
            out.append(raw[i])
            i += 1
    return "".join(out)


class _Parser:
    def __init__(self, text: str) -> None:
        self.text, self.pos = text, 0

    def peek(self) -> str:
        return self.text[self.pos]

    def expect(self, char: str) -> None:
        assert self.text[self.pos] == char, (self.text[max(0, self.pos - 20) : self.pos + 20], char)
        self.pos += 1

    def value(self) -> object:
        c = self.peek()
        if c == "(":
            return self.list()
        if c == "'":
            end = self.pos + 1
            while True:
                end = self.text.index("'", end)
                if self.text.startswith("''", end):
                    end += 2
                    continue
                break
            raw = self.text[self.pos + 1 : end]
            assert all(0x20 <= ord(ch) <= 0x7E for ch in raw)
            self.pos = end + 1
            return _decode(raw)
        if c == "#":
            m = re.compile(r"#(\d+)").match(self.text, self.pos)
            self.pos = m.end()
            return R(int(m.group(1)))
        if c in "$*":
            self.pos += 1
            return c
        if c == ".":
            m = re.compile(r"\.([A-Z_][A-Z0-9_]*)\.").match(self.text, self.pos)
            self.pos = m.end()
            return E(m.group(1))
        m = re.compile(r"[+-]?\d+(\.\d*)?(E[+-]?\d+)?").match(self.text, self.pos)
        if m:
            self.pos = m.end()
            token = m.group(0)
            if m.group(1) is None:
                assert m.group(2) is None, f"Số thực thiếu dấu chấm: {token}"
                return int(token)
            return float(token)
        m = re.compile(r"[A-Z][A-Z0-9_]*").match(self.text, self.pos)
        assert m, self.text[self.pos : self.pos + 30]
        self.pos = m.end()
        self.expect("(")
        inner = self.value()
        self.expect(")")
        return T(m.group(0), inner)

    def list(self) -> list:
        self.expect("(")
        items: list = []
        if self.peek() == ")":
            self.pos += 1
            return items
        while True:
            items.append(self.value())
            if self.peek() == ",":
                self.pos += 1
                continue
            self.expect(")")
            return items


@dataclass
class StepFile:
    header: str
    entities: dict[int, Entity]

    def of(self, name: str) -> list[Entity]:
        return [e for e in self.entities.values() if e.name == name]

    def get(self, ref: R) -> Entity:
        return self.entities[ref.id]


def read_step(data: bytes) -> StepFile:
    text = data.decode("ascii")
    assert text.startswith("ISO-10303-21;\nHEADER;") and text.endswith("END-ISO-10303-21;\n")
    header, _, rest = text.partition("ENDSEC;\nDATA;\n")
    body, _, tail = rest.partition("ENDSEC;\n")
    assert tail == "END-ISO-10303-21;\n"
    entities: dict[int, Entity] = {}
    for line in body.splitlines():
        m = re.fullmatch(r"#(\d+)=([A-Z][A-Z0-9_]*)(\(.*\));", line)
        assert m, line[:120]
        parser = _Parser(m.group(3))
        args = parser.list()
        assert parser.pos == len(m.group(3))
        key = int(m.group(1))
        assert key not in entities
        entities[key] = Entity(key, m.group(2), args)
    return StepFile(header, entities)


def _refs(value: object) -> Iterator[R]:
    if isinstance(value, R):
        yield value
    elif isinstance(value, list):
        for v in value:
            yield from _refs(v)
    elif isinstance(value, T):
        yield from _refs(value.value)


def _expand_guid(text: str) -> uuid.UUID:
    number = 0
    for ch in text:
        number = number * 64 + _ALPHABET.index(ch)
    return uuid.UUID(int=number)


# --- Mẫu ----------------------------------------------------------------------------------------


def _s204() -> InfraModel:
    return InfraModel.model_validate_json((SAMPLES / "cau_mau_s204.json").read_text(encoding="utf-8"))


def _ngatu_so() -> InfraModel:
    return InfraModel.model_validate_json(
        (SAMPLES / "s2-05-ngatu-so" / "bridge.infra.json").read_text(encoding="utf-8")
    )


@pytest.fixture(scope="module")
def s204() -> tuple[InfraModel, StepFile, bytes]:
    infra = _s204()
    data = export_ifc(infra, ground=GROUND, project_key="mau")
    return infra, read_step(data), data


def _children(step: StepFile, rel: str, parent: Entity) -> list[Entity]:
    found = []
    for e in step.of(rel):
        if rel == "IFCRELCONTAINEDINSPATIALSTRUCTURE" or rel == "IFCRELREFERENCEDINSPATIALSTRUCTURE":
            if e.args[5] == R(parent.id):
                found.extend(step.get(r) for r in e.args[4])
        elif e.args[4] == R(parent.id):
            found.extend(step.get(r) for r in e.args[5])
    return found


def _vertices(step: StepFile, product: Entity) -> tuple[np.ndarray, np.ndarray]:
    shape = step.get(product.args[6])
    (representation,) = [step.get(r) for r in shape.args[2]]
    assert representation.args[1:3] == ["Body", "Tessellation"]
    (faceset,) = [step.get(r) for r in representation.args[3]]
    assert faceset.name == "IFCTRIANGULATEDFACESET"
    points = step.get(faceset.args[0])
    assert points.name == "IFCCARTESIANPOINTLIST3D"
    return np.array(points.args[0], dtype=float), np.array(faceset.args[3], dtype=np.int64) - 1


# --- Bộ ghi STEP --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "text"),
    [(0.0, "0."), (-0.0, "0."), (1.0, "1.0"), (-2.5, "-2.5"), (1e-5, "1.E-05"), (1e20, "1.E+20"),
     (1.5e-7, "1.5E-07"), (594138.857, "594138.857")],
)
def test_reals_follow_iso_10303_21(value: float, text: str) -> None:
    assert step_real(value) == text
    assert float(text) == value


def test_reals_round_trip_and_reject_non_finite() -> None:
    rng = np.random.default_rng(7)
    for value in rng.normal(scale=1e6, size=200).tolist() + [1 / 3, 2**-40, 7e-300]:
        assert float(step_real(value)) == value
    for bad in (math.inf, -math.inf, math.nan):
        with pytest.raises(ValueError):
            step_real(bad)


def test_strings_escape_quotes_backslash_and_unicode() -> None:
    assert step_string("Cầu") == "'C\\X2\\1EA7\\X0\\u'"
    assert step_string("it's a\\b") == "'it''s a\\\\b'"
    text = "Mố cầu 'Ngã Tư Sở' \\ dòng\nmới 🌉 ạ"
    encoded = step_string(text)
    assert encoded.isascii() and "\\X4\\0001F309\\X0\\" in encoded
    assert _Parser(encoded).value() == text


# --- Tệp IFC ------------------------------------------------------------------------------------


def test_header_schema_and_every_reference_resolves(s204: tuple[InfraModel, StepFile, bytes]) -> None:
    _, step, _ = s204
    assert "FILE_SCHEMA(('IFC4X3_ADD2'));" in step.header
    assert list(step.entities) == list(range(1, len(step.entities) + 1))
    for entity in step.entities.values():
        for ref in _refs(entity.args):
            assert ref.id in step.entities, (entity.id, ref)


def test_global_ids_are_unique_valid_and_deterministic_uuid5(s204: tuple[InfraModel, StepFile, bytes]) -> None:
    _, step, _ = s204
    guids = [e.args[0] for e in step.entities.values() if _ROOTED.fullmatch(e.name)]
    assert len(guids) > 50 and len(set(guids)) == len(guids)
    for guid in guids:
        assert isinstance(guid, str) and _GUID.fullmatch(guid), guid
        assert _expand_guid(guid).version == 5
    other = read_step(export_ifc(_s204(), ground=GROUND, project_key="du-an-khac"))
    assert not set(guids) & {e.args[0] for e in other.entities.values() if _ROOTED.fullmatch(e.name)}


def test_export_is_byte_for_byte_reproducible(s204: tuple[InfraModel, StepFile, bytes]) -> None:
    infra, _, data = s204
    assert export_ifc(infra, ground=GROUND, project_key="mau") == data
    # Không sửa mô hình đầu vào (bộ dựng thân đường có ghi cảnh báo vào mô hình).
    assert infra == _s204()


def test_units_context_and_georeference(s204: tuple[InfraModel, StepFile, bytes]) -> None:
    infra, step, _ = s204
    (project,) = step.of("IFCPROJECT")
    units = step.get(project.args[8])
    kinds = {(step.get(u).args[1], step.get(u).args[3]) for u in units.args[0]}
    assert (E("LENGTHUNIT"), E("METRE")) in kinds and (E("PLANEANGLEUNIT"), E("RADIAN")) in kinds
    (context,) = step.of("IFCGEOMETRICREPRESENTATIONCONTEXT")
    assert project.args[7] == [R(context.id)] and context.args[1:3] == ["Model", 3]
    (conversion,) = step.of("IFCMAPCONVERSION")
    crs = step.get(conversion.args[1])
    assert conversion.args[0] == R(context.id) and crs.name == "IFCPROJECTEDCRS" and crs.args[0] == "EPSG:5897"
    road = infra.road_view("A1")
    east, north = point_at(road, 0)
    assert conversion.args[2:5] == [east, north, elev_at(road, 0)]


def test_spatial_tree_project_site_road_bridge(s204: tuple[InfraModel, StepFile, bytes]) -> None:
    _, step, _ = s204
    (project,) = step.of("IFCPROJECT")
    (site,) = step.of("IFCSITE")
    children = _children(step, "IFCRELAGGREGATES", project)
    assert {c.name for c in children} == {"IFCSITE", "IFCALIGNMENT"}
    facilities = _children(step, "IFCRELAGGREGATES", site)
    assert sorted(f.name for f in facilities) == ["IFCBRIDGE", "IFCROAD"]
    (road,) = step.of("IFCROAD")
    (bridge,) = step.of("IFCBRIDGE")
    (alignment,) = step.of("IFCALIGNMENT")
    for facility in (road, bridge):
        assert _children(step, "IFCRELREFERENCEDINSPATIALSTRUCTURE", facility) == [alignment]
    assert {e.args[2] for e in _children(step, "IFCRELCONTAINEDINSPATIALSTRUCTURE", road)} == {
        "Mặt đường", "Lề", "Dải phân cách"
    }
    parts = _children(step, "IFCRELAGGREGATES", bridge)
    assert sorted(p.args[10].value for p in parts) == ["ABUTMENT", "ABUTMENT", "PIER", "SUPERSTRUCTURE"]
    contents = {p.args[10].value: [c.name for c in _children(step, "IFCRELCONTAINEDINSPATIALSTRUCTURE", p)]
                for p in parts}
    assert contents == {"SUPERSTRUCTURE": ["IFCSLAB", "IFCSLAB"], "PIER": ["IFCCOLUMN"],
                        "ABUTMENT": ["IFCBUILDINGELEMENTPROXY"]}
    # Mỗi phần tử nằm trong đúng một cấu trúc không gian, và vị trí đặt nối theo cây.
    contained = [r.id for e in step.of("IFCRELCONTAINEDINSPATIALSTRUCTURE") for r in e.args[4]]
    elements = [e.id for e in step.entities.values() if e.name in _ELEMENTS]
    assert sorted(contained) == sorted(elements)
    for rel in step.of("IFCRELCONTAINEDINSPATIALSTRUCTURE"):
        parent_place = step.get(rel.args[5]).args[5]
        for r in rel.args[4]:
            assert step.get(step.get(r).args[5]).args[0] == parent_place
    assert step.get(site.args[5]).args[0] == UNSET
    # Các tầng bố cục của tuyến lồng theo thứ tự bình đồ rồi trắc dọc.
    nested = [c.name for c in _children(step, "IFCRELNESTS", alignment)]
    assert nested == ["IFCALIGNMENTHORIZONTAL", "IFCALIGNMENTVERTICAL", "IFCREFERENT"]


def _segments(step: StepFile, layout: str) -> list[Entity]:
    (node,) = step.of(layout)
    segments = _children(step, "IFCRELNESTS", node)
    assert all(s.name == "IFCALIGNMENTSEGMENT" for s in segments)
    return [step.get(s.args[7]) for s in segments]


def test_horizontal_segments_match_the_model(s204: tuple[InfraModel, StepFile, bytes]) -> None:
    infra, step, _ = s204
    road = infra.road_view("A1")
    elements = road.alignment.horizontal
    segments = _segments(step, "IFCALIGNMENTHORIZONTAL")
    assert len(segments) == len(elements) + 1  # thêm đoạn cuối dài 0
    assert segments[-1].args[6] == 0 and segments[-1].args[8] == E("LINE")
    x0, y0 = point_at(road, 0)
    kinds = {"line": "LINE", "arc": "CIRCULARARC", "spiral": "CLOTHOID"}
    for element, seg in zip(elements, segments, strict=False):
        assert seg.args[8] == E(kinds[element.type])
        assert seg.args[6] == element.length
        x, y = step.get(seg.args[2]).args[0]
        assert (x + x0, y + y0) == pytest.approx(point_at(road, element.sta_start), abs=1e-9)
        bearing = math.radians(90 - tangent_at(road, element.sta_start))
        assert math.cos(seg.args[3] - bearing) == pytest.approx(1, abs=1e-12)
        if isinstance(element, Arc):
            sign = 1 if element.dir == "left" else -1
            assert seg.args[4] == seg.args[5] == sign * element.radius
        elif isinstance(element, Line):
            assert seg.args[4] == seg.args[5] == 0
    # Clothoid nối đường thẳng và cung: một đầu bán kính vô cực (0), đầu kia A²/L, cùng dấu với cung.
    assert segments[1].args[4] == 0 and segments[1].args[5] == pytest.approx(2000, rel=1e-12)
    assert segments[5].args[4] == 0 and segments[5].args[5] == pytest.approx(-2000, rel=1e-12)
    # Điểm cuối liên tục với đoạn trước.
    end = step.get(segments[-1].args[2]).args[0]
    last = elements[-1]
    assert (end[0] + x0, end[1] + y0) == pytest.approx(point_at(road, last.sta_start + last.length), abs=1e-9)


def test_vertical_segments_match_the_profile(s204: tuple[InfraModel, StepFile, bytes]) -> None:
    infra, step, _ = s204
    road = infra.road_view("A1")
    points = road.alignment.vertical
    segments = _segments(step, "IFCALIGNMENTVERTICAL")
    curves = sum(1 for p in points[1:-1] if p.curve_length)
    assert len(segments) == (len(points) - 1) + curves + 1  # tiếp tuyến + cong đứng + đoạn cuối dài 0
    assert [s.args[8].value for s in segments] == [
        "CONSTANTGRADIENT", "PARABOLICARC", "CONSTANTGRADIENT", "CONSTANTGRADIENT"
    ]
    z0 = elev_at(road, 0)
    total = 0.0
    for seg in segments:
        start, length, height, g0, g1 = seg.args[2:7]
        assert height + z0 == pytest.approx(elev_at(road, start), abs=1e-9)
        if length:
            end = start + length
            assert g1 == pytest.approx((elev_at(road, end) - elev_at(road, end - 1e-4)) / 1e-4, abs=1e-6)
            # Tích phân độ dốc trên đoạn ra đúng chênh cao.
            assert height + (g0 + g1) / 2 * length + z0 == pytest.approx(elev_at(road, end), abs=1e-9)
        total += length
    assert total == pytest.approx(points[-1].sta - points[0].sta)
    curve = segments[1]
    assert curve.args[3] == 600 and curve.args[2] == 2000 - 300


def test_bridge_coordinates_equal_the_glb_mesh(s204: tuple[InfraModel, StepFile, bytes]) -> None:
    infra, step, _ = s204
    pieces = bridge_meshes(infra, "C1", ground=GROUND).pieces
    entity = {"deck": "IFCSLAB", "pier": "IFCCOLUMN", "abutment": "IFCBUILDINGELEMENTPROXY"}
    by_kind: dict[str, list[np.ndarray]] = {}
    for kind, name in entity.items():
        products = [e for e in step.of(name) if e.args[2] != "Dải phân cách"]  # bỏ phần tử của thân đường
        expected = [p for p in pieces if p.kind == kind]
        assert len(products) == len(expected)
        for product, piece in zip(products, expected, strict=True):
            vertices, faces = _vertices(step, product)
            np.testing.assert_allclose(vertices, piece.mesh.vertices, rtol=0, atol=1e-6)
            assert np.array_equal(vertices, piece.mesh.vertices)  # biểu diễn số thực khứ hồi đúng
            assert np.array_equal(faces, piece.mesh.faces)
            by_kind.setdefault(kind, []).append(vertices)
    # So với chính tệp GLB (float32): làm tròn tọa độ IFC về float32 phải trùng từng bit.
    scene = trimesh.load(BytesIO(build_bridge(infra, "C1", ground=GROUND).glb), file_type="glb", process=False)
    for kind, chunks in by_kind.items():
        glb = np.asarray(scene.geometry[kind].vertices)
        assert np.array_equal(np.vstack(chunks).astype(np.float32), glb.astype(np.float32))


def test_height_origin_is_added_exactly_once(s204: tuple[InfraModel, StepFile, bytes]) -> None:
    _, step, _ = s204
    (conversion,) = step.of("IFCMAPCONVERSION")
    height = conversion.args[4]
    assert height == 12.0
    (column,) = step.of("IFCCOLUMN")
    vertices, _ = _vertices(step, column)
    # Chân trụ là đất nền tuyệt đối, đỉnh là đáy dầm: cao độ tim 12 + 1% x 130 - dày bản 1,8.
    assert vertices[:, 2].min() + height == pytest.approx(GROUND, abs=1e-9)
    assert vertices[:, 2].max() + height == pytest.approx(12 + 1.3 - 1.8, abs=1e-9)
    for placement in step.of("IFCLOCALPLACEMENT"):
        axis = step.get(placement.args[1])
        assert step.get(axis.args[0]).args[0] == [0.0, 0.0, 0.0]


def test_source_values_and_vietnamese_text_round_trip(s204: tuple[InfraModel, StepFile, bytes]) -> None:
    infra, step, _ = s204
    (project,) = step.of("IFCPROJECT")
    assert project.args[2] == "Cầu minh họa S2-04" == infra.project.name
    assert "cần kỹ sư kiểm tra" in project.args[3]
    slabs = step.of("IFCSLAB")
    assert [s.args[2] for s in slabs] == ["Bản mặt cầu nhịp 1", "Bản mặt cầu nhịp 2"]
    props = {}
    for rel in step.of("IFCRELDEFINESBYPROPERTIES"):
        if R(slabs[1].id) in rel.args[4]:
            pset = step.get(rel.args[5])
            assert pset.args[2] == "TCVN_HoSo"
            props = {step.get(p).args[0]: step.get(p).args[2] for p in pset.args[4]}
    assert props == {
        "Lý trình đầu": T("IFCLENGTHMEASURE", 130.0),
        "Lý trình cuối": T("IFCLENGTHMEASURE", 160.0),
        "Chiều dài nhịp": T("IFCLENGTHMEASURE", 30.0),
        "Loại dầm": T("IFCLABEL", "dam"),
        "Chiều dày bản": T("IFCLENGTHMEASURE", 1.8),
    }
    name = "Dự án 'Cầu Ngã Tư Sở' \\ thử 🌉"
    renamed = infra.model_copy(update={"project": infra.project.model_copy(update={"name": name})})
    again = read_step(export_ifc(renamed, corridor=False))
    assert again.of("IFCPROJECT")[0].args[2] == name and again.of("IFCSITE")[0].args[2] == name


def test_ngatu_so_sample_exports_a_deck_without_inventing_substructure() -> None:
    infra = _ngatu_so()
    built = build_ifc(infra, project_key="ngatu-so")
    step = read_step(built.data)
    assert [s.args[2] for s in step.of("IFCSLAB")] == ["Bản mặt cầu nhịp 1"]
    assert not step.of("IFCCOLUMN") and not step.of("IFCBUILDINGELEMENTPROXY")[1:]
    (slab,) = step.of("IFCSLAB")
    vertices, _ = _vertices(step, slab)
    piece = bridge_meshes(infra, "HN01-DEMO-BRIDGE").pieces[0]
    assert np.array_equal(vertices, piece.mesh.vertices)
    # Cầu dài 20 m, bản 6 m, dày 1 m theo hồ sơ.
    extent = vertices.max(axis=0) - vertices.min(axis=0)
    assert extent == pytest.approx((20.0, 6.0, 1.0), abs=1e-9)
    assert len(_segments(step, "IFCALIGNMENTHORIZONTAL")) == 2
    assert [s.args[8].value for s in _segments(step, "IFCALIGNMENTVERTICAL")] == ["CONSTANTGRADIENT"] * 2
    assert any("taluy" in w for w in built.warnings)


def test_landxml_sample_alignment_and_road_body() -> None:
    road = parse_landxml(SAMPLES / "tuyen_mau.xml", crs="EPSG:5897")
    infra = infra_from_road(road)
    step = read_step(export_ifc(infra, project_key="tuyen-mau"))
    segments = _segments(step, "IFCALIGNMENTHORIZONTAL")
    assert len(segments) == len(road.alignment.horizontal) + 1
    assert [s.args[6] for s in segments[:-1]] == [e.length for e in road.alignment.horizontal]
    vertical = _segments(step, "IFCALIGNMENTVERTICAL")
    assert len(vertical) - 1 == len(vertical_segments(road.alignment.vertical))
    assert sum(s.args[3] for s in vertical) == pytest.approx(
        road.alignment.vertical[-1].sta - road.alignment.vertical[0].sta
    )
    pavements = step.of("IFCPAVEMENT")
    assert [p.args[2] for p in pavements] == ["Mặt đường", "Lề"]
    assert all(len(_vertices(step, p)[1]) > 0 for p in pavements)


def _shifted(entry: AlignmentEntry, dx: float, dy: float, dz: float, key: str) -> AlignmentEntry:
    data = entry.model_dump()
    for element in data["alignment"]["horizontal"]:
        if element["type"] == "line":
            element["start"] = (element["start"][0] + dx, element["start"][1] + dy)
    for point in data["alignment"]["vertical"]:
        point["elev"] += dz
    return AlignmentEntry.model_validate(data | {"id": key})


def test_second_alignment_meshes_move_to_the_common_origin() -> None:
    base = _s204()
    second = _shifted(base.alignments[0], 100.0, 50.0, 3.0, "A2")
    bridge = base.structures[0].model_copy(update={"id": "C2", "alignment_id": "A2"})
    infra = InfraModel.model_validate(
        base.model_dump()
        | {
            "alignments": [base.alignments[0].model_dump(), second.model_dump()],
            "cross_sections": [c.model_dump() for c in base.cross_sections]
            + [c.model_copy(update={"alignment_id": "A2"}).model_dump() for c in base.cross_sections],
            "structures": [base.structures[0].model_dump(), Bridge.model_validate(bridge).model_dump()],
        }
    )
    step = read_step(export_ifc(infra, ground=GROUND, corridor=False))
    assert len(step.of("IFCROAD")) == 2 and len(step.of("IFCBRIDGE")) == 2
    assert len(step.of("IFCALIGNMENT")) == 2
    slabs = step.of("IFCSLAB")
    first = bridge_meshes(infra, "C1", ground=GROUND).pieces[0].mesh.vertices
    moved = bridge_meshes(infra, "C2", ground=GROUND).pieces[0].mesh.vertices
    np.testing.assert_allclose(_vertices(step, slabs[0])[0], first, rtol=0, atol=1e-9)
    np.testing.assert_allclose(_vertices(step, slabs[2])[0], moved + (100.0, 50.0, 3.0), rtol=0, atol=1e-6)
    # Tuyến 2 bắt đầu tại (100, 50) trong hệ chung, cao hơn 3 m.
    horizontal = _children(step, "IFCRELNESTS", step.of("IFCALIGNMENTHORIZONTAL")[1])
    assert step.get(step.get(horizontal[0].args[7]).args[2]).args[0] == pytest.approx([100.0, 50.0], abs=1e-9)
    vertical = _children(step, "IFCRELNESTS", step.of("IFCALIGNMENTVERTICAL")[1])
    assert step.get(vertical[0].args[7]).args[4] == pytest.approx(3.0, abs=1e-12)
    # Mốc lý trình đầu tuyến phải có vị trí (IfcPositioningElement.HasPlacement) và nằm đúng đầu từng tuyến.
    starts = []
    for referent in step.of("IFCREFERENT"):
        axes = step.get(step.get(referent.args[5]).args[1])
        starts.append(step.get(axes.args[0]).args[0])
    assert starts[0] == [0.0, 0.0, 0.0]
    assert starts[1] == pytest.approx([100.0, 50.0, 3.0], abs=1e-9)


def test_second_alignment_without_profile_keeps_a_placed_referent() -> None:
    base = _ngatu_so()
    second = _shifted(base.alignments[0], 10.0, 20.0, 0.0, "A2").model_dump()
    second["alignment"]["vertical"] = []
    data = base.model_dump()
    data["alignments"].append(second)
    built = build_ifc(InfraModel.model_validate(data), corridor=False)
    step = read_step(built.data)
    assert any("A2 thiếu trắc dọc" in w for w in built.warnings)
    axes = step.get(step.get(step.of("IFCREFERENT")[1].args[5]).args[1])
    assert step.get(axes.args[0]).args[0] == pytest.approx([10.0, 20.0, 0.0], abs=1e-9)


def test_bridge_that_cannot_be_built_is_kept_with_a_warning() -> None:
    infra = _s204()
    spans = [s.model_copy(update={"deck_depth": None}) for s in infra.structures[0].spans]
    broken = infra.model_copy(update={"structures": [infra.structures[0].model_copy(update={"spans": spans})]})
    built = build_ifc(broken, corridor=False)
    step = read_step(built.data)
    assert len(step.of("IFCBRIDGE")) == 1 and not step.of("IFCSLAB")
    assert any("deck_depth" in w for w in built.warnings)


# --- API ----------------------------------------------------------------------------------------

_ROOT = "/drawing/projects"


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "ifc-viewer", "viewer")
    make_user(db, "ifc-contributor", "contributor")
    with TestClient(create_app(settings)) as c:
        yield c


def test_infra_ifc_endpoint(client: TestClient) -> None:
    headers = login_headers(client, "ifc-contributor")
    body = {"name": "Cầu IFC", "crs": "EPSG:5897", "design_speed_kmh": 100, "terrain": "dong_bang"}
    key = client.post(_ROOT, headers=headers, json=body).json()["id"]
    path = f"{_ROOT}/{key}/infra.ifc"
    assert client.get(path).status_code == 401
    assert client.get(f"{_ROOT}/khong-co/infra.ifc", headers=headers).status_code == 404
    assert client.get(path, headers=headers).status_code == 409
    client.put(f"{_ROOT}/{key}/infra", headers=headers, json=_s204().model_dump(mode="json"))
    assert client.get(path, params={"placed": True}, headers=headers).status_code == 409

    viewer = login_headers(client, "ifc-viewer")
    response = client.get(path, params={"ground_m": GROUND}, headers=viewer)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-step")
    assert f'filename="{key}.ifc"' in response.headers["content-disposition"]
    assert "taluy" in unquote(response.headers["X-Build-Warnings"])
    assert response.content == export_ifc(_s204(), ground=GROUND, project_key=key)
    step = read_step(response.content)
    assert len(step.of("IFCCOLUMN")) == 1

    bare = client.get(path, headers=viewer)
    assert "đất nền" in unquote(bare.headers["X-Build-Warnings"]) and not read_step(bare.content).of("IFCCOLUMN")


def test_distance_along_starts_at_zero_and_the_station_goes_to_a_referent() -> None:
    data = _ngatu_so().model_dump()
    alignment = data["alignments"][0]["alignment"]
    alignment["start_station"] = 1000.0
    for element in alignment["horizontal"]:
        element["sta_start"] += 1000
    for point in alignment["vertical"]:
        point["sta"] += 1000
    for entry in data["cross_sections"]:
        entry["section"]["sta_from"] += 1000
        entry["section"]["sta_to"] += 1000
    for structure in data["structures"]:
        structure["sta_from"] += 1000
        structure["sta_to"] += 1000
    step = read_step(export_ifc(InfraModel.model_validate(data)))
    vertical = _segments(step, "IFCALIGNMENTVERTICAL")
    assert [s.args[2] for s in vertical] == [0.0, 20.0]
    (referent,) = step.of("IFCREFERENT")
    assert referent.args[7] == E("STATION")
    (rel,) = [r for r in step.of("IFCRELDEFINESBYPROPERTIES") if R(referent.id) in r.args[4]]
    pset = step.get(rel.args[5])
    assert pset.args[2] == "Pset_Stationing"
    assert [step.get(p).args[0:3] for p in pset.args[4]] == [["Station", UNSET, T("IFCLENGTHMEASURE", 1000.0)]]
    assert len(step.of("IFCSLAB")) == 1
