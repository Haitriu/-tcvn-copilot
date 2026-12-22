"""G3-07: hiệu lực văn bản viện dẫn trong bản vẽ và của chính bộ luật."""

from collections.abc import Iterator
from datetime import date
from io import BytesIO, StringIO

import ezdxf
import pymupdf
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.drawing.legal import check_legal, dxf_text, pdf_text, xml_text
from app.drawing.samples import DEFAULT_DIR
from app.validity.models import LegalDoc, Relation
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user

ROOT = "/drawing/projects"
PROJECT = {
    "name": "Tuyến", "crs": "EPSG:5897", "design_speed_kmh": 100, "road_class": "cao_toc", "terrain": "dong_bang",
}
AT = date(2026, 1, 1)


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "ky-su", "contributor")
    with TestClient(create_app(settings)) as client:
        yield client


@pytest.fixture
def standards(db: Session) -> None:
    """Hai tiêu chuẩn giả: bản 2030 thay bản 2010."""
    old, new = (LegalDoc(key=k, doc_type="TCVN", status="in_force", effective_date=d)
                for k, d in (("TCVN 9001:2010", date(2010, 1, 1)), ("TCVN 9001:2020", date(2020, 1, 1))))
    db.add_all([old, new])
    db.flush()
    db.add(Relation(from_doc_id=new.id, relation="replaces", to_doc_id=old.id, effective_date=date(2020, 1, 1)))
    db.commit()


def _dxf(*, note: str = "Thiết kế theo TCVN 9001:2010") -> bytes:
    doc = ezdxf.new()
    space = doc.modelspace()
    space.add_line((0, 0), (500, 0), dxfattribs={"layer": "TIM_TUYEN"})
    space.add_text(note)
    # Khung tên: chữ trong block lồng nhau, đặt ở trang giấy, kèm thuộc tính.
    inner = doc.blocks.new("GHI_CHU")
    inner.add_mtext("Căn cứ\\PNghị định 11/2001/NĐ-CP")
    frame = doc.blocks.new("KHUNG_TEN")
    frame.add_blockref("GHI_CHU", (0, 0))
    unused = doc.blocks.new("KHONG_DUNG")
    unused.add_text("TCVN 7777:1977")
    insert = doc.layout("Layout1").add_blockref("KHUNG_TEN", (0, 0))
    insert.add_attrib("TIEU_CHUAN", "QCVN 41:2019/BGTVT")
    stream = StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


def test_dxf_reads_nested_blocks_and_attributes_but_not_unused_blocks(db: Session, standards: None) -> None:
    check = check_legal(db, "a.dxf", dxf_text(_dxf()), {}, AT)
    places = {r.key: r.places for r in check.cited}
    assert places == {
        "TCVN 9001:2010": ["trang vẽ Model"],
        "11/2001/NĐ-CP": ["trang vẽ Layout1, khối KHUNG_TEN, khối GHI_CHU"],
        "QCVN 41:2019/BGTVT": ["trang vẽ Layout1"],
    }
    old = next(r for r in check.cited if r.key == "TCVN 9001:2010")
    assert (old.status, old.severity, old.current_key) == ("expired", "error", "TCVN 9001:2020")
    assert check.conclusion == "issues" and "TCVN 9001:2010" in check.message


def test_status_depends_on_the_date(db: Session, standards: None) -> None:
    items = [("TCVN 9001:2010", "ghi chú")]
    assert check_legal(db, "a", items, {}, date(2015, 1, 1)).cited[0].status == "in_force"
    # Còn hiệu lực vẫn cần người đối chiếu: không bao giờ kết luận "đạt".
    assert check_legal(db, "a", items, {}, date(2015, 1, 1)).conclusion == "needs_review"


def test_unknown_documents_give_no_basis(db: Session) -> None:
    check = check_legal(db, "a", [("TCVN 5555:2000", "x")], {}, AT)
    assert check.cited[0].status == "not_found" and check.conclusion == "no_basis"
    assert check_legal(db, None, [], {}, AT).conclusion == "no_basis"


def test_pdf_and_xml_keep_the_position() -> None:
    with pymupdf.open() as doc:
        doc.new_page()
        doc.new_page().insert_text((72, 72), "TCVN 9001:2010")
        data = doc.tobytes()
    assert [w for t, w in pdf_text(data) if "9001" in t] == ["trang 2"]
    xml = b'<?xml version="1.0"?>\n<a>\n<Project desc="TCVN 9001:2010"/></a>'
    assert list(xml_text(xml)) == [("TCVN 9001:2010", "thẻ Project, dòng 3")]


def test_project_endpoint_follows_the_drawing_and_reports_rule_basis(client: TestClient, standards: None) -> None:
    headers = login_headers(client, "ky-su")
    key = client.post(ROOT, headers=headers, json=PROJECT).json()["id"]
    url = f"{ROOT}/{key}/legal"
    assert client.get(url, headers=headers).status_code == 404
    assert client.get(url).status_code == 401
    client.post(f"{ROOT}/{key}/files", headers=headers, files={"file": ("tuyen.dxf", _dxf())})
    body = client.get(url, headers=headers, params={"at": "2026-01-01"}).json()
    assert body["source"] == "tuyen.dxf" and body["conclusion"] == "issues"
    basis = {r["key"]: r["places"] for r in body["rule_basis"]}
    assert "TCVN 5729:2012" in basis and "luật H-TANGENT" in basis["TCVN 5729:2012"]
    assert body["not_checked"]

    # Vẽ lại tuyến thì bản hiện hành không có chữ: vẫn đọc bản vẽ trước đó và nói rõ tên tệp.
    client.post(f"{ROOT}/{key}/sketch", headers=headers, json={
        "points": [[105.90, 20.50], [105.91, 20.50]], "source": "map", "lane_width": 3.75, "lanes": 2,
        "z_start": 5, "z_end": 5, "confirmed": True}).raise_for_status()
    assert client.get(url, headers=headers).json()["source"] == "tuyen.dxf"


def test_report_has_a_sheet_of_cited_documents(client: TestClient, standards: None) -> None:
    headers = login_headers(client, "ky-su")
    key = client.post(ROOT, headers=headers, json=PROJECT).json()["id"]
    data = (DEFAULT_DIR / "tuyen_mau.xml").read_bytes()
    client.post(f"{ROOT}/{key}/files", headers=headers, files={"file": ("tuyen_mau.xml", data)})
    client.post(f"{ROOT}/{key}/process", headers=headers)
    book = load_workbook(BytesIO(client.get(f"{ROOT}/{key}/report.xlsx", headers=headers).content))
    rows = [r for r in book["Văn bản viện dẫn"].iter_rows(values_only=True)]
    assert any(r[0] == "QCVN 117:2024/BGTVT" and r[2] == "Chưa có trong cơ sở dữ liệu" for r in rows)
    assert ("Chưa kiểm",) == rows[[r[0] for r in rows].index("Chưa kiểm")][:1]
