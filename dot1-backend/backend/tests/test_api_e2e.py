import json
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path

import docx
import pytest
from app.api.main import create_app
from app.core.config import Settings, get_settings
from app.jobs.worker import run_once
from app.llm.base import FakeLLM
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from .conftest import login_headers, make_user
from .fixtures.make_samples import make_decree_docx, make_tcvn_pdf

RULES = Path(__file__).resolve().parents[2] / "data" / "samples" / "rules_sample.yaml"
LEGAL_DOCS = (
    "key,doc_type,title,issuer,issued_date,effective_date,expired_date,status,source_url,aliases,note\n"
    "TCVN 4054:2005,TCVN,Đường ô tô,,,2005-06-01,,in_force,,,\n"
)


def drain(db: Session) -> int:
    n = 0
    while run_once(db, "e2e"):
        n += 1
    return n


def llm_responder(system: str, user: str, model: str) -> str:
    if "trích xuất thông số" in system:
        return json.dumps({"params": [{"param": "lane_width", "value": 3.25, "unit": "m"},
                                      {"param": "road_class", "value": "III", "unit": ""}]})
    if "kiểm tra một câu" in system:
        return json.dumps({"verdict": "unclear", "explanation": "", "citations": []})
    chunk_id = int(user.split("[chunk_id=")[1].split("]")[0])
    quote = "Bề rộng một làn xe tối thiểu bằng 3.5 m"
    return json.dumps({"answer": "Làn xe rộng tối thiểu 3.5 m.", "citations": [{"chunk_id": chunk_id, "quote": quote}]})


@pytest.fixture
def client(settings: Settings, monkeypatch: pytest.MonkeyPatch, db: Session) -> Iterator[TestClient]:
    monkeypatch.setenv("RULES_PATH", str(RULES))
    get_settings.cache_clear()
    fake = FakeLLM(responder=llm_responder)
    monkeypatch.setattr("app.qa.service.get_provider", lambda _s: fake)
    monkeypatch.setattr("app.llm.base.get_provider", lambda _s: fake)
    make_user(db, "admin1", "admin")
    make_user(db, "contrib1", "contributor")
    make_user(db, "viewer1", "viewer")
    with TestClient(create_app(get_settings())) as c:
        yield c
    get_settings.cache_clear()


def test_full_flow_upload_index_ask_review_export_feedback(client: TestClient, db: Session, tmp_path: Path) -> None:
    contrib = login_headers(client, "contrib1")
    admin = login_headers(client, "admin1")
    viewer = login_headers(client, "viewer1")
    pdf = make_tcvn_pdf(tmp_path)

    # Quyền: viewer không được nạp văn bản.
    denied = client.post("/corpus/upload", headers=viewer, files={"file": ("a.pdf", pdf.read_bytes())}, data={"source": "test"})
    assert denied.status_code == 403
    # Bắt buộc ghi nguồn.
    assert client.post("/corpus/upload", headers=contrib, files={"file": ("a.pdf", pdf.read_bytes())},
                       data={"source": ""}).status_code == 422

    up = client.post("/corpus/upload", headers=contrib, files={"file": ("tcvn.pdf", pdf.read_bytes(), "application/pdf")},
                     data={"source": "Bản mua hợp pháp", "license": "nội bộ"})
    assert up.status_code == 202
    csv = client.post("/validity/import", headers=contrib, files={"docs": ("d.csv", LEGAL_DOCS.encode())})
    assert csv.json()["docs"]["created"] == 1
    assert drain(db) == 1
    docs = client.get("/documents", headers=viewer).json()
    assert docs[0]["doc_number"] == "TCVN 4054:2005" and client.get(f"/documents/{docs[0]['id']}/chunks", headers=viewer).json()

    # Hỏi đáp khi chưa có chỉ mục.
    first = client.post("/qa/ask", headers=viewer, json={"question": "Bề rộng làn xe?"}).json()
    assert not first["grounded"] and "Chưa có chỉ mục" in first["answer"]

    assert client.post("/index/reindex", headers=contrib).status_code == 202
    drain(db)
    version = client.get("/index/versions", headers=viewer).json()[0]
    assert client.post(f"/index/{version['id']}/promote", headers=contrib).status_code == 403
    assert client.post(f"/index/{version['id']}/promote", headers=admin).status_code == 200

    ask = client.post("/qa/ask", headers=viewer, json={"question": "Bề rộng một làn xe tối thiểu là bao nhiêu?"}).json()
    assert ask["grounded"] and ask["citations"] and ask["sources"]
    chunk_id = ask["citations"][0]["chunk_id"]
    assert client.post("/feedback", headers=viewer, json={"kind": "retrieval", "label": "positive", "query": "làn xe",
                                                          "chunk_id": chunk_id}).status_code == 201
    assert client.post("/feedback", headers=viewer, json={"kind": "retrieval", "label": "positive"}).status_code == 422

    # Rà soát hồ sơ: .docx trích dẫn TCVN 4054:2005 (còn hiệu lực) → không có lỗi hiệu lực; làn xe 3,25 < 3,5 → lỗi luật.
    review = client.post("/reviews", headers=contrib, data={"at_date": "2024-01-01"},
                         files={"file": ("hs.docx", make_decree_docx(tmp_path).read_bytes())})
    assert review.status_code == 202
    drain(db)
    job = next(j for j in client.get("/jobs", headers=viewer).json() if j["kind"] == "review_upload")
    assert job["status"] == "succeeded", job["error"]
    run_id = job["result"]["review_run_id"]
    detail = client.get(f"/reviews/{run_id}", headers=viewer).json()
    cats = {f["category"] for f in detail["findings"]}
    assert "rule" in cats and detail["findings"][0]["severity"] == "error"
    rule = next(f for f in detail["findings"] if f["category"] == "rule")
    assert client.post("/feedback", headers=viewer, json={"kind": "finding", "label": "negative", "finding_id": rule["id"]}).status_code == 201
    assert next(f for f in client.get(f"/reviews/{run_id}", headers=viewer).json()["findings"] if f["id"] == rule["id"])["feedback"] == "rejected"

    word = client.get(f"/reviews/{run_id}/export?fmt=docx", headers=viewer)
    assert word.status_code == 200 and docx.Document(BytesIO(word.content)).tables
    xlsx = client.get(f"/reviews/{run_id}/export?fmt=xlsx", headers=viewer)
    assert load_workbook(BytesIO(xlsx.content)).active.max_row >= 2
    assert client.get(f"/reviews/{run_id}/export?fmt=pdf", headers=viewer).status_code == 422
    assert client.get("/reviews/999", headers=viewer).status_code == 404
    stats = client.get("/stats", headers=viewer).json()
    assert stats["active_index"] == version["id"] and stats["chunks"] > 0


def test_validity_resolve_and_endpoints_require_auth(client: TestClient, db: Session) -> None:
    for path in ("/stats", "/documents", "/validity/docs", "/index/versions", "/jobs", "/reviews"):
        assert client.get(path).status_code == 401, path
    viewer = login_headers(client, "viewer1")
    contrib = login_headers(client, "contrib1")
    client.post("/validity/import", headers=contrib, files={"docs": ("d.csv", LEGAL_DOCS.encode())})
    r = client.get("/validity/resolve", headers=viewer, params={"ref": "tcvn 4054 : 2005", "at": "2024-01-01"}).json()
    assert r["found"] and r["severity"] == "ok"
    assert client.get("/validity/resolve", headers=viewer, params={"ref": "TCVN 99:2001"}).json()["severity"] == "warning"
    assert client.get("/validity/docs", headers=viewer).json()[0]["key"] == "TCVN 4054:2005"


def test_upload_too_large_returns_413(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    contrib = login_headers(client, "contrib1")
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    get_settings.cache_clear()
    big = b"%PDF" + b"0" * (2 * 1024 * 1024)
    r = client.post("/corpus/upload", headers=contrib, files={"file": ("big.pdf", big)}, data={"source": "x" * 5})
    assert r.status_code == 413
