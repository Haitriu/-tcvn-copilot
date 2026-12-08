import json
from datetime import date
from io import BytesIO
from pathlib import Path

import docx
import pytest
from app.auth.models import User
from app.documents.models import StoredFile
from app.ingest.models import Chunk, SourceDocument
from app.llm.base import FakeLLM
from app.retrieval.embed import FakeEmbedder
from app.retrieval.hybrid import Retriever
from app.retrieval.index import build_index
from app.review.export import to_docx, to_xlsx
from app.review.models import Finding
from app.review.params import extract_params
from app.review.pipeline import ReviewConfig, review
from app.review.rules import ParamValue, RuleError, convert, evaluate, load_rules
from app.validity.models import LegalDoc, Relation
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from .conftest import corpus_version_id

RULES = load_rules((Path(__file__).resolve().parents[2] / "data" / "samples" / "rules_sample.yaml").read_text())
STANDARD = "Bề rộng một làn xe tối thiểu bằng 3.5 m đối với đường cấp III trở lên theo quy định."
DOC_TEXT = (
    "Thuyết minh thiết kế đường cấp III. Bề rộng làn xe 3,25 m. Tốc độ thiết kế 80 km/h.\n"
    "Thiết kế theo TCVN 4054:1998 về yêu cầu thiết kế đường ô tô.\n"
    "Mặt đường thiết kế theo TCVN 4054:2005 với làn xe rộng hơn mức tối thiểu của tiêu chuẩn này."
)


def make_seed(db: Session) -> tuple[int, Retriever]:
    db.add(User(username="seed", password_hash="x", role="admin"))
    old = LegalDoc(key="TCVN 4054:1998", doc_type="TCVN", status="in_force", effective_date=date(1998, 1, 1))
    new = LegalDoc(key="TCVN 4054:2005", doc_type="TCVN", status="in_force", effective_date=date(2005, 1, 1))
    db.add_all([old, new])
    db.flush()
    db.add(Relation(from_doc_id=new.id, relation="replaces", to_doc_id=old.id, effective_date=date(2005, 1, 1)))
    files = []
    for n in ("std", "proj"):
        f = StoredFile(sha256=n, original_name=n, size=1, path="-")
        db.add(f)
        db.flush()
        files.append(f)
    std = SourceDocument(stored_file_id=files[0].id, dataset_version_id=corpus_version_id(db, files[0].id), doc_type="TCVN", doc_number="TCVN 4054:2005")
    proj = SourceDocument(stored_file_id=files[1].id, dataset_version_id=None, doc_type="KHAC", doc_number=None,
                          full_text=DOC_TEXT)
    db.add_all([std, proj])
    db.flush()
    db.add(Chunk(source_document_id=std.id, seq=0, label="Mục 5.2.3", path=["TCVN 4054:2005"], kind="text", text=STANDARD,
                 page_from=1, page_to=1, char_start=0, char_end=len(STANDARD)))
    db.add(Chunk(source_document_id=proj.id, seq=0, label="Mục 2", path=["Hồ sơ"], kind="text", text=DOC_TEXT,
                 page_from=3, page_to=3, char_start=0, char_end=len(DOC_TEXT)))
    db.commit()
    emb = FakeEmbedder()
    # Chỉ mục chỉ gồm tiêu chuẩn; hồ sơ dự án không nằm trong kho tham chiếu.
    version = build_index(db, emb, root=Path(db.get_bind().url.database).parent / "idx")
    retriever = Retriever(db, version, emb)
    return proj.id, retriever


def responder(system: str, user: str, model: str) -> str:
    if "trích xuất thông số" in system:
        return json.dumps({"params": [
            {"param": "lane_width", "value": "3,25", "unit": "m", "location": "Mục 2"},
            {"param": "road_class", "value": "III", "unit": ""},
            {"param": "design_speed", "value": 80, "unit": "km/h"},
            {"param": "bịa", "value": "x"}, "rác",
        ]})
    return json.dumps({"verdict": "inconsistent", "explanation": "Làn xe nhỏ hơn mức tối thiểu.",
                       "citations": [{"chunk_id": 1, "quote": "Bề rộng một làn xe tối thiểu bằng 3.5 m"},
                                     {"chunk_id": 1, "quote": "Câu bịa không có trong đoạn nguồn nào"}]})


def test_rule_loading_errors_and_unit_conversion() -> None:
    assert [r.id for r in RULES] == ["lane-width-min-class3", "design-speed-range"]
    with pytest.raises(RuleError):
        load_rules("rules: [{id: a, param: p, op: '~', threshold: 1, unit: m, source_clause: x}]")
    with pytest.raises(RuleError):
        load_rules("rules: [{id: a, param: p, op: '>', threshold: 1, unit: m}]")
    dup = "rules: [{id: a, param: p, op: '>', threshold: 1, unit: m, source_clause: x}]"
    with pytest.raises(RuleError):
        load_rules(dup.replace("]", ", {id: a, param: p, op: '>', threshold: 1, unit: m, source_clause: x}]"))
    assert convert(325, "mm", "m") == pytest.approx(0.325) and convert(1, "m", "kpa") is None


def test_evaluate_applies_if_and_units() -> None:
    p = [ParamValue("lane_width", 325.0, "cm"), ParamValue("road_class", "III")]
    res = evaluate(RULES, p)
    assert res[0].status == "fail" and res[0].converted == pytest.approx(3.25)
    assert evaluate(RULES, [ParamValue("lane_width", 3.0, "m"), ParamValue("road_class", "II")]) == []  # không áp dụng
    assert evaluate(RULES, [ParamValue("lane_width", 3.6, "m"), ParamValue("road_class", "iii")])[0].status == "pass"
    assert evaluate(RULES, [ParamValue("lane_width", 3.0, "kpa"), ParamValue("road_class", "III")])[0].status == "unit_mismatch"
    assert evaluate(RULES, [ParamValue("design_speed", 130.0, "km/h")])[0].status == "fail"


def test_extract_params_tolerates_garbage() -> None:
    llm = FakeLLM(["không phải json", json.dumps({"params": [{"param": "lane_width", "value": "3,25", "unit": " m "}, {"x": 1}]})])
    assert extract_params(llm, "a" * 4000 + "\n" + "b" * 4000, RULES, model="m") == [ParamValue("lane_width", 3.25, "m", "")]
    assert "lane_width: Bề rộng một làn xe" in llm.calls[0]["user"]


def test_full_review_finds_expected_issues(db: Session) -> None:
    source_id, retriever = make_seed(db)
    llm = FakeLLM(responder=responder)
    run = review(db, source_id, llm, ReviewConfig(RULES), at_date=date(2024, 1, 1), retriever=retriever)
    db.commit()
    findings = db.scalars(select(Finding).where(Finding.run_id == run.id)).all()
    by_cat = {c: [f for f in findings if f.category == c] for c in ("validity", "rule", "judge")}
    # Hiệu lực: TCVN 4054:1998 đã bị thay thế bởi 4054:2005 ⇒ lỗi; 4054:2005 còn hiệu lực ⇒ không báo.
    assert len(by_cat["validity"]) == 1 and by_cat["validity"][0].severity == "error"
    assert "TCVN 4054:2005" in by_cat["validity"][0].message and by_cat["validity"][0].location.startswith("Mục 2")
    # Ngưỡng: làn xe 3,25 m < 3,5 m (cấp III) ⇒ lỗi; tốc độ 80 trong khoảng ⇒ không báo.
    assert len(by_cat["rule"]) == 1 and "3.25" in by_cat["rule"][0].message and by_cat["rule"][0].severity == "error"
    assert "TCVN 4054:2005 Mục 5.2.3" in by_cat["rule"][0].clause
    # Định tính: chỉ giữ trích dẫn nguyên văn; trích dẫn bịa bị loại.
    assert by_cat["judge"], "phải có phán định inconsistent có trích dẫn hợp lệ"
    cites = by_cat["judge"][0].citation["citations"]
    assert [c["quote"] for c in cites] == ["Bề rộng một làn xe tối thiểu bằng 3.5 m"]
    assert run.summary["errors"] == 2 and run.summary["params_extracted"] == 3


def test_confidential_mode_never_calls_llm(db: Session) -> None:
    source_id, retriever = make_seed(db)
    llm = FakeLLM()
    run = review(db, source_id, llm, ReviewConfig(RULES, confidential=True), at_date=date(2024, 1, 1), retriever=retriever)
    assert llm.calls == [] and run.summary["params_extracted"] == 0
    assert [f.category for f in db.scalars(select(Finding).where(Finding.run_id == run.id))] == ["validity", "coverage"]


def test_judge_without_valid_citation_yields_no_finding(db: Session) -> None:
    source_id, retriever = make_seed(db)
    bad = FakeLLM(responder=lambda s, u, m: json.dumps({"params": []}) if "trích xuất" in s else json.dumps(
        {"verdict": "inconsistent", "explanation": "x", "citations": [{"chunk_id": 1, "quote": "hoàn toàn bịa đặt ở đây"}]}))
    run = review(db, source_id, bad, ReviewConfig(RULES), at_date=date(2024, 1, 1), retriever=retriever)
    assert not [f for f in db.scalars(select(Finding).where(Finding.run_id == run.id)) if f.category == "judge"]


def test_missing_document_raises(db: Session) -> None:
    with pytest.raises(LookupError):
        review(db, 999, FakeLLM(), ReviewConfig([]))


def test_export_word_and_excel(db: Session) -> None:
    source_id, retriever = make_seed(db)
    run = review(db, source_id, FakeLLM(responder=responder), ReviewConfig(RULES), at_date=date(2024, 1, 1), retriever=retriever)
    findings = list(db.scalars(select(Finding).where(Finding.run_id == run.id)))
    word = docx.Document(BytesIO(to_docx(run, findings, "Hồ sơ mẫu")))
    assert len(word.tables[0].rows) == len(findings) + 1 and "Hồ sơ mẫu" in word.paragraphs[0].text
    sheet = load_workbook(BytesIO(to_xlsx(run, findings))).active
    assert sheet.max_row == len(findings) + 1 and sheet["B2"].value in ("Lỗi", "Cảnh báo")


def test_llm_failure_is_reported_not_silently_clean(db: Session) -> None:
    """LLM hỏng → báo cáo phải nói rõ phần thông số chưa kiểm tra, không được trông như 'hồ sơ sạch'."""
    source_id, _ = make_seed(db)
    run = review(db, source_id, FakeLLM(["không phải json"] * 5), ReviewConfig(RULES), at_date=date(2024, 1, 1))
    cov = [f for f in db.scalars(select(Finding).where(Finding.run_id == run.id)) if f.category == "coverage"]
    assert len(cov) == 1 and cov[0].severity == "warning" and "CHƯA đầy đủ" in cov[0].message
    assert run.summary["extraction_failed_windows"] >= 1


def test_confidential_review_states_what_was_skipped(db: Session) -> None:
    source_id, _ = make_seed(db)
    llm = FakeLLM(responder=responder)
    run = review(db, source_id, llm, ReviewConfig(RULES, confidential=True), at_date=date(2024, 1, 1))
    cov = [f for f in db.scalars(select(Finding).where(Finding.run_id == run.id)) if f.category == "coverage"]
    assert len(cov) == 1 and "mật" in cov[0].message and llm.calls == []  # không gửi gì cho LLM


def test_no_params_found_is_info_not_pass(db: Session) -> None:
    source_id, _ = make_seed(db)
    run = review(db, source_id, FakeLLM(responder=lambda *_: json.dumps({"params": []})), ReviewConfig(RULES), at_date=date(2024, 1, 1))
    cov = [f for f in db.scalars(select(Finding).where(Finding.run_id == run.id)) if f.category == "coverage"]
    assert len(cov) == 1 and cov[0].severity == "info" and "thủ công" in cov[0].message
