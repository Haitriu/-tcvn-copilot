"""Kho kiến thức kỹ thuật (CCR-003, phần A và B). Mọi số liệu ở đây là số bịa."""

import ast
import csv
import json
from collections.abc import Iterator
from datetime import date
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.documents.models import AuditLog, Dataset, DatasetFile, StoredFile
from app.ingest.models import Chunk, SourceDocument
from app.jobs.models import Job
from app.knowledge import reader, service
from app.knowledge.models import KnowledgeRecord, KnowledgeSource
from app.retrieval.embed import FakeEmbedder
from app.retrieval.index import build_index, promote_index, public_corpus_chunks
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .conftest import corpus_version_id, login_headers, make_user

LABEL = "Tham khảo kỹ thuật, không phải căn cứ pháp lý"
META = {"title": "Bảng thử giả", "license": "CC-BY-4.0", "origin": "DE", "evidence": "measured",
        "url": "https://example.test/bang"}
CSV = "Mã cọc,Tải,Lún\n007,12,\nC2,\"1,5\",0.5\n".encode()


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def auth(client: TestClient, db: Session) -> dict[str, dict[str, str]]:
    roles = {"nap": "contributor", "nap2": "contributor", "xem": "viewer", "quantri": "admin"}

    class Headers(dict):
        """Chỉ tạo người dùng khi test cần, vì băm mật khẩu chậm."""

        def __missing__(self, name: str) -> dict[str, str]:
            make_user(db, name, roles[name])
            self[name] = login_headers(client, name)
            return self[name]

    return Headers()


def upload(client: TestClient, headers: dict[str, str], content: bytes = CSV, name: str = "bang.csv", **fields: object):
    data = {key: value for key, value in (META | fields).items() if value is not None}
    return client.post("/knowledge/sources", headers=headers, files={"file": (name, content)}, data=data)


def records(client: TestClient, headers: dict[str, str], **params: object) -> dict:
    response = client.get("/knowledge/records", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def workbook(sheets: dict[str, dict[str, object]]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for title, cells in sheets.items():
        sheet = book.create_sheet(title)
        for position, value in cells.items():
            sheet[position] = value
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def patch_xlsx(content: bytes, old: str, new: str, part: str = "xl/worksheets/sheet1.xml") -> bytes:
    """Sửa thẳng XML, để dựng những ô mà openpyxl không tự ghi ra được."""
    out = BytesIO()
    with ZipFile(BytesIO(content)) as source, ZipFile(out, "w", ZIP_DEFLATED) as target:
        for name in source.namelist():
            body = source.read(name)
            if name == part:
                assert old.encode() in body, body
                body = body.replace(old.encode(), new.encode())
            target.writestr(name, body)
    return out.getvalue()


def assert_nothing_stored(db: Session, settings: Settings) -> None:
    db.expire_all()
    for model in (KnowledgeSource, KnowledgeRecord, StoredFile, DatasetFile, Dataset, AuditLog):
        rows = db.scalars(select(model)).all()
        assert [row for row in rows if not (isinstance(row, AuditLog) and row.entity == "user")] == []
    assert [path for path in settings.upload_dir.rglob("*") if path.is_file()] == []


# --- Nạp nguồn -----------------------------------------------------------------------------------
def test_upload_stores_source_and_file(client: TestClient, auth: dict, db: Session) -> None:
    response = upload(client, auth["nap"], origin="de", authors="Nhóm Giả", year="2020", record_type="pile_load",
                      units='{"Tải": "kN"}', sha256=sha256(CSV).hexdigest().upper())

    assert response.status_code == 201, response.text
    body = response.json()
    digest = sha256(CSV).hexdigest()
    assert {key: body[key] for key in ("title", "license", "origin", "evidence", "url", "doi", "authors", "year")} == {
        "title": "Bảng thử giả", "license": "CC-BY-4.0", "origin": "DE", "evidence": "measured",
        "url": "https://example.test/bang", "doi": None, "authors": "Nhóm Giả", "year": 2020}
    assert (body["sha256"], body["label"], body["total_rows"], body["distinct_groups"], body["warnings"]) == (
        digest, LABEL, 2, 2, [])
    source = db.scalars(select(KnowledgeSource)).one()
    stored = db.get(StoredFile, source.stored_file_id)
    assert stored.sha256 == digest
    assert Path(stored.path).read_bytes() == CSV
    assert db.scalars(select(Dataset)).one().kind == "technical_learning"
    assert client.get("/knowledge/sources", headers=auth["xem"]).json() == [body]


def test_roles(client: TestClient, auth: dict, db: Session, settings: Settings) -> None:
    assert client.post("/knowledge/sources").status_code == 401
    assert client.get("/knowledge/sources").status_code == 401
    assert client.get("/knowledge/records").status_code == 401
    assert upload(client, auth["xem"]).status_code == 403
    assert_nothing_stored(db, settings)


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"title": None}, "tên nguồn"),
        ({"title": "  "}, "tên nguồn"),
        ({"license": None}, "giấy phép"),
        ({"license": "   "}, "giấy phép"),
        ({"origin": None}, "nơi có số liệu"),
        ({"evidence": None}, "loại bằng chứng"),
        ({"url": None}, "DOI"),
        ({"origin": "DEU"}, "mã quốc gia"),
        ({"origin": "Đ1"}, "mã quốc gia"),
        ({"evidence": "do_thuc"}, "loại bằng chứng"),
        ({"url": "javascript:alert(1)"}, "http"),
        ({"url": None, "doi": "abc"}, "DOI"),
        ({"sha256": "0" * 64}, "SHA-256"),
        ({"units": "{"}, "units"),
        ({"units": '["kN"]'}, "units"),
        ({"units": '{"Tải": 5}'}, "units"),
        ({"units": r'{"Tải": "\ud800"}'}, "units"),
        ({"units": "[" * 100_000}, "units"),
        ({"units": '{"Tai": "kN"}'}, "Tai"),
        ({"group_by": '"Mã cọc"'}, "group_by"),
        ({"group_by": "[1]"}, "group_by"),
        ({"group_by": '["Cọc"]'}, "Cọc"),
    ],
)
def test_invalid_metadata_stores_nothing(
    client: TestClient, auth: dict, db: Session, settings: Settings, fields: dict, message: str,
) -> None:
    response = upload(client, auth["nap"], **fields)

    assert response.status_code == 422
    assert message.lower() in response.json()["detail"].lower()
    assert_nothing_stored(db, settings)


def test_missing_file_is_reported_in_vietnamese(client: TestClient, auth: dict) -> None:
    response = client.post("/knowledge/sources", headers=auth["nap"], data=META)
    assert (response.status_code, response.json()["detail"]) == (422, "Thiếu tệp số liệu (file)")


def test_doi_can_replace_url(client: TestClient, auth: dict) -> None:
    response = upload(client, auth["nap"], url=None, doi="10.1234/gia.5")
    assert (response.status_code, response.json()["doi"], response.json()["url"]) == (201, "10.1234/gia.5", None)


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("a.pdf", CSV, "CSV hoặc XLSX"),
        ("a.csv", b"", "không có dòng số liệu"),
        ("a.csv", b"a,b\n", "không có dòng số liệu"),
        ("a.csv", b"a,b\n,\n\n", "không có dòng số liệu"),
        ("a.csv", "Tải\n5\n".encode("utf-16"), "UTF-8"),
        ("a.csv", b"a,b\n1,\x00\n", "không hợp lệ"),
        ("a.csv", b'a,b\n1,"2\n3,4\n', "sai định dạng"),
        ("a.csv", b"a,a\n1,2\n", "trùng"),
        ("a.csv", b"a,b\n1,2\n1,2,3\n", "Dòng 3: cột C"),
        ("a.csv", b"a,,c\n1,2,3\n", "Dòng 2: cột B"),
        ("a.csv", "Tải, kN;Lún, mm\n1,5;2,3\n".encode(), "dấu phân cách"),
        ("a.xlsx", CSV, "ZIP"),
        ("a.xlsx", workbook({"S": {"A1": "a"}}), "không có dòng số liệu"),
        ("a.xlsx", workbook({"S": {"A1": "a", "A2": 1}})[:-40], "ZIP"),
        ("a.xlsx", patch_xlsx(workbook({"S": {"A1": "a", "A2": 1}}), "</sheetData>", ""), "đã hỏng"),
        ("a.xlsx", patch_xlsx(workbook({"S": {"A1": "a", "A2": 1}}), "<v>1</v>", "<v>NaN</v>"), "đã hỏng"),
    ],
)
def test_unreadable_file_stores_nothing(
    client: TestClient, auth: dict, db: Session, settings: Settings, name: str, content: bytes, message: str,
) -> None:
    response = upload(client, auth["nap"], content, name)

    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert_nothing_stored(db, settings)


def test_same_file_again_is_conflict(client: TestClient, auth: dict, db: Session) -> None:
    assert upload(client, auth["nap"], confidential="true").status_code == 201
    response = upload(client, auth["nap2"], name="ten-khac.csv", title="Tên khác")

    assert response.status_code == 409
    assert response.json()["detail"] == "Tệp này đã có trong kho kiến thức kỹ thuật"  # không lộ tên nguồn mật
    assert db.scalar(select(func.count(KnowledgeSource.id))) == 1
    assert db.scalar(select(func.count(KnowledgeRecord.id))) == 2


def test_concurrent_upload_of_same_file_is_conflict(
    client: TestClient, auth: dict, db: Session, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hai yêu cầu cùng qua bước kiểm trùng: ràng buộc duy nhất trong DB chặn yêu cầu sau, tệp của yêu cầu trước còn nguyên."""
    assert upload(client, auth["nap"]).status_code == 201
    check, calls = service._reject_duplicate, []

    def late_check(session: Session, digest: str) -> None:
        calls.append(digest)
        if len(calls) > 1:
            check(session, digest)

    monkeypatch.setattr(service, "_reject_duplicate", late_check)
    assert upload(client, auth["nap2"]).status_code == 409
    assert len(calls) == 2
    assert Path(db.scalars(select(StoredFile)).one().path).read_bytes() == CSV
    assert db.scalar(select(func.count(KnowledgeRecord.id))) == 2


def test_upload_size_limit(client: TestClient, auth: dict, db: Session, settings: Settings) -> None:
    just_over = b"a\n" + b"1" * (1024 * 1024 - 1)
    response = upload(client, auth["nap"], just_over)
    assert (response.status_code, response.json()["detail"]) == (413, "Tệp vượt quá giới hạn 1 MB")
    response = upload(client, auth["nap"], b"0" * (2 * 1024 * 1024))
    assert (response.status_code, response.json()["detail"]) == (413, "Nội dung yêu cầu quá lớn")
    assert_nothing_stored(db, settings)


@pytest.mark.parametrize("existing", [False, True])
def test_database_failure_leaves_no_new_file(
    client: TestClient, auth: dict, db: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch, existing: bool,
) -> None:
    if existing:  # tệp đã được kho khác lưu thì không được xóa
        client.post("/corpus/upload", headers=auth["nap"], files={"file": ("a.csv", CSV)}, data={"source": "mẫu"})

    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("hỏng giữa chừng")

    monkeypatch.setattr(service, "audit", broken)
    with pytest.raises(RuntimeError):
        upload(client, auth["nap"])

    if existing:
        stored = db.scalars(select(StoredFile)).one()
        assert Path(stored.path).read_bytes() == CSV
        assert db.scalar(select(func.count(KnowledgeSource.id))) == 0
    else:
        assert_nothing_stored(db, settings)


# --- Giới hạn chống tệp bom ----------------------------------------------------------------------
def test_table_limits(client: TestClient, auth: dict, db: Session, settings: Settings,
                      monkeypatch: pytest.MonkeyPatch) -> None:
    def reject(message: str, content: bytes, name: str = "a.csv") -> None:
        response = upload(client, auth["nap"], content, name)
        assert response.status_code == 422
        assert message in response.json()["detail"]

    wide = ",".join(f"c{i}" for i in range(reader.MAX_COLUMNS + 1))
    reject("200 cột", f"{wide}\n1\n".encode())
    monkeypatch.setattr(reader, "MAX_ROWS", 2)
    reject("2 dòng", b"a\n1\n2\n3\n")
    reject("2 dòng", workbook({"S": {"A1": "a", "A2": 1, "A3": 2}, "T": {"A1": "a", "A2": 3}}), "a.xlsx")
    monkeypatch.setattr(reader, "MAX_CELLS", 100)
    reject("100 ô", b"a\n1\n" + b"\n" * 100)
    reject("100 ô", workbook({"S": {"A1": "a", "A2": 1, "A1048576": 2}}), "a.xlsx")
    monkeypatch.setattr(reader, "MAX_XLSX_ENTRIES", 3)
    reject("số mục", workbook({"S": {"A1": "a", "A2": 1}}), "a.xlsx")
    assert_nothing_stored(db, settings)


def test_zip_bomb_is_rejected_before_parsing(client: TestClient, auth: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "load_workbook", lambda *_a, **_k: pytest.fail("không được đọc tệp bom"))
    out = BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED) as archive, archive.open("xl/worksheets/sheet1.xml", "w") as part:
        for _ in range(reader.MAX_XLSX_UNCOMPRESSED_BYTES // (1024 * 1024) + 1):
            part.write(b" " * (1024 * 1024))
    response = upload(client, auth["nap"], out.getvalue(), "bom.xlsx")
    assert response.status_code == 422
    assert "giải nén" in response.json()["detail"]


# --- Giá trị giữ nguyên --------------------------------------------------------------------------
def test_csv_values_are_kept_as_written(client: TestClient, auth: dict) -> None:
    texts = ["007", "1,5", "1.50", "1.0", "-0", "1e3", "NaN", "inf", "1_000", " 5", "+5", "12345678901234567890",
             "0.12345678901234567890", "9" * 5000, "n/a", "Sét, dẻo", "=1+1"]
    numbers = {"12": 12, "0": 0, "-3": -3, "1.5": 1.5, "-0.25": -0.25}
    out = StringIO()
    writer = csv.writer(out)
    writer.writerow(["STT", "Giá trị"])
    for text in [*texts, *numbers, ""]:
        writer.writerow(["x", text])
    assert upload(client, auth["nap"], out.getvalue().encode("utf-8-sig")).status_code == 201

    values = [item["values"]["Giá trị"] for item in records(client, auth["xem"])["items"]]
    assert values == [*texts, *numbers.values(), None]
    assert [type(value) for value in values[len(texts):-1]] == [int, int, int, float, float]


@pytest.mark.parametrize("delimiter", [";", "\t"])
def test_csv_other_delimiters(client: TestClient, auth: dict, delimiter: str) -> None:
    content = f'\n"Tải, kN"{delimiter}Lún\n1,5{delimiter}2\n'.encode()
    assert upload(client, auth["nap"], content).status_code == 201
    item = records(client, auth["xem"])["items"][0]
    assert (item["values"], item["row_no"]) == ({"Tải, kN": "1,5", "Lún": 2}, 3)


def test_csv_row_number_matches_file(client: TestClient, auth: dict, db: Session) -> None:
    """Dòng trống và ô nhiều dòng không làm lệch số dòng; dò lại được đúng ô theo SHA-256 và số dòng."""
    content = 'Mã,Tải\nC1,10\n\nC2,"hai\ndòng"\n,\nC3,\n'.encode()
    assert upload(client, auth["nap"], content).status_code == 201

    items = records(client, auth["xem"])["items"]
    assert [(item["row_no"], item["values"]) for item in items] == [
        (2, {"Mã": "C1", "Tải": 10}), (4, {"Mã": "C2", "Tải": "hai\ndòng"}), (6, {"Mã": "C3", "Tải": None})]
    assert {(item["sheet"], item["page"]) for item in items} == {(None, None)}
    stored = db.scalars(select(StoredFile).where(StoredFile.sha256 == items[0]["file_sha256"])).one()
    lines = list(csv.reader(StringIO(Path(stored.path).read_text(encoding="utf-8"), newline="")))
    for item in items:
        assert lines[item["row_no"] - 1][0] == item["values"]["Mã"]


def test_xlsx_values_rows_and_sheets(client: TestClient, auth: dict, db: Session) -> None:
    content = workbook({
        "Cọc": {"A2": "Mã", "B2": "Tải", "C2": "Ngày", "A3": "007", "B3": 12.5, "A6": "C2", "C6": date(2020, 1, 2)},
        "Lớp đất": {"A1": "Tên", "B1": 2020, "A2": "Sét giả", "B2": True},
    })
    # Vùng khai trong tệp nhỏ hơn dữ liệu thật: không được mất dòng.
    content = patch_xlsx(content, 'ref="A2:C6"', 'ref="A2:B3"')
    assert upload(client, auth["nap"], content, "bang.XLSX", units='{"Tải": "kN", "Tên": null}').status_code == 201

    items = records(client, auth["xem"])["items"]
    assert [(item["sheet"], item["row_no"], item["values"]) for item in items] == [
        ("Cọc", 3, {"Mã": "007", "Tải": 12.5, "Ngày": None}),
        ("Cọc", 6, {"Mã": "C2", "Tải": None, "Ngày": "2020-01-02T00:00:00"}),
        ("Lớp đất", 2, {"Tên": "Sét giả", "2020": True}),
    ]
    assert items[0]["units"] == {"Mã": None, "Tải": "kN", "Ngày": None}
    assert items[2]["units"] == {"Tên": None, "2020": None}
    stored = db.scalars(select(StoredFile).where(StoredFile.sha256 == items[0]["file_sha256"])).one()
    original = load_workbook(BytesIO(Path(stored.path).read_bytes()))
    for item in items[:2]:
        assert original[item["sheet"]].cell(item["row_no"], 1).value == item["values"]["Mã"]


def test_xlsx_formula_error_and_infinite_cells(client: TestClient, auth: dict) -> None:
    content = workbook({"S": {"A1": "a", "B1": "b", "A2": "=1+1", "B2": 1, "A3": "=2+2", "B3": 2, "A4": "#DIV/0!", "B4": 777}})
    content = patch_xlsx(content, "<f>1+1</f><v></v>", "<f>1+1</f><v>2</v>")
    content = patch_xlsx(content, "<v>777</v>", "<v>1E999</v>")
    response = upload(client, auth["nap"], content, "a.xlsx")

    assert response.status_code == 201, response.text
    assert response.json()["warnings"] == [
        "Trang 'S': 1 ô công thức không có giá trị lưu sẵn, để trống (A3)",
        "Trang 'S': 1 ô báo lỗi trong Excel, giữ nguyên mã lỗi (A4)",
        "Trang 'S': 1 ô có số vượt phạm vi, để trống (B4)",
    ]
    listed = client.get("/knowledge/records", headers=auth["xem"])
    json.loads(listed.text, parse_constant=lambda name: pytest.fail(f"JSON có {name}"))
    assert [item["values"] for item in listed.json()["items"]] == [
        {"a": 2, "b": 1}, {"a": None, "b": 2}, {"a": "#DIV/0!", "b": None}]


# --- Nhóm trùng ----------------------------------------------------------------------------------
def test_duplicate_rows_share_a_group(client: TestClient, auth: dict) -> None:
    first = upload(client, auth["nap"], b"a,b\n1,2\n1,2\n1,\n1,3\n").json()
    assert (first["total_rows"], first["distinct_groups"]) == (4, 3)
    # Cùng dòng số liệu nằm trong tệp khác vẫn là một nhóm.
    upload(client, auth["nap"], b"b,a\n2,1\n")
    result = records(client, auth["xem"])
    assert (result["total_rows"], result["distinct_groups"]) == (5, 3)
    keys = [item["group_key"] for item in result["items"]]
    assert keys[0] == keys[1] == keys[4]


def test_group_by_columns(client: TestClient, auth: dict) -> None:
    first = upload(client, auth["nap"], "cọc,tải\n1,10\n1,20\n2,10\n,5\n,6\n".encode(), group_by='["cọc"]').json()
    # Hai dòng không có mã cọc không được dồn thành một nhóm.
    assert (first["total_rows"], first["distinct_groups"]) == (5, 4)
    assert first["warnings"] == ["2 dòng để trống mọi cột group_by, được nhóm theo toàn bộ giá trị của dòng"]
    # Cọc "1" của nguồn khác là cọc khác.
    upload(client, auth["nap"], "cọc,tải\n1,99\n".encode(), group_by='["cọc"]')
    assert records(client, auth["xem"])["distinct_groups"] == 5


# --- Tra số liệu ---------------------------------------------------------------------------------
def test_records_filter_label_and_pagination(client: TestClient, auth: dict) -> None:
    vn = upload(client, auth["nap"], b"a\n1\n2\n3\n", origin="VN", title="Nguồn VN giả", record_type="cpt").json()
    de = upload(client, auth["nap"], b"a\n4\n", evidence="study", record_type="pile_load").json()

    everything = records(client, auth["xem"])
    assert (everything["label"], everything["total_rows"], everything["mixed_evidence"]) == (LABEL, 4, False)
    for item in everything["items"]:
        source = vn if item["source_id"] == vn["id"] else de
        assert item["label"] == LABEL
        assert (item["source_title"], item["origin"], item["evidence"], item["license"]) == (
            source["title"], source["origin"], source["evidence"], source["license"])
    for params, expected in (({"origin": "vn"}, [1, 2, 3]), ({"record_type": "pile_load"}, [4]), ({"evidence": "study"}, [4]),
                             ({"source_id": de["id"]}, [4]), ({"origin": "VN", "evidence": "study"}, [])):
        result = records(client, auth["xem"], **params)
        assert [item["values"]["a"] for item in result["items"]] == expected
        assert result["total_rows"] == result["distinct_groups"] == len(expected)
    page = records(client, auth["xem"], origin="VN", limit=1, offset=1)
    assert ([item["values"]["a"] for item in page["items"]], page["total_rows"]) == ([2], 3)
    for params in ({"limit": 501}, {"limit": 0}, {"offset": -1}, {"evidence": "khac"}):
        assert client.get("/knowledge/records", headers=auth["xem"], params=params).status_code == 422


def test_mixed_measured_and_simulated_is_reported(client: TestClient, auth: dict) -> None:
    upload(client, auth["nap"], b"a\n1\n1\n")
    upload(client, auth["nap"], b"a\n1\n5\n", evidence="simulated")

    mixed = records(client, auth["xem"])
    assert mixed["mixed_evidence"] is True
    assert "số mô phỏng" in mixed["evidence_warning"]
    assert mixed["by_evidence"] == {"measured": {"rows": 2, "groups": 1}, "simulated": {"rows": 2, "groups": 2}}
    assert (mixed["total_rows"], mixed["distinct_groups"]) == (4, 3)  # số đo và số mô phỏng không chung nhóm
    assert len({item["group_key"] for item in mixed["items"]}) == 3
    alone = records(client, auth["xem"], evidence="measured")
    assert (alone["mixed_evidence"], alone["evidence_warning"]) == (False, None)


def test_confidential_source_is_invisible_to_others(client: TestClient, auth: dict) -> None:
    public = upload(client, auth["nap"], b"a\n1\n").json()
    secret = upload(client, auth["nap"], b"a\n2\n3\n", confidential="true", evidence="simulated").json()

    for name in ("xem", "nap2"):
        assert client.get("/knowledge/sources", headers=auth[name]).json() == [public]
        result = records(client, auth[name])
        assert (result["total_rows"], result["distinct_groups"], result["mixed_evidence"]) == (1, 1, False)
        assert result["by_evidence"] == {"measured": {"rows": 1, "groups": 1}}
        assert [item["source_id"] for item in result["items"]] == [public["id"]]
        hidden = client.get("/knowledge/records", headers=auth[name], params={"source_id": secret["id"]})
        missing = client.get("/knowledge/records", headers=auth[name], params={"source_id": 9999})
        assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json()) == (
            404, {"detail": "Không tìm thấy nguồn"})
    for name in ("nap", "quantri"):
        assert [source["id"] for source in client.get("/knowledge/sources", headers=auth[name]).json()] == [
            secret["id"], public["id"]]
        assert records(client, auth[name])["total_rows"] == 3
        assert records(client, auth[name], source_id=secret["id"])["total_rows"] == 2


# --- Cách ly với kho pháp lý ---------------------------------------------------------------------
def _imports_knowledge(path: Path, root: Path) -> bool:
    package = path.relative_to(root).with_suffix("").parts[:-1]
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = [*package[:len(package) - node.level + 1]] if node.level else []
            module = ".".join([*base, *([node.module] if node.module else [])])
            names += [module, *(f"{module}.{alias.name}" for alias in node.names)]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.append(node.value)  # importlib.import_module("app.knowledge…")
    return any(name == "app.knowledge" or name.startswith("app.knowledge.") for name in names)


@pytest.mark.parametrize("module", ["drawing", "validity", "retrieval", "qa", "ingest"])
def test_legal_modules_do_not_import_knowledge(module: str) -> None:
    root = Path(__file__).resolve().parents[1]
    files = sorted((root / "app" / module).rglob("*.py"))
    assert files
    assert [str(path) for path in files if _imports_knowledge(path, root)] == []


@pytest.mark.parametrize(
    "code", ["import app.knowledge.service", "from app.knowledge import models", "from app import knowledge",
             "from .. import knowledge", "from ..knowledge.models import X", "def f():\n    import app.knowledge",
             'import importlib\nimportlib.import_module("app.knowledge.reader")'],
)
def test_import_check_detects_every_form(tmp_path: Path, code: str) -> None:
    path = tmp_path / "app" / "qa" / "service.py"
    path.parent.mkdir(parents=True)
    path.write_text(code, encoding="utf-8")
    assert _imports_knowledge(path, tmp_path)


def test_upload_does_not_touch_legal_corpus(client: TestClient, auth: dict, db: Session) -> None:
    question = "Khổ giới hạn đứng của đường giả là bao nhiêu?"
    law = StoredFile(sha256="0" * 64, original_name="luat-gia.pdf", size=1, path="khong-co")
    db.add(law)
    db.flush()
    document = SourceDocument(stored_file_id=law.id, dataset_version_id=corpus_version_id(db, law.id),
                              doc_type="QĐ", doc_number="1/GIA", page_count=1)
    db.add(document)
    db.flush()
    db.add(Chunk(source_document_id=document.id, seq=0, label="Điều 1", path=["Điều 1"], kind="dieu",
                 text="Điều 1. Khổ giới hạn đứng giả.", page_from=1, page_to=1, char_start=0, char_end=30))
    db.commit()
    before = db.execute(public_corpus_chunks()).all()
    assert len(before) == 1

    answer = "Khổ giới hạn đứng của đường giả là 99 mét, theo tài liệu kỹ thuật"
    content = f"Câu hỏi,Trả lời\n{question},\"{answer}\"\n".encode()
    assert upload(client, auth["nap"], content, evidence="guidance").status_code == 201

    db.expire_all()
    assert db.execute(public_corpus_chunks()).all() == before
    assert db.scalar(select(func.count(Chunk.id))) == db.scalar(select(func.count(SourceDocument.id))) == 1
    assert db.scalar(select(func.count(Job.id))) == 0
    version = build_index(db, FakeEmbedder())
    promote_index(db, version.id)
    db.commit()
    assert version.n_chunks == 1
    asked = client.post("/qa/ask", headers=auth["xem"], json={"question": question})
    assert asked.status_code == 200
    assert [source["label"] for source in asked.json()["sources"]] == ["Điều 1"]
    assert "99 mét" not in asked.text
    assert [item["doc_number"] for item in client.get("/documents", headers=auth["xem"]).json()] == ["1/GIA"]
