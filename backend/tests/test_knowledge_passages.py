"""Tài liệu chữ của kho kỹ thuật và hỏi đáp (CCR-003, phần C). Mọi nội dung ở đây là bịa."""

import json
from io import BytesIO

import docx
import fitz
import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.documents.models import DatasetFile, StoredFile
from app.ingest.extract import Line, RawDocument, Table
from app.ingest.models import Chunk, SourceDocument
from app.jobs.models import Job
from app.jobs.registry import get_handler
from app.knowledge import passages
from app.knowledge.models import KnowledgeIndexVersion, KnowledgeSource
from app.retrieval.embed import FakeEmbedder
from app.retrieval.index import build_index, promote_index, public_corpus_chunks
from app.retrieval.models import IndexVersion
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .conftest import corpus_version_id, login_headers, make_user

LABEL = "Tham khảo kỹ thuật, không phải căn cứ pháp lý"
META = {"title": "Sổ tay cọc giả", "license": "CC-BY-4.0", "origin": "DE", "evidence": "guidance",
        "url": "https://example.test/so-tay"}
QUESTION = "Chiều sâu ngàm cọc khoan nhồi giả là bao nhiêu?"
FACT = "Chiều sâu ngàm cọc khoan nhồi giả là 77 mét theo sổ tay."


def word(*paragraphs: str) -> bytes:
    document = docx.Document()
    for text in paragraphs:
        document.add_paragraph(text)
    out = BytesIO()
    document.save(out)
    return out.getvalue()


def pdf(*pages: str) -> bytes:
    document = fitz.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((60, 90), text, fontsize=11)
    return document.tobytes()


@pytest.fixture
def client(settings: Settings, db: Session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(passages, "get_settings", lambda: settings)
    with TestClient(create_app(settings)) as test_client:
        for name, role in {"nap": "contributor", "nap2": "contributor", "xem": "viewer", "quantri": "admin"}.items():
            make_user(db, name, role)
        yield test_client


@pytest.fixture
def auth(client: TestClient):
    class Headers(dict):
        def __missing__(self, name: str) -> dict[str, str]:
            self[name] = login_headers(client, name)
            return self[name]

    return Headers()


def run_jobs(db: Session) -> list[dict]:
    db.expire_all()
    out = []
    for job in db.scalars(select(Job).where(Job.status == "queued").order_by(Job.id)).all():
        out.append(get_handler(job.kind)(db, job.payload))
        job.status = "succeeded"
        db.commit()
    return out


def add(client: TestClient, db: Session, headers: dict, content: bytes, name: str = "so-tay.docx", **fields: object) -> int:
    response = client.post("/knowledge/documents", headers=headers, files={"file": (name, content)}, data=META | fields)
    assert response.status_code == 202, response.text
    run_jobs(db)
    return response.json()["source_id"]


def activate(client: TestClient, db: Session, auth: dict) -> int:
    assert client.post("/knowledge/index", headers=auth["nap"]).status_code == 202
    version = run_jobs(db)[-1]["index_version_id"]
    assert client.post(f"/knowledge/index/{version}/promote", headers=auth["quantri"]).status_code == 200
    return version


def ask(client: TestClient, auth: dict, question: str = QUESTION, **extra: object) -> dict:
    response = client.post("/qa/ask", headers=auth["xem"], json={"question": question} | extra)
    assert response.status_code == 200, response.text
    return response.json()


def add_law(db: Session, text: str) -> None:
    law = StoredFile(sha256="0" * 64, original_name="luat-gia.pdf", size=1, path="khong-co")
    db.add(law)
    db.flush()
    document = SourceDocument(stored_file_id=law.id, dataset_version_id=corpus_version_id(db, law.id), doc_type="QĐ",
                              doc_number="1/GIA", page_count=1)
    db.add(document)
    db.flush()
    db.add(Chunk(source_document_id=document.id, seq=0, label="Điều 1", path=["Điều 1"], kind="dieu", text=text,
                 page_from=1, page_to=1, char_start=0, char_end=len(text)))
    promote_index(db, _legal_index(db).id)
    db.commit()


def _legal_index(db: Session) -> IndexVersion:
    db.flush()
    return build_index(db, FakeEmbedder())


def test_legal_answer_is_the_same_with_and_without_technical(client: TestClient, auth: dict, db: Session) -> None:
    add_law(db, "Điều 1. Cọc khoan nhồi giả phải được nghiệm thu.")
    legal = db.execute(public_corpus_chunks()).all()
    before = ask(client, auth)
    add(client, db, auth["nap"], word(FACT))
    activate(client, db, auth)

    assert db.execute(public_corpus_chunks()).all() == legal
    rebuilt = build_index(db, FakeEmbedder())
    assert rebuilt.n_chunks == 1
    db.rollback()
    plain, both = ask(client, auth), ask(client, auth, include_technical=True)
    assert plain == before and plain["technical_sources"] == [] and plain["technical_note"] is None
    assert "77 mét" not in json.dumps(plain, ensure_ascii=False)
    keys = both.keys() - {"technical_sources", "technical_note"}
    assert {k: both[k] for k in keys} == {k: before[k] for k in keys}
    assert [s["label"] for s in both["sources"]] == ["Điều 1"]
    (found,) = both["technical_sources"]
    assert found["text"] == FACT and found["label"] == LABEL
    assert found["page"] is None and found["position"] == "Đoạn 1"  # tệp Word không ghi số trang
    assert (found["origin"], found["evidence"], found["license"], found["url"]) == ("DE", "guidance", META["license"], META["url"])
    # Sổ văn bản pháp luật và danh sách văn bản không thấy tài liệu kỹ thuật.
    assert [d["doc_number"] for d in client.get("/documents", headers=auth["xem"]).json()] == ["1/GIA"]


def test_technical_text_is_never_a_basis(client: TestClient, auth: dict, db: Session) -> None:
    add(client, db, auth["nap"], word(FACT))
    activate(client, db, auth)
    out = ask(client, auth, include_technical=True)
    assert out["technical_sources"] and out["technical_note"] is None
    assert not out["grounded"] and out["sources"] == out["citations"] == [] and "77" not in out["answer"]


def test_only_an_admin_activates_and_only_what_was_indexed(client: TestClient, auth: dict, db: Session) -> None:
    assert ask(client, auth, include_technical=True)["technical_note"] == passages.NO_INDEX
    add(client, db, auth["nap"], word(FACT))
    client.post("/knowledge/index", headers=auth["nap"])
    version = run_jobs(db)[-1]["index_version_id"]
    assert [v["status"] for v in client.get("/knowledge/index", headers=auth["xem"]).json()] == ["ready"]
    assert ask(client, auth, include_technical=True)["technical_sources"] == []
    assert client.post(f"/knowledge/index/{version}/promote", headers=auth["nap"]).status_code == 403
    assert client.post("/knowledge/index", headers=auth["xem"]).status_code == 403
    activate(client, db, auth)
    second = activate(client, db, auth)
    states = {v["id"]: v["status"] for v in client.get("/knowledge/index", headers=auth["xem"]).json()}
    assert states.pop(second) == "active" and "active" not in states.values()
    assert db.scalar(select(func.count(IndexVersion.id))) == 0  # không đụng bảng chỉ mục pháp lý
    assert client.post("/knowledge/index/999/promote", headers=auth["quantri"]).status_code == 404


def test_confidential_text_is_not_indexed_or_listed(client: TestClient, auth: dict, db: Session) -> None:
    hidden = add(client, db, auth["nap"], word(FACT), confidential="true")
    activate(client, db, auth)
    assert db.scalar(select(KnowledgeIndexVersion.n_chunks)) == 0
    assert ask(client, auth, include_technical=True)["technical_note"] == passages.NOTHING
    for name, status in {"xem": 404, "nap2": 404, "nap": 200, "quantri": 200}.items():
        assert client.get(f"/knowledge/sources/{hidden}/passages", headers=auth[name]).status_code == status
    assert client.delete(f"/knowledge/sources/{hidden}", headers=auth["nap2"]).status_code == 404


def test_text_marked_confidential_later_disappears(client: TestClient, auth: dict, db: Session) -> None:
    key = add(client, db, auth["nap"], word(FACT))
    activate(client, db, auth)
    db.get(KnowledgeSource, key).confidential = True
    db.commit()
    assert ask(client, auth, include_technical=True)["technical_sources"] == []


def test_pdf_pages_can_be_found_again(client: TestClient, auth: dict, db: Session) -> None:
    content = pdf("Noi dung mo dau cua so tay thu nghiem gia.", "Chieu sau ngam coc khoan nhoi gia la 77 met.")
    key = add(client, db, auth["nap"], content, "so-tay.pdf")
    listed = client.get(f"/knowledge/sources/{key}/passages", headers=auth["xem"]).json()
    assert [p["position"] for p in listed] == ["Trang 1", "Trang 2"]
    activate(client, db, auth)
    top = ask(client, auth, include_technical=True)["technical_sources"][0]
    assert top["page"] == 2 and "77 met" in top["text"]
    source = db.get(KnowledgeSource, key)
    assert top["file_sha256"] == source.sha256 == db.get(StoredFile, source.stored_file_id).sha256
    (row,) = client.get("/knowledge/sources", headers=auth["xem"]).json()
    assert (row["passages"], row["total_rows"], row["warnings"]) == (2, 0, [])


def test_weak_match_is_flagged(client: TestClient, auth: dict, db: Session) -> None:
    add(client, db, auth["nap"], word(FACT))
    activate(client, db, auth)
    out = ask(client, auth, "Quy định phòng cháy chữa cháy nhà cao tầng theo sổ nào?", include_technical=True)
    assert out["technical_sources"] and out["technical_note"] == passages.WEAK


def test_split_keeps_pages_apart_and_leaves_tables_out() -> None:
    long = " ".join(["cọc"] * 700)
    raw = RawDocument([Line("Mở đầu", 1), Table([["Tải", "Lún"], ["12", "3"]], 1, 1), Line("Cuối trang", 1), Line(long, 2)], 2)
    parts = passages.split(raw, paged=True)
    assert parts[0] == ("Trang 1", 1, "Mở đầu\nCuối trang")
    assert [label for label, _, _ in parts[1:]] == ["Trang 2, phần 1", "Trang 2, phần 2", "Trang 2, phần 3"]
    assert all(page == 2 and len(text) <= passages.PASSAGE_CHARS for _, page, text in parts[1:])
    assert " ".join(text for _, _, text in parts[1:]) == long
    assert [label for label, _, _ in passages.split(raw, paged=False)][:1] == ["Đoạn 1"]


@pytest.mark.parametrize(("content", "name"), [(b"Tai,Lun\n1,2\n", "bang.csv"), (b"khong phai pdf", "gia.pdf"), (b"", "a.docx")])
def test_other_files_are_refused(client: TestClient, auth: dict, db: Session, content: bytes, name: str) -> None:
    response = client.post("/knowledge/documents", headers=auth["nap"], files={"file": (name, content)}, data=META)
    assert response.status_code == 422 and "PDF hoặc DOCX" in response.json()["detail"]
    missing = client.post("/knowledge/documents", headers=auth["nap"], files={"file": ("a.docx", word(FACT))},
                          data={k: v for k, v in META.items() if k != "license"})
    assert missing.status_code == 422 and "giấy phép" in missing.json()["detail"]
    assert not db.scalar(select(func.count(StoredFile.id))) and not db.scalar(select(func.count(Job.id)))


def test_broken_and_empty_files_say_so(client: TestClient, auth: dict, db: Session) -> None:
    broken = add(client, db, auth["nap"], b"%PDF-1.7 hong", "hong.pdf")
    blank = add(client, db, auth["nap"], pdf(""), "trang.pdf")
    rows = {r["id"]: r for r in client.get("/knowledge/sources", headers=auth["xem"]).json()}
    assert rows[broken]["warnings"] == [passages.UNREADABLE] and rows[broken]["passages"] == 0
    assert "Không đọc được chữ nào" in rows[blank]["warnings"][0]


def test_remove_then_upload_again(client: TestClient, auth: dict, db: Session) -> None:
    content = word(FACT)
    key = add(client, db, auth["nap"], content)
    activate(client, db, auth)
    again = client.post("/knowledge/documents", headers=auth["nap2"], files={"file": ("b.docx", content)}, data=META)
    assert again.status_code == 409
    assert client.delete(f"/knowledge/sources/{key}", headers=auth["nap2"]).status_code == 403
    assert client.delete(f"/knowledge/sources/{key}", headers=auth["nap"]).status_code == 204
    db.expire_all()
    assert [db.scalar(select(func.count()).select_from(t)) for t in (KnowledgeSource, SourceDocument, Chunk, DatasetFile)] == [0] * 4
    assert ask(client, auth, include_technical=True)["technical_sources"] == []
    add(client, db, auth["nap2"], content)
    assert client.get("/knowledge/sources", headers=auth["xem"]).json()[0]["passages"] == 1


def test_document_removed_before_it_was_read(client: TestClient, auth: dict, db: Session) -> None:
    sent = client.post("/knowledge/documents", headers=auth["nap"], files={"file": ("a.docx", word(FACT))}, data=META).json()
    assert client.get("/knowledge/sources", headers=auth["xem"]).json()[0]["warnings"] == [passages.READING]
    client.delete(f"/knowledge/sources/{sent['source_id']}", headers=auth["nap"])
    assert run_jobs(db)[0]["passages"] == 0
