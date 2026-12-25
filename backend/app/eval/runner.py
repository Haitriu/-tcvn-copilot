"""Đánh giá truy xuất trên golden set (JSONL) và cổng champion/challenger cho chỉ mục."""

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.eval.models import EvalRun
from app.ingest.models import Chunk, SourceDocument
from app.jobs.registry import job_handler
from app.retrieval.embed import Embedder, get_embedder
from app.retrieval.hybrid import Retriever
from app.retrieval.index import active_index, promote_index
from app.retrieval.models import IndexVersion
from app.retrieval.rerank import Reranker


@dataclass(frozen=True)
class GoldenCase:
    question: str
    expected: tuple[tuple[str, str], ...]  # (doc_number, label) — khóa ổn định qua các lần re-index
    at_date: date | None = None
    facts: tuple[str, ...] = ()


def load_golden(text: str) -> list[GoldenCase]:
    cases = []
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            expected = tuple((e["doc_number"], e["label"]) for e in raw["expected"])
            if not expected or not raw["question"].strip():
                raise ValueError("thiếu câu hỏi hoặc đáp án")
            cases.append(GoldenCase(raw["question"], expected, date.fromisoformat(raw["at_date"]) if raw.get("at_date") else None,
                                    tuple(raw.get("facts", ()))))
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError(f"Golden set dòng {n} không hợp lệ: {exc}") from None
    return cases


def _keys(db: Session, chunk_ids: list[int]) -> dict[int, tuple[str, str]]:
    rows = db.execute(select(Chunk.id, Chunk.label, SourceDocument.doc_number).join(
        SourceDocument, SourceDocument.id == Chunk.source_document_id).where(Chunk.id.in_(chunk_ids)))
    return {r.id: (r.doc_number or "", r.label) for r in rows}


_PART = re.compile(r" \(phần \d+/\d+\)$")


def _clauses(label: str) -> set[str]:
    """Các khoản mà nhãn nói tới. Khoản dài bị tách "(phần 1/2)", khoản ngắn được gộp "Khoản 1 – Khoản 2", tùy chữ đọc được."""
    return set(_PART.sub("", label).split(" – "))


def _matches(found: tuple[str, str], case: GoldenCase) -> bool:
    return any(found[0] == doc and _clauses(found[1]) & _clauses(label) for doc, label in case.expected)


def evaluate_retriever(db: Session, retriever: Retriever, cases: list[GoldenCase], k: int = 5) -> dict[str, float]:
    hits_at_k = reciprocal = 0.0
    for case in cases:
        hits = retriever.search(case.question, k=k, at_date=case.at_date or date.today())
        keys = _keys(db, [h.chunk_id for h in hits])
        ranked = [keys[h.chunk_id] for h in hits]
        position = next((i for i, key in enumerate(ranked, start=1) if _matches(key, case)), None)
        if position:
            hits_at_k += 1
            reciprocal += 1.0 / position
    n = max(len(cases), 1)
    return {f"hit@{k}": hits_at_k / n, "mrr": reciprocal / n}


def run_eval(db: Session, version: IndexVersion, embedder: Embedder, cases: list[GoldenCase], k: int = 5,
             reranker: Reranker | None = None) -> EvalRun:
    metrics = evaluate_retriever(db, Retriever(db, version, embedder, reranker), cases, k)
    run = EvalRun(index_version_id=version.id, k=k, n_cases=len(cases), metrics=metrics)
    db.add(run)
    db.flush()
    return run


def challenge(db: Session, challenger: IndexVersion, embedder: Embedder, cases: list[GoldenCase], k: int = 5,
              tolerance: float = 0.0, reranker: Reranker | None = None, *,
              apply: bool = False) -> tuple[bool, EvalRun, EvalRun | None]:
    """Đề xuất promote khi cả hai metric đạt ngưỡng. Chỉ áp dụng khi được yêu cầu."""
    new = run_eval(db, challenger, embedder, cases, k, reranker)
    champion = active_index(db)
    old = None
    if champion is not None and champion.id != challenger.id:
        old = run_eval(db, champion, get_embedder(champion.embedder) if champion.embedder != embedder.name else embedder,
                       cases, k)
        if any(new.metrics[m] < old.metrics[m] - tolerance for m in (f"hit@{k}", "mrr")):
            return False, new, old
    if apply:
        promote_index(db, challenger.id)
    return True, new, old


@job_handler("eval_index")
def _eval_job(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    from pathlib import Path

    from app.core.config import get_settings

    version = db.get(IndexVersion, payload["index_version_id"])
    cases = load_golden(Path(payload["golden_path"]).read_text(encoding="utf-8"))
    embedder = get_embedder(version.embedder if version else get_settings().embedder)
    would_promote, new, old = challenge(db, version, embedder, cases, payload.get("k", 5))
    db.commit()
    return {"would_promote": would_promote, "metrics": new.metrics, "champion_metrics": old.metrics if old else None}
