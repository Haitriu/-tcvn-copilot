"""Bộ đọc STEP và bộ đọc tim tuyến IFC 4.3.

Đáp án của `tuyen_ifc_viet_tay.ifc` tính tay từ đề bài ghi trong tệp (xem samples/drawing/SOURCES.md), không lấy
từ bộ xuất hay bộ hình học của dự án.
"""

import json
import time
from collections.abc import Iterator
from math import cos, dist, pi, sin

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.geo import SAMPLE_DIR, from_wgs84, to_wgs84
from app.drawing.geometry import curvature_at, elev_at, grade_at, point_at, sample_stations, tangent_at
from app.drawing.legal import ifc_text
from app.drawing.models import Project, Superelevation
from app.drawing.parsers import step
from app.drawing.parsers.dxf import DxfPlacement
from app.drawing.parsers.ifc import IfcError, _Frame, _vertical, parse_ifc, read_ifc_plan
from app.drawing.parsers.landxml import parse_landxml
from app.drawing.parsers.step import Enum, Ref, StepError, StepFile, Typed
from app.infra import infra_from_road
from app.infra.ifc import export_ifc
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

HAND = (SAMPLE_DIR / "tuyen_ifc_viet_tay.ifc").read_bytes()
PROJECT = Project(name="Dự án", crs="EPSG:5897", design_speed_kmh=60, road_class="do_thi", terrain="dong_bang")


def _step(body: str, schema: str = "IFC4X3_ADD2") -> bytes:
    return (
        f"ISO-10303-21;\nHEADER;\nFILE_SCHEMA(('{schema}'));\nENDSEC;\nDATA;\n{body}\nENDSEC;\nEND-ISO-10303-21;\n"
    ).encode("latin-1")


def _swap(*pairs: tuple[str, str]) -> bytes:
    text = HAND.decode()
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text.encode()


# --- Bộ đọc STEP ---------------------------------------------------------------------------------


def test_step_values_comments_and_line_breaks() -> None:
    data = _step(
        """/* chú thích ; có #9=IFCX(1); */
#1 = IFCTHU ( 1, -2.5E-3,\r\n 3., .T., $ , *, #2 /* ( */ , ( ( 1 , 2 ) , () , (#1) ),
  IFCLENGTHMEASURE( 7.5 ), "0AF" ) ;#2=ifcthu('a;b''c)','http://x/*y*/z');"""
    )
    file = StepFile(data)
    assert file.schema == "IFC4X3_ADD2"
    assert file.ids == {"IFCTHU": [1, 2]}
    assert file.args(1) == [
        1, -0.0025, 3.0, Enum("T"), None, None, Ref(2), [[1, 2], [], [Ref(1)]], Typed("IFCLENGTHMEASURE", 7.5), "0AF",
    ]  # fmt: skip
    assert file.args(2) == ["a;b'c)", "http://x/*y*/z"]


@pytest.mark.parametrize(
    ("raw", "text"),
    [
        (r"Tuy\X2\1EBF\X0\n \X2\0111\X0\\X2\01B01EDD\X0\ng", "Tuyến đường"),
        (r"\X4\0001F6A7\X0\!", "\U0001f6a7!"),
        (r"\X\EDt", "ít"),
        (r"th\S\u", "th\u00f5"),
        (r"\PB\\S\1", "\u0105"),  # ISO 8859-2, 0xB1
        (r"C:\\X2\\a", r"C:\X2\a"),
        ("ngắt\r\n dòng".encode().decode("latin-1"), "ngắt dòng"),
        (r"mã hỏng \X2\12".encode().decode("latin-1"), r"mã hỏng \X2\12"),
    ],
)
def test_step_strings(raw: str, text: str) -> None:
    assert StepFile(_step(f"#1=IFCX('{raw}');")).args(1) == [text]


@pytest.mark.parametrize(
    "body", ["#1=IFCX(1", "#1=IFCX('a);", "#1=IFCX(1);/* ho", "#1=IFCX(1); rác (;", "#1=IFCX(1);#1=IFCX(2);"]
)
def test_step_rejects_broken_files(body: str) -> None:
    with pytest.raises(StepError):
        StepFile(_step(body))


@pytest.mark.parametrize("args", ["1,", "1 2", "(1", ",1", "IFCA(1,2)", "@", "#", "9" * 5000])
def test_step_rejects_broken_values(args: str) -> None:
    with pytest.raises(StepError):
        StepFile(_step(f"#1=IFCX({args});")).args(1)


def test_step_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(StepError, match="không phải STEP"):
        StepFile(b"<LandXML/>")
    with pytest.raises(StepError, match="lồng quá"):
        StepFile(_step("#1=IFCX(" + "(" * 50_000 + ")" * 50_000 + ");")).args(1)
    with pytest.raises(StepError, match="#7"):
        StepFile(_step("#1=IFCX(#7);")).args(7)
    # Tệp cố tình gây quét lại nhiều lần phải bị từ chối nhanh.
    started = time.monotonic()
    for body in ("/* " * 1_000_000, "#1=A('" + "''" * 1_000_000, "#1=A(" + "/" * 2_000_000, "#1=A(/*" * 500_000):
        with pytest.raises(StepError):
            StepFile(_step(body))
    assert time.monotonic() - started < 10
    monkeypatch.setattr(step, "MAX_ENTITIES", 2)
    with pytest.raises(StepError, match="2 thực thể"):
        StepFile(_step("#1=A();#2=A();#3=A();"))
    monkeypatch.setattr(step, "MAX_BYTES", 10)
    with pytest.raises(StepError, match="lớn hơn"):
        StepFile(_step(""))


# --- Tệp viết tay: đơn vị mm, góc độ, trục X của tệp hướng Bắc --------------------------------------


def test_hand_written_horizontal() -> None:
    model = parse_ifc(HAND, PROJECT)
    assert model.project == PROJECT
    assert model.source.format == "ifc"
    assert model.alignment.start_station == 1000
    kinds = [(e.type, e.length) for e in model.alignment.horizontal]
    arc = 300 * pi / 6  # cung 30 độ
    expected = [
        ("line", 200), ("arc", arc), ("line", 100), ("spiral", 60), ("arc", 80), ("spiral", 60), ("line", 150),
    ]  # fmt: skip
    assert [k for k, _ in kinds] == [k for k, _ in expected]
    assert [v for _, v in kinds] == pytest.approx([v for _, v in expected], abs=1e-6)
    left, right = model.alignment.horizontal[1], model.alignment.horizontal[4]
    assert (left.dir, left.radius) == ("left", pytest.approx(300))
    assert (right.dir, right.radius) == ("right", pytest.approx(400))
    assert model.alignment.horizontal[3].A == pytest.approx((400 * 60) ** 0.5)

    # Đông = 594000 - y, Bắc = 2278900 + x, với x, y tính tay trong hệ trục của tệp.
    x3, y3 = 200 + 300 * sin(pi / 6), 300 * (1 - cos(pi / 6))
    x4, y4 = x3 + 100 * cos(pi / 6), y3 + 100 * sin(pi / 6)
    # Clothoid 60 m tới R400: góc 60/800 = 0,075 rad, chuỗi Fresnel cho (59,966259; 1,499397).
    u, v = 59.966259, 1.499397
    x5, y5 = x4 + u * cos(pi / 6) + v * sin(pi / 6), y4 + u * sin(pi / 6) - v * cos(pi / 6)
    for sta, (x, y) in {
        1000: (0, 0), 1200: (200, 0), 1200 + arc: (x3, y3), 1300 + arc: (x4, y4), 1360 + arc: (x5, y5),
    }.items():  # fmt: skip
        assert dist(point_at(model, sta), (594000 - y, 2278900 + x)) < 1e-4
    assert tangent_at(model, 1000) == pytest.approx(0)
    assert tangent_at(model, 1250 + arc) == pytest.approx(330)  # rẽ trái 30 độ
    end = 1650 + 157.079632679  # tệp ghi chiều dài cung tới 1e-6 mm
    # Hai clothoid 0,075 rad và cung 80/400 = 0,2 rad cùng rẽ phải.
    assert tangent_at(model, end) == pytest.approx(330 + (0.35 * 180 / pi), abs=1e-6)
    assert curvature_at(model, 1330 + arc) == pytest.approx(-1 / 800)  # giữa clothoid
    assert dist(point_at(model, end), (594000 - 183.901910, 2278900 + 770.898853)) < 1e-4


def test_hand_written_vertical() -> None:
    model = parse_ifc(HAND, PROJECT)
    points = [(p.sta, p.elev, p.curve_length) for p in model.alignment.vertical]
    end = 1650 + 50 * pi
    # Gốc cao độ 5 m + 7 m; đỉnh cách đầu 350 m: 12 + 0,02 x 350 = 19 m.
    assert points[0] == pytest.approx((1000, 12, None))
    assert points[1] == pytest.approx((1350, 19, 100))
    assert points[2] == pytest.approx((end, 19 - 0.01 * (end - 1350), None), abs=1e-6)
    assert elev_at(model, 1350) == pytest.approx(19 - 0.03 * 100 / 8)
    assert (grade_at(model, 1100), grade_at(model, 1500)) == pytest.approx((2, -1))
    assert model.typical_sections == []
    assert [w for w in model.source.warnings if "mặt cắt" in w] == model.source.warnings


def test_without_project_takes_name_and_crs_from_file() -> None:
    project = parse_ifc(SAMPLE_DIR / "tuyen_ifc_viet_tay.ifc").project
    assert (project.name, project.crs) == ("Tuyến chính", "EPSG:5897")


def test_missing_profile_is_reported_not_invented() -> None:
    model = parse_ifc(_swap(("(#30,#60,#80)", "(#30,#80)")), PROJECT)
    assert model.alignment.vertical == []
    assert any("trắc dọc" in w for w in model.source.warnings)


def test_station_defaults_to_zero_with_warning_and_follows_linear_placement() -> None:
    model = parse_ifc(_swap(("(#30,#60,#80)", "(#30,#60)")), PROJECT)
    assert model.alignment.start_station == model.alignment.vertical[0].sta == 0
    assert any("lý trình đầu tuyến" in w for w in model.source.warnings)
    # Mốc Km 1+000 đặt cách đầu tuyến 250 m thì đầu tuyến là 750 m.
    placed = _swap(
        (
            "#81=IFCLOCALPLACEMENT($,#11);",
            """#81=IFCLINEARPLACEMENT($,#90,$);#90=IFCAXIS2PLACEMENTLINEAR(#91,$,$);
            #91=IFCPOINTBYDISTANCEEXPRESSION(IFCLENGTHMEASURE(250000.),$,$,$,#30);""",
        )
    )
    assert parse_ifc(placed, PROJECT).alignment.start_station == 750


def test_alignment_placement_is_applied_once() -> None:
    """Tuyến lệch (10; 0; 3) m, quay 90 độ, trong phép đặt cha lệch (0; 20) m và cũng quay 90 độ."""
    moved = _swap(
        (
            "#21=IFCLOCALPLACEMENT($,#11);",
            """#21=IFCLOCALPLACEMENT(#94,#90);#90=IFCAXIS2PLACEMENT3D(#91,#92,#93);
            #91=IFCCARTESIANPOINT((10000.,0.,3000.));#92=IFCDIRECTION((0.,0.,1.));#93=IFCDIRECTION((0.,1.,0.));
            #94=IFCLOCALPLACEMENT($,#95);#95=IFCAXIS2PLACEMENT3D(#96,#92,#93);#96=IFCCARTESIANPOINT((0.,20000.,0.));""",
        ),
        ("#81=IFCLOCALPLACEMENT($,#11);", "#81=IFCLOCALPLACEMENT(#21,#11);"),
    )
    model = parse_ifc(moved, PROJECT)
    assert model.alignment.start_station == 1000
    # Trong tệp: đầu tuyến (0, 30), hướng -x; sang lưới: Đông = 594000 - 30, Bắc = 2278900, đi về phía Nam.
    assert point_at(model, 1000) == pytest.approx((593970, 2278900))
    assert point_at(model, 1200) == pytest.approx((593970, 2278700))
    assert elev_at(model, 1000) == pytest.approx(15)
    tilted = moved.replace(b"#92=IFCDIRECTION((0.,0.,1.))", b"#92=IFCDIRECTION((0.,1.,1.))")
    with pytest.raises(IfcError, match="nghiêng"):
        parse_ifc(tilted, PROJECT)


def test_crs_mismatch_is_an_error_and_missing_crs_a_warning() -> None:
    with pytest.raises(IfcError, match="EPSG:5897.*EPSG:3405"):
        parse_ifc(HAND, PROJECT.model_copy(update={"crs": "EPSG:3405"}))
    named = parse_ifc(_swap(("'EPSG:5897'", "'VN-2000 KTT 105'")), PROJECT)
    assert any("VN-2000 KTT 105" in w for w in named.source.warnings)
    bare = parse_ifc(_swap(("#13=IFCMAPCONVERSION(#10,#14,594000.,2278900.,5.,0.,1.,0.001);", "")), PROJECT)
    assert point_at(bare, 1200) == pytest.approx((200, 0))
    assert any("IfcMapConversion" in w for w in bare.source.warnings)


def test_map_scale_unit_mismatch() -> None:
    unscaled = parse_ifc(_swap(("5.,0.,1.,0.001)", "5.,0.,1.,$)")), PROJECT)
    assert unscaled.alignment == parse_ifc(HAND, PROJECT).alignment
    assert any("hệ số đổi đơn vị" in w for w in unscaled.source.warnings)
    with pytest.raises(IfcError, match="Tỉ lệ"):
        parse_ifc(_swap(("5.,0.,1.,0.001)", "5.,0.,1.,0.01)")), PROJECT)


def test_flat_circular_vertical_curve_is_read_as_a_parabola() -> None:
    parabola = parse_ifc(HAND, PROJECT)
    model = parse_ifc(_swap(_curved_profile("CIRCULARARC")), PROJECT)
    assert model.alignment.vertical == parabola.alignment.vertical
    # Cung tròn qua điểm đầu (0; 13,5 + 5), dốc 2% rồi -1% trên 100 m, tính theo hình học đường tròn.
    s0, s1 = 0.02 / (1 + 0.02**2) ** 0.5, -0.01 / (1 + 0.01**2) ** 0.5
    r = 100 / (s1 - s0)
    for x in (25, 50, 75):
        exact = elev_at(parabola, 1300) + r * ((1 - s0**2) ** 0.5 - (1 - (s0 + x / r) ** 2) ** 0.5)
        assert elev_at(model, 1300 + x) == pytest.approx(exact, abs=0.001)
    assert any("1 cong đứng dạng cung tròn" in w and "mm" in w for w in model.source.warnings)


def test_steep_circular_vertical_curve_is_refused() -> None:
    row = [None, None, 0.0, 200.0, 10.0, 0.3, -0.3, None, Enum("CIRCULARARC")]
    with pytest.raises(ValueError, match="lệch .* m so với parabol"):
        _vertical([row], _Frame(), 1.0, 0.0, 200.0, [])


def _curved_profile(kind: str) -> tuple[str, str]:
    return "0.02,-0.01,$,.PARABOLICARC.", f"0.02,-0.01,$,.{kind}."


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("60000.,$,.CLOTHOID.);\n#46", "60000.,$,.BLOSSCURVE.);\n#46"), "BLOSSCURVE"),
        (_curved_profile("CLOTHOID"), "CLOTHOID"),
        (("0.02,-0.01,$,.PARABOLICARC.", "0.02,-0.01,5000000.,.CIRCULARARC."), "ghi bán kính 5000 m"),
        (("0.,-400000.,60000.", "900000.,-400000.,60000."), "Clothoid"),
        (("0.,-400000.,60000.", "-900000.,-400000.,60000."), "hở"),
        (("0.,-400000.,60000.", "0.,400000.,60000."), "hở"),
        (("0.,-400000.,60000.", "0.,-400001.5,60000."), "không khớp cung tròn"),
        (("(350000.,40192.378865)", "(350000.,40212.378865)"), "hở"),
        (("30.,0.,-400000.", "31.,0.,-400000."), "không liên tục"),
        ((".LENGTHUNIT.,.MILLI.", ".LENGTHUNIT.,.CENTI."), "Tỉ lệ"),
        (("(#3,#4)", "(#4)"), "đơn vị chiều dài"),
        (("(#3,#4)", "(#3,#7)"), "hở"),  # góc ghi độ nhưng khai báo radian
        (("400000.,407079.632679,13500.", "400000.,407079.632679,13600."), "Trắc dọc không liên tục"),
        (("#59=IFCCARTESIANPOINT((770898.853461,183901.909574));", ""), "IFCCARTESIANPOINT"),
        (("200000.,$,.LINE.", "'dài',$,.LINE."), "chiều dài đoạn"),
        (("200000.,$,.LINE.", "1.E999,$,.LINE."), "chiều dài đoạn"),
        (("#21=IFCLOCALPLACEMENT($,#11)", "#21=IFCLOCALPLACEMENT(#21,#11)"), "vòng"),
        (("IFCPLANEANGLEMEASURE(1.7453292519943295E-2),#7", "IFCPLANEANGLEMEASURE(1.),#4"), "vòng"),
        (("(#30,#60,#80)", "(#60,#80)"), "chỉ có hình khối"),
        (("(#30,#60,#80)", "(#30,#60,#80,#30)"), "nhiều bình đồ"),
        (("'IFC4X3_ADD2'", "'IFC2X3'"), "IFC2X3.*hình khối"),
        (("'IFC4X3_ADD2'", "'IFC4'"), "IFC4.*hình khối"),
    ],
)
def test_unsupported_or_wrong_files_are_refused(change: tuple[str, str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_ifc(_swap(change), PROJECT)


@pytest.mark.parametrize("schema", ["IFC4X3", "IFC4X3_ADD1", "IFC4X3_TC1"])
def test_schema_variants(schema: str) -> None:
    assert parse_ifc(_swap(("'IFC4X3_ADD2'", f"'{schema}'")), PROJECT).alignment.start_station == 1000


def test_every_damaged_file_fails_with_a_readable_error() -> None:
    """Bỏ lần lượt từng thực thể: hoặc vẫn đọc được, hoặc báo lỗi có chủ đích, không bao giờ lộ lỗi lạ."""
    lines = HAND.decode().split("\n#")
    for i in range(1, len(lines)):
        for change in ("", "#999=IFCX();"):
            damaged = "\n#".join(lines[:i]) + "\n" + change + "\n#".join(["", *lines[i + 1 :]])
            if i == len(lines) - 1:
                damaged += "\nENDSEC;\nEND-ISO-10303-21;"
            try:
                parse_ifc(damaged.encode(), PROJECT)
            except (IfcError, StepError):
                pass


# --- Nhiều tuyến ------------------------------------------------------------------------------------

_SECOND = """#100=IFCALIGNMENT('1Viet0Tay0Tuyen00002$$',$,'Nh\\X2\\00E1\\X0\\nh',$,$,#21,$,$);
#101=IFCRELNESTS('1Viet0Tay0Quan0he0001$',$,$,$,#100,(#102));
#102=IFCALIGNMENTHORIZONTAL('1Viet0Tay0BinhDo0001$$',$,$,$,$,$,$);
#103=IFCRELNESTS('1Viet0Tay0Quan0he0002$',$,$,$,#102,(#104));
#104=IFCALIGNMENTSEGMENT('1Viet0Tay0DoanH00001$$',$,$,$,$,$,$,#105);
#105=IFCALIGNMENTHORIZONTALSEGMENT($,$,#52,90.,-500000.,-500000.,100000.,$,.CIRCULARARC.);
#1="""


def _two() -> bytes:
    return _swap(("\n#1=", "\n" + _SECOND))


def test_several_alignments_are_never_guessed() -> None:
    with pytest.raises(IfcError, match="2 tuyến.*Nhánh, Tuyến chính"):
        parse_ifc(_two(), PROJECT)
    plan = read_ifc_plan(_two(), PROJECT)
    assert not plan.default_layer
    assert [(c.layer, c.part, c.segments, c.arcs) for c in plan.candidates] == [("Nhánh", 1, 1, 1), ("Tuyến chính", 2, 7, 2)]
    assert from_wgs84("EPSG:5897", plan.candidates[1].line[0]) == pytest.approx((594000, 2278900), abs=0.01)
    # Tuyến bắt đầu bằng cung: thêm đoạn thẳng dài 0 để giữ gốc và hướng.
    branch = parse_ifc(_two(), PROJECT, part=1)
    assert [(e.type, e.length) for e in branch.alignment.horizontal] == [("line", 0), ("arc", 100)]
    assert point_at(branch, 100) == pytest.approx((594000 - 500 * sin(0.2), 2278900 + 500 * (1 - cos(0.2))))
    assert any("Nhánh" in w for w in branch.source.warnings)
    assert parse_ifc(_two(), PROJECT, part=2).alignment == parse_ifc(HAND, PROJECT).alignment
    with pytest.raises(IfcError, match="tuyến số 3"):
        parse_ifc(_two(), PROJECT, part=3)


def test_plan_reports_unusable_alignment() -> None:
    broken = _two().replace(b"100000.,$,.CIRCULARARC.", b"100000.,$,.HELMERTCURVE.")
    plan = read_ifc_plan(broken, PROJECT)
    assert [c.part for c in plan.candidates] == [2]
    assert any("Nhánh" in w and "HELMERTCURVE" in w for w in plan.warnings)


def test_child_alignment_shares_the_horizontal_of_its_parent() -> None:
    child = """#100=IFCALIGNMENT('1Viet0Tay0Tuyen00002$$',$,'Con',$,$,#21,$,$);
#101=IFCRELNESTS('1Viet0Tay0Quan0he0001$',$,$,$,#100,(#60));
#102=IFCRELAGGREGATES('1Viet0Tay0Quan0he0002$',$,$,$,#20,(#100));\n#1="""
    model = parse_ifc(_swap(("\n#1=", "\n" + child), ("(#30,#60,#80)", "(#30,#80)")), PROJECT)
    assert model.alignment == parse_ifc(HAND, PROJECT).alignment


# --- Siêu cao đường bộ (mốc SUPERELEVATIONEVENT) ------------------------------------------------------

# Cung trái R300 nằm ở 1200..1357 m, cung phải R400 ở 1517..1597 m; phía bụng là bên trái rồi bên phải.
RISE = [
    (150, "BOTH", -0.02), (200, "LEFT", -0.04), (200, "RIGHT", 0.04), (357, "LEFT", -0.04), (357, "RIGHT", 0.04),
    (450, "BOTH", -0.02), (517, "LEFT", 0.06), (517, "RIGHT", -0.06), (597, "LEFT", 0.06), (597, "RIGHT", -0.06),
    (700, "BOTH", -0.02),
]
ROWS = [(1150, -2, -2), (1200, -4, 4), (1357, -4, 4), (1450, -2, -2), (1517, 6, -6), (1597, 6, -6), (1700, -2, -2)]


def _events(events: list[tuple[float, str, float]], *swaps: tuple[str, str], station: bool = False, owner: str = "") -> bytes:
    """Thêm các mốc vào tệp viết tay (đơn vị mm). `station`: ghi vị trí bằng Pset_Stationing thay cho khoảng cách."""
    lines, refs = [], []
    for i, (along, side, slope) in enumerate(events):
        n = 1000 + 10 * i
        refs.append(f"#{n}")
        place = "#21" if station else f"#{n + 1}"
        lines.append(
            f"#{n}=IFCREFERENT('g{n}',$,'M{i}',$,$,{place},$,.SUPERELEVATIONEVENT.);"
            f"#{n + 1}=IFCLINEARPLACEMENT($,#{n + 2},$);#{n + 2}=IFCAXIS2PLACEMENTLINEAR(#{n + 3},$,$);"
            f"#{n + 3}=IFCPOINTBYDISTANCEEXPRESSION(IFCLENGTHMEASURE({along * 1000.0}),$,$,$,#30);"
            f"#{n + 4}=IFCPROPERTYSET('p{n}',$,'Pset_Superelevation',$,(#{n + 5},#{n + 6}));"
            f"#{n + 5}=IFCPROPERTYENUMERATEDVALUE('Side',$,(IFCLABEL('{side}')),$);"
            f"#{n + 6}=IFCPROPERTYSINGLEVALUE('Superelevation',$,IFCRATIOMEASURE({float(slope)!r}),$);"
            f"#{n + 7}=IFCRELDEFINESBYPROPERTIES('r{n}',$,$,$,(#{n}),#{n + 4});"
        )
        if station:
            lines.append(
                f"#{n + 8}=IFCPROPERTYSET('s{n}',$,'Pset_Stationing',$,(#{n + 9}));"
                f"#{n + 9}=IFCPROPERTYSINGLEVALUE('Station',$,IFCLENGTHMEASURE({(along + 1000) * 1000.0}),$);"
                f"#{n + 500}=IFCRELDEFINESBYPROPERTIES('t{n}',$,$,$,(#{n}),#{n + 8});"
            )
    nested = "" if owner else "," + ",".join(refs)
    return _swap(("(#30,#60,#80)", f"(#30,#60,#80{nested})"), ("\n#1=", "\n" + "\n".join(lines) + "\n#1="), *swaps)


def _table(data: bytes) -> tuple[list[tuple[float, float, float]], str]:
    model = parse_ifc(data, PROJECT)
    assert model.alignment.start_station == 1000
    return [(r.sta, r.left_pct, r.right_pct) for r in model.alignment.superelevation], " ".join(model.source.warnings)


@pytest.mark.parametrize("station", [False, True])
def test_superelevation_reads_both_sign_conventions(station: bool) -> None:
    rows, warnings = _table(_events(RISE, station=station))
    assert rows == ROWS
    assert "Đã đọc siêu cao từ 7 lý trình" in warnings
    # Quy ước của tài liệu IFC 4.3: rẽ phải dương, hai bên cùng dấu. Dốc hai mái khi đó ghi trái âm, phải dương.
    spec = [e for e in RISE if e[1] != "BOTH"]
    spec = [(sta, side, -slope if side == "RIGHT" else slope) for sta, side, slope in spec]
    for sta in (150, 450, 700):
        spec += [(sta, "LEFT", -0.02), (sta, "RIGHT", 0.02)]
    assert _table(_events(spec, station=station))[0] == ROWS


def test_superelevation_stations_follow_the_grid_scale() -> None:
    """Hệ số tỉ lệ lưới kéo dài bình đồ thì mốc siêu cao vẫn nằm đúng đầu và cuối đường cong."""
    model = parse_ifc(_events(RISE, ("5.,0.,1.,0.001)", "5.,0.,1.,0.0010005)")), PROJECT)
    arc = model.alignment.horizontal[1]
    assert arc.sta_start == pytest.approx(1200.1)
    assert model.alignment.superelevation[1].sta == pytest.approx(arc.sta_start)


def test_superelevation_both_sides_equal_follow_the_ifc_sign() -> None:
    both = [(200, "BOTH", -0.04), (357, "BOTH", -0.04), (517, "BOTH", 0.06), (597, "BOTH", 0.06)]
    assert _table(_events(both))[0] == [(1200, -4, 4), (1357, -4, 4), (1517, 6, -6), (1597, 6, -6)]


def test_superelevation_sides_with_different_stations_are_interpolated() -> None:
    extra = [*RISE, (175, "LEFT", -0.02)]
    rows, _ = _table(_events(extra))
    assert rows[:3] == [(1150, -2, -2), (1175, -2, 1), (1200, -4, 4)]


@pytest.mark.parametrize(
    ("events", "reason"),
    [
        ([(sta, side, -slope) for sta, side, slope in RISE if side != "BOTH"], "không về phía bụng"),
        ([*RISE[:6], (517, "LEFT", -0.06), (517, "RIGHT", 0.06), (597, "BOTH", 0), RISE[-1]], "không về phía bụng"),
        ([(150, "BOTH", -0.02), (700, "BOTH", -0.02), (200, "LEFT", -0.06), (357, "LEFT", -0.06),
          (517, "LEFT", 0.06), (597, "LEFT", 0.06)], "hai cách"),
        ([*RISE, (200, "LEFT", -0.05)], "hai trị số tại lý trình 1200"),
        ([*RISE, (900, "BOTH", -0.02)], "ngoài tuyến"),
        ([*RISE, (-5, "BOTH", -0.02)], "ngoài tuyến"),
        ([*RISE, (100, "LEFT", -0.02)], "không cùng điểm đầu"),
        ([e for e in RISE if e[1] == "LEFT"], "không cùng điểm đầu"),
        ([*RISE, (650, "BOTH", 6)], "tỉ số"),
        ([*RISE, (650, "MIDDLE", 0.02)], "thiếu bên hoặc trị số"),
    ],
)
def test_unclear_superelevation_is_dropped_as_a_whole(events: list, reason: str) -> None:
    rows, warnings = _table(_events(events))
    assert rows == []
    assert "Không dùng siêu cao trong IFC" in warnings and reason in warnings


def test_superelevation_without_a_position_or_an_alignment_is_reported() -> None:
    rows, warnings = _table(_events(RISE, ("IFCPOINTBYDISTANCEEXPRESSION(IFCLENGTHMEASURE(700000.0)",
                                           "IFCPOINTBYDISTANCEEXPRESSION(IFCPARAMETERVALUE(0.9)")))
    assert rows == [] and "mốc M10 không ghi vị trí" in warnings
    rows, warnings = _table(_events(RISE, owner="none"))
    assert rows == [] and "Có 11 mốc siêu cao không gắn với tuyến nào" in warnings


@pytest.mark.parametrize("start", [0.0, 1234.567])
def test_superelevation_survives_export(start: float) -> None:
    """Kể cả bảng nghiêng ngược chiều cong: tệp do dự án xuất thì đọc đúng số, để phần kiểm tra báo lỗi."""
    source = parse_ifc(_events(RISE), PROJECT)
    alignment = source.alignment
    for row in (*alignment.horizontal, *alignment.vertical, *alignment.superelevation):
        field = "sta" if hasattr(row, "sta") else "sta_start"
        setattr(row, field, getattr(row, field) - 1000 + start)
    alignment.start_station = start
    for table in (alignment.superelevation, [Superelevation(sta=r.sta, left_pct=r.right_pct, right_pct=r.left_pct) for r in alignment.superelevation]):
        alignment.superelevation = table
        back = parse_ifc(export_ifc(infra_from_road(source)), PROJECT)
        assert back.alignment.start_station == start
        assert not any("gãy" in w for w in back.source.warnings)
        got = [(r.sta, r.left_pct, r.right_pct) for r in back.alignment.superelevation]
        assert got == [pytest.approx((r.sta, r.left_pct, r.right_pct), abs=1e-6) for r in table]


# --- Vòng kín với bộ xuất ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["tuyen_mau", "tuyen_sach"])
@pytest.mark.parametrize("start", [0.0, 1234.567])
def test_export_then_read_back(name: str, start: float) -> None:
    source = parse_landxml(SAMPLE_DIR / f"{name}.xml")
    alignment = source.alignment
    alignment.start_station = start
    for row in (*alignment.horizontal, *alignment.vertical):
        field = "sta" if hasattr(row, "sta") else "sta_start"
        setattr(row, field, getattr(row, field) + start)
    for section in source.typical_sections:
        section.sta_from, section.sta_to = section.sta_from + start, section.sta_to + start
    back = parse_ifc(export_ifc(infra_from_road(source)), source.project)
    assert back.source.warnings == []
    assert back.typical_sections == source.typical_sections
    assert back.alignment.start_station == start
    for a, b in zip(back.alignment.horizontal, alignment.horizontal, strict=True):
        assert (a.type, getattr(a, "dir", None)) == (b.type, getattr(b, "dir", None))
        assert (a.sta_start, a.length) == pytest.approx((b.sta_start, b.length), abs=1e-6)
        for key in ("radius", "A"):
            if hasattr(b, key):
                assert getattr(a, key) == pytest.approx(getattr(b, key), rel=1e-9)
    for a, b in zip(back.alignment.vertical, alignment.vertical, strict=True):
        assert (a.sta, a.elev, a.curve_length) == pytest.approx((b.sta, b.elev, b.curve_length), abs=1e-6)
    for sta in sample_stations(source, 20):
        assert dist(point_at(back, sta), point_at(source, sta)) < 1e-4
        assert elev_at(back, sta) == pytest.approx(elev_at(source, sta), abs=1e-6)
        assert grade_at(back, sta) == pytest.approx(grade_at(source, sta), abs=1e-6)


# --- API ----------------------------------------------------------------------------------------------


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "designer", "contributor")
    with TestClient(create_app(settings)) as client:
        client.headers.update(login_headers(client, "designer"))
        yield client


_BRIDGE = {
    "id": "C1", "sta_from": 1800, "ground_m": 5, "spans": [{"length": 40, "girder_type": "Dầm I", "deck_depth": 2}] * 2,
    "pier": {"type": "Trụ đặc", "along": 1.8, "across": 5}, "abutment": {"type": "Mố chữ U", "length": 3},
}  # fmt: skip


def _project(client: TestClient, **changes: object) -> str:
    created = client.post("/drawing/projects", json=PROJECT.model_dump() | {"road_class": "cao_toc", "design_speed_kmh": 100} | changes)
    return f"/drawing/projects/{created.json()['id']}"


def _process(client: TestClient, url: str) -> dict:
    job = client.post(url + "/process").json()
    assert client.get(f"/jobs/{job['job_id']}").json()["status"] == "succeeded"
    return client.get(url + "/model").json()["model"]


def test_exported_ifc_gives_the_same_review_as_landxml(client: TestClient) -> None:
    data = (SAMPLE_DIR / "tuyen_mau.xml").read_bytes()
    ifc = export_ifc(infra_from_road(parse_landxml(data)))
    results = []
    for name, content in (("tuyen_mau.xml", data), ("tuyen_mau.IFC", ifc)):
        url = _project(client)
        assert client.post(url + "/files", files={"file": (name, content)}).status_code == 200
        _process(client, url)
        found = client.get(url + "/violations").json()
        results.append([(v["rule_id"], round(v["sta_from"], 3), round(v["sta_to"], 3), round(v["measured"]["value"], 6)) for v in found])
        assert client.get(url + "/corridor.glb").status_code == 200
    assert results[0] and results[0] == results[1]
    revisions = client.get(url + "/revisions").json()
    assert [(r["filename"], r["format"]) for r in revisions] == [("tuyen_mau.IFC", "ifc")]

    # Đi tiếp: khai báo cầu trên tuyến lấy từ IFC, xuất IFC có cầu rồi đọc lại vẫn đúng tuyến đó.
    placed = client.post(url + "/infra/bridge", json=_BRIDGE)
    assert placed.status_code == 200, placed.text
    exported = client.get(url + "/infra.ifc", params={"placed": True, "ground_m": 5})
    assert exported.status_code == 200 and b"IFCBRIDGE(" in exported.content
    back, source = parse_ifc(exported.content), parse_landxml(data)
    for sta in (0, 850, 2700, 3000, 5000):
        assert dist(point_at(back, sta), point_at(source, sta)) < 1e-4
    assert client.post(url + "/variants", json={"budget": 20}).status_code == 200


def test_upload_choose_and_reject_through_api(client: TestClient) -> None:
    url = _project(client)
    many = {"file": ("nhieu.ifc", _two())}
    refused = client.post(url + "/files", files=many)
    assert refused.status_code == 422 and "Tuyến chính" in refused.json()["detail"]
    plan = client.post(url + "/ifc-plan", files=many)
    assert plan.status_code == 200 and len(plan.json()["candidates"]) == 2
    chosen = client.post(url + "/files", params={"layer": "Tuyến chính", "part": 2}, files=many)
    assert chosen.status_code == 200, chosen.text
    model = _process(client, url)
    assert model["source"]["format"] == "ifc" and model["source"]["file"] == "nhieu.ifc"
    assert len(model["alignment"]["horizontal"]) == 7
    assert any("chưa dựng được thân đường" in w for w in model["source"]["warnings"])
    assert client.get(url + "/corridor.glb").status_code == 409
    refused = client.post(url + "/infra/bridge", json=_BRIDGE)
    assert refused.status_code == 422 and "mặt cắt" in str(refused.json()["detail"])
    assert client.get(url + "/legal").json()["source"] == "nhieu.ifc"
    for name, data in (("a.xml", HAND), ("a.ifc", b"?"), ("a.ifc", _step("", "IFC2X3"))):
        assert client.post(url + "/ifc-plan", files={"file": (name, data)}).status_code == 422
    assert client.post(url + "/files", files={"file": ("a.ifc", _step("", "IFC2X3"))}).status_code == 422
    other = _project(client, crs="EPSG:3405")
    assert "EPSG:3405" in client.post(other + "/files", files={"file": ("a.ifc", HAND)}).json()["detail"]


def test_legal_reads_text_of_ifc() -> None:
    text = "#1=IFCPROPERTYSINGLEVALUE('Ti\\X2\\00EA\\X0\\u chu\\X2\\1EA9\\X0\\n',$,IFCLABEL('TCVN 5729:2012'),$);"
    assert list(ifc_text(_step(text))) == [
        ("Tiêu chuẩn", "IFCPROPERTYSINGLEVALUE #1"),
        ("TCVN 5729:2012", "IFCPROPERTYSINGLEVALUE #1"),
    ]


def test_sections_from_the_project_property_set_are_validated() -> None:
    source = parse_landxml(SAMPLE_DIR / "tuyen_mau.xml")
    source.typical_sections = source.typical_sections[:1]
    data = export_ifc(infra_from_road(source))
    width = json.dumps(source.typical_sections[0].elements[0].width).encode()
    broken = data.replace(b'"width":' + width, b'"width":-' + width)
    assert broken != data
    with pytest.raises(IfcError, match="Mặt cắt"):
        parse_ifc(broken, source.project)


def test_file_without_map_conversion_is_placed_by_two_points() -> None:
    local = _swap(("#13=IFCMAPCONVERSION(#10,#14,594000.,2278900.,5.,0.,1.,0.001);", ""))
    truth = parse_ifc(HAND, PROJECT)
    end = 1000 + sum(e.length for e in truth.alignment.horizontal)
    (route,) = read_ifc_plan(local, PROJECT).candidates
    assert route.line is None and route.shape[0] == (0, 0)
    assert read_ifc_plan(HAND, PROJECT).candidates[0].shape is None

    ends = [to_wgs84(PROJECT.crs, point_at(truth, s)) for s in (1000, end)]
    model = parse_ifc(local, PROJECT, place=DxfPlacement(start=ends[0], toward=ends[1]))
    for sta in range(1000, int(end), 25):
        assert dist(point_at(model, sta), point_at(truth, sta)) < 0.01
    assert not any("coi tọa độ trong tệp" in w for w in model.source.warnings)
    assert any("người dùng chọn trên bản đồ" in w for w in model.source.warnings)
