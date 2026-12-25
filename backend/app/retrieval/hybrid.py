"""Truy xuất lai: BM25 theo từ và một thứ hạng thứ hai, hợp nhất bằng RRF, lọc hiệu lực, rerank tùy chọn.

Thứ hạng thứ hai là vector khi embedder hiểu nghĩa. Embedder băm từ không hiểu nghĩa và kéo kết quả xuống (đo trên bộ
câu hỏi mẫu), nên khi đó dùng BM25 theo cả từ và cặp từ.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from math import log

import numpy as np
from rank_bm25 import BM25Okapi
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.ingest.models import Chunk, SourceDocument
from app.retrieval.embed import Embedder, pairs, tokens
from app.retrieval.index import load_index, public_corpus_chunks
from app.retrieval.models import IndexVersion
from app.retrieval.rerank import NoopReranker, Reranker
from app.validity.service import resolve

RRF_K = 60


@dataclass(frozen=True)
class Hit:
    chunk_id: int
    score: float
    dense_rank: int | None
    bm25_rank: int | None
    rerank_score: float = 0.0


class _BM25(BM25Okapi):
    """BM25 với idf luôn dương. Công thức của thư viện cho 0 hoặc số âm khi từ có trong nửa số đoạn, nên kho nhỏ không tìm được gì."""

    def _calc_idf(self, nd: dict[str, int]) -> None:
        self.idf = {word: log(1 + (self.corpus_size - n + 0.5) / (n + 0.5)) for word, n in nd.items()}


def _words_and_pairs(text: str) -> list[str]:
    return tokens(text) + pairs(text) or ["_"]


def _ranks(scores: np.ndarray, pool: int, *, positive: bool = False) -> dict[int, int]:
    order = np.argsort(-scores, kind="stable")[:pool]
    return {int(i): r for r, i in enumerate((i for i in order if not positive or scores[i] > 0), start=1)}


class Retriever:
    def __init__(self, db: Session, version: IndexVersion, embedder: Embedder, reranker: Reranker | None = None,
                 corpus: Callable[[], Select] = public_corpus_chunks) -> None:
        """`corpus` là câu chọn các đoạn được phép dùng; mặc định là kho pháp lý."""
        if version.embedder != embedder.name:
            raise ValueError(f"Chỉ mục dùng embedder {version.embedder}, không khớp {embedder.name}")
        self.db, self.embedder, self.reranker = db, embedder, reranker or NoopReranker()
        matrix, ids = load_index(version)
        rows = {r.id: r for r in db.execute(corpus().where(Chunk.id.in_(ids)))}
        # Chỉ mục cũ có thể còn chứa các đoạn đã bị loại khỏi kho tham chiếu.
        positions = [i for i, chunk_id in enumerate(ids) if chunk_id in rows]
        self.matrix = matrix if len(positions) == len(ids) else matrix[positions]
        self.ids = [ids[i] for i in positions]
        self.texts = [rows[i].text for i in self.ids]
        self._doc_of = {r.id: r.source_document_id for r in rows.values()}
        self._docs = {d.id: d for d in db.scalars(select(SourceDocument).where(SourceDocument.id.in_(set(self._doc_of.values()))))}
        # Người hỏi hay gọi tên văn bản ("Luật Xây dựng", "quy chuẩn chiếu sáng") mà từng khoản không nhắc lại.
        titled = [f"{getattr(self._docs.get(self._doc_of[i]), 'title', None) or ''}\n{t}" for i, t in zip(self.ids, self.texts, strict=True)]
        self.bm25 = _BM25([tokens(t) or ["_"] for t in titled]) if self.ids else None
        self.phrases = None if embedder.semantic or not self.ids else _BM25([_words_and_pairs(t) for t in titled])

    def coverage(self, query: str, hits: list[Hit]) -> float:
        """Phần từ và cặp từ của câu hỏi (càng hiếm càng nặng) có trong đoạn khớp nhất, 0 đến 1. Từ kho không có thì nặng nhất."""
        asked = set(_words_and_pairs(query))
        if not hits or not tokens(query):
            return 0.0
        words = [set(_words_and_pairs(t)) for t in self.texts]
        # Không dùng idf của BM25: thư viện cho trị số âm với từ có trong hơn nửa số đoạn.
        weights = {t: log(1 + len(words) / (1 + sum(t in w for w in words))) for t in asked}
        found = [words[self.ids.index(h.chunk_id)] for h in hits]
        return max(sum(weights[t] for t in asked & w) for w in found) / sum(weights.values())

    def _expired(self, doc_id: int, at: date, cache: dict[int, bool]) -> bool:
        if doc_id not in cache:
            doc = self._docs.get(doc_id)
            cache[doc_id] = bool(doc and doc.doc_number and resolve(self.db, doc.doc_number, at).severity == "error")
        return cache[doc_id]

    def search(self, query: str, k: int = 5, *, at_date: date | None = None, include_expired: bool = False,
               pool: int = 50) -> list[Hit]:
        if not self.ids:
            return []
        at = at_date or date.today()
        bm_rank = _ranks(self.bm25.get_scores(tokens(query) or ["_"]), pool, positive=True)
        dense_rank: dict[int, int] = {}
        if self.phrases is None:
            dense_rank = second = _ranks(self.matrix @ self.embedder.embed([query])[0], pool)
        else:
            second = _ranks(self.phrases.get_scores(_words_and_pairs(query)), pool, positive=True)
        fused: dict[int, float] = {}
        for ranks in (second, bm_rank):
            for i, r in ranks.items():
                fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + r)
        cache: dict[int, bool] = {}
        ordered = sorted(fused, key=fused.__getitem__, reverse=True)
        if not include_expired:
            ordered = [i for i in ordered if not self._expired(self._doc_of[self.ids[i]], at, cache)]
        ordered = ordered[: max(k * 3, k)]
        rerank = self.reranker.score(query, [self.texts[i] for i in ordered])
        scored = sorted(zip(ordered, rerank, strict=True), key=lambda p: (fused[p[0]] + p[1] * 0.02), reverse=True)[:k]
        return [Hit(self.ids[i], fused[i] + r * 0.02, dense_rank.get(i), bm_rank.get(i), r) for i, r in scored]
