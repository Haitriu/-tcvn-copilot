"""Rà soát hồ sơ: hiệu lực (tra DB) → thông số (LLM trích) → so ngưỡng (luật) → phán định định tính (LLM + verifier)."""

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingest.models import Chunk, SourceDocument
from app.jobs.registry import job_handler
from app.llm.base import LLMProvider
from app.qa.verifier import Passage
from app.review.judge import judge
from app.review.models import Finding, ReviewRun
from app.review.params import extract_params_report
from app.review.rules import Rule, evaluate, load_rules
from app.validity.refs import extract_refs
from app.validity.service import check_text

SENTENCE = re.compile(r"(?<=[.;!?])\s+|\n")


@dataclass
class ReviewConfig:
    rules: list[Rule]
    model_extract: str = "claude-haiku-5-5"
    model_judge: str = "claude-sonnet-5-5"
    max_judged: int = 20
    confidential: bool = False  # true ⇒ không gửi nội dung hồ sơ cho LLM ngoài


def _location_of(db: Session, source_id: int, needle: str) -> str:
    row = db.execute(select(Chunk.label, Chunk.page_from).where(
        Chunk.source_document_id == source_id, Chunk.text.contains(needle)).order_by(Chunk.seq).limit(1)).first()
    return f"{row.label} (trang {row.page_from})" if row else ""


def review(db: Session, source_id: int, llm: LLMProvider, config: ReviewConfig, *, at_date: date | None = None,
           retriever: Any = None, user_id: int | None = None) -> ReviewRun:
    source = db.get(SourceDocument, source_id)
    if source is None:
        raise LookupError(f"Không có tài liệu {source_id}")
    at = at_date or date.today()
    findings: list[Finding] = []

    def add(severity: str, category: str, message: str, **kw: Any) -> None:
        findings.append(Finding(severity=severity, category=category, message=message, **kw))

    # 1) Hiệu lực văn bản được viện dẫn — hoàn toàn xác định, không dùng LLM.
    for res in check_text(db, source.full_text, at):
        if res.severity != "ok":
            add(res.severity, "validity", res.message, evidence=res.mention_key,
                clause=res.current_doc_key, location=_location_of(db, source_id, res.mention_key.split(":")[0]))

    # 2) Thông số + luật ngưỡng.
    if config.confidential:
        params, failed_windows = [], 0
        add("info", "coverage", "Hồ sơ đánh dấu mật: KHÔNG gửi nội dung cho LLM nên bỏ qua kiểm tra thông số và điều khoản định tính; "
            "chỉ kiểm tra hiệu lực văn bản viện dẫn. Cần rà soát thủ công các phần còn lại.")
    else:
        extraction = extract_params_report(llm, source.full_text, config.rules, model=config.model_extract)
        params, failed_windows = extraction.params, extraction.failed_windows
        if failed_windows:
            add("warning", "coverage", f"Không trích xuất được thông số ở {failed_windows}/{extraction.windows} đoạn hồ sơ do dịch vụ LLM lỗi "
                "hoặc trả kết quả không hợp lệ. Kiểm tra thông số CHƯA đầy đủ — không kết luận 'đạt' từ báo cáo này; hãy chạy lại.")
        elif config.rules and not params:
            add("info", "coverage", f"Không tìm thấy thông số nào thuộc danh sách {len({r.param for r in config.rules})} thông số có luật kiểm tra. "
                "Cần rà soát thông số thủ công.")
    for r in evaluate(config.rules, params):
        rule, p = r.rule, r.param
        where = p.location or ""
        if r.status == "fail":
            add(rule.severity, "rule", f"{rule.description or rule.param}: {p.value} {p.unit} không đạt yêu cầu "
                f"({rule.op} {rule.threshold} {rule.unit}).", evidence=f"{p.param} = {p.value} {p.unit}",
                clause=f"{rule.source_clause} — {rule.quote}".strip(" —"), location=where, citation={"rule_id": rule.id})
        elif r.status == "unit_mismatch":
            add("warning", "rule", f"Không so được {rule.param}: đơn vị '{p.unit}' không tương thích '{rule.unit}'.",
                evidence=f"{p.param} = {p.value} {p.unit}", clause=rule.source_clause, location=where)

    # 3) Điều khoản định tính: câu trong hồ sơ viện dẫn tiêu chuẩn → so với đoạn truy xuất được (cần retriever + LLM).
    judged = judge_failed = 0
    if retriever is not None and not config.confidential:
        for sentence in (s.strip() for s in SENTENCE.split(source.full_text)):
            if judged >= config.max_judged:
                break
            refs = extract_refs(sentence)
            if not refs or len(sentence) < 30:
                continue
            judged += 1
            hits = retriever.search(sentence, k=4, at_date=at)
            passages = [Passage(h.chunk_id, db.get(Chunk, h.chunk_id).text, db.get(Chunk, h.chunk_id).label) for h in hits]
            j = judge(llm, sentence, passages, model=config.model_judge)
            judge_failed += j.failed
            if j.verdict == "inconsistent":
                add("warning", "judge", j.explanation, evidence=sentence, location=_location_of(db, source_id, sentence[:40]),
                    clause="; ".join(f"[{c.chunk_id}] {c.quote}" for c in j.citations),
                    citation={"citations": [{"chunk_id": c.chunk_id, "quote": c.quote} for c in j.citations]})
    if judge_failed:
        add("warning", "coverage", f"Không phán định được {judge_failed}/{judged} câu có viện dẫn tiêu chuẩn do dịch vụ LLM lỗi hoặc trả kết quả "
            "không hợp lệ. Phần này CHƯA được kiểm; hãy chạy lại.")
    # Chỉ ghi sau khi gọi xong mô hình, để không giữ giao dịch ghi trong lúc chờ mạng.
    run = ReviewRun(source_document_id=source_id, created_by=user_id, at_date=at)
    db.add(run)
    db.flush()
    for finding in findings:
        finding.run_id = run.id
    db.add_all(findings)
    run.summary = {"errors": sum(f.severity == "error" for f in findings), "warnings": sum(f.severity == "warning" for f in findings),
                   "params_extracted": len(params), "sentences_judged": judged,
                   "extraction_failed_windows": failed_windows}
    db.flush()
    return run


@job_handler("review_document")
def _handle(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    from pathlib import Path

    from app.core.config import get_settings
    from app.llm.personal import provider_for

    settings = get_settings()
    rules = load_rules(Path(payload["rules_path"]).read_text(encoding="utf-8")) if payload.get("rules_path") else []
    config = ReviewConfig(rules, settings.llm_model_extract, settings.llm_model_judge,
                          confidential=bool(payload.get("confidential")))
    at = date.fromisoformat(payload["at_date"]) if payload.get("at_date") else None
    run = review(db, payload["source_document_id"], provider_for(settings, payload.get("user_id"), db), config, at_date=at, user_id=payload.get("user_id"))
    db.commit()
    return {"review_run_id": run.id, **(run.summary or {})}


@job_handler("review_upload")
def _handle_upload(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Ingest hồ sơ vừa upload rồi rà soát (dùng chỉ mục đang hoạt động nếu có)."""
    from pathlib import Path

    from app.core.config import get_settings
    from app.documents.models import StoredFile
    from app.ingest.service import ingest_file
    from app.llm.personal import provider_for
    from app.qa.service import get_retriever

    settings = get_settings()
    stored = db.get(StoredFile, payload["stored_file_id"])
    version_id = payload.get("dataset_version_id")
    # Tệp đã nạp thì dùng lại: nạp lại sẽ xoá bản cũ mà các phiên rà soát trước (có thể của người khác) đang trỏ tới.
    source = db.scalar(select(SourceDocument).where(
        SourceDocument.stored_file_id == stored.id, SourceDocument.dataset_version_id == version_id)
    ) or ingest_file(db, stored, version_id)
    db.commit()
    rules = load_rules(Path(settings.rules_path).read_text(encoding="utf-8")) if settings.rules_path else []
    config = ReviewConfig(rules, settings.llm_model_extract, settings.llm_model_judge,
                          confidential=bool(payload.get("confidential")))
    at = date.fromisoformat(payload["at_date"]) if payload.get("at_date") else None
    run = review(db, source.id, provider_for(settings, payload.get("user_id"), db), config, at_date=at, retriever=get_retriever(db, settings),
                 user_id=payload.get("user_id"))
    db.commit()
    return {"review_run_id": run.id, "source_document_id": source.id, **(run.summary or {})}
