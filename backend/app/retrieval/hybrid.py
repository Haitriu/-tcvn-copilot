"""Truy xuất lai: BM25 + vector (cosine) hợp nhất bằng RRF, lọc hiệu lực, rerank tùy chọn."""

from dataclasses import dataclass
from datetime import date
from math import log

import numpy as np
from rank_bm25 import BM25Okapi
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingest.models import Chunk, SourceDocument
from app.retrieval.embed import Embedder, tokens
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


class Retriever:
    def __init__(self, db: Session, version: IndexVersion, embedder: Embedder, reranker: Reranker | None = None) -> None:
        if version.embedder != embedder.name:
            raise ValueError(f"Chỉ mục dùng embedder {version.embedder}, không khớp {embedder.name}")
        self.db, self.embedder, self.reranker = db, embedder, reranker or NoopReranker()
        matrix, ids = load_index(version)
        rows = {r.id: r for r in db.execute(public_corpus_chunks().where(Chunk.id.in_(ids)))}
        # Chỉ mục cũ có thể còn chứa các đoạn đã bị loại khỏi kho tham chiếu.
        positions = [i for i, chunk_id in enumerate(ids) if chunk_id in rows]
        self.matrix = matrix if len(positions) == len(ids) else matrix[positions]
        self.ids = [ids[i] for i in positions]
        self.texts = [rows[i].text for i in self.ids]
        self.bm25 = BM25Okapi([tokens(t) or ["_"] for t in self.texts]) if self.ids else None
        self._doc_of = {r.id: r.source_document_id for r in rows.values()}
        self._docs = {d.id: d for d in db.scalars(select(SourceDocument).where(SourceDocument.id.in_(set(self._doc_of.values()))))}

    def coverage(self, query: str, hits: list[Hit]) -> float:
        """Phần từ của câu hỏi (từ hiếm nặng hơn) có trong đoạn khớp nhất, 0 đến 1. Từ kho không có thì nặng nhất."""
        asked = set(tokens(query))
        if not hits or not asked:
            return 0.0
        words = [set(tokens(t)) for t in self.texts]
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
        dense = self.matrix @ self.embedder.embed([query])[0]
        dense_order = list(np.argsort(-dense)[:pool])
        bm = self.bm25.get_scores(tokens(query) or ["_"])
        bm_order = [i for i in np.argsort(-bm)[:pool] if bm[i] > 0]
        dense_rank = {int(i): r for r, i in enumerate(dense_order, start=1)}
        bm_rank = {int(i): r for r, i in enumerate(bm_order, start=1)}
        fused: dict[int, float] = {}
        for ranks in (dense_rank, bm_rank):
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
