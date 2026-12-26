"""Truy xuất lai: nhiều thứ hạng hợp nhất bằng RRF, lọc hiệu lực, rerank tùy chọn.

Luôn có BM25 theo từ, BM25 theo cả từ và cặp từ, và hạng của cả điều chứa đoạn: câu hỏi thường dùng từ ở nhiều khoản
của một điều, trong khi mỗi đoạn chỉ là một khoản. Embedder hiểu nghĩa thì thêm thứ hạng theo vector. Embedder băm từ
kéo kết quả xuống (đo trên bộ câu hỏi mẫu) nên không được tính.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from itertools import chain
from math import log

import numpy as np
from rank_bm25 import BM25Okapi
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.ingest.models import Chunk, SourceDocument
from app.retrieval.embed import Embedder, joined, tokens
from app.retrieval.index import load_index, public_corpus_chunks
from app.retrieval.models import IndexVersion
from app.retrieval.rerank import NoopReranker, Reranker
from app.validity.refs import normalize_ref
from app.validity.service import replaces, resolve

RRF_K = 60
# Đo ngày 26/12/2026 với e5-small-uint8 trên 164 câu mẫu, hit@5: không vector 137, trọng số 1 được 145, 1,5 đến 2 được 146 đến 148.
MEANING_WEIGHT = 2.0
SAME_TEXT = 0.8  # phần từ chung để coi hai khoản cùng số ở hai văn bản là một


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


def _with_pairs(words: list[str]) -> list[str]:
    return words + joined(words) or ["_"]


def _words_and_pairs(text: str) -> list[str]:
    return _with_pairs(tokens(text))


def _article(path: list[str]) -> tuple[str, ...]:
    """Đường dẫn tới điều chứa đoạn; quy chuẩn và tài liệu không chia điều thì là mục chứa đoạn."""
    end = next((i for i, name in enumerate(path, start=1) if name.startswith("Điều ")), len(path))
    return tuple(path[:end])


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
        rows = {r.id: r for r in db.execute(corpus().add_columns(Chunk.label, Chunk.path).where(Chunk.id.in_(ids)))}
        # Chỉ mục cũ có thể còn chứa các đoạn đã bị loại khỏi kho tham chiếu.
        positions = [i for i, chunk_id in enumerate(ids) if chunk_id in rows]
        self.matrix = matrix if len(positions) == len(ids) else matrix[positions]
        self.ids = [ids[i] for i in positions]
        self.texts = [rows[i].text for i in self.ids]
        self._labels = [rows[i].label for i in self.ids]
        self._doc_of = {r.id: r.source_document_id for r in rows.values()}
        self._docs = {d.id: d for d in db.scalars(select(SourceDocument).where(SourceDocument.id.in_(set(self._doc_of.values()))))}
        self._numbers = {normalize_ref(d.doc_number) for d in self._docs.values() if d.doc_number}
        # Người hỏi hay gọi tên văn bản ("Luật Xây dựng", "quy chuẩn chiếu sáng") mà từng khoản không nhắc lại.
        titled = [f"{getattr(self._docs.get(self._doc_of[i]), 'title', None) or ''}\n{t}" for i, t in zip(self.ids, self.texts, strict=True)]
        # Tách từ là bước chậm nhất và nhiều dòng lặp lại ở mọi khoản, nên mỗi dòng chỉ tách một lần.
        lines = [t.split("\n") for t in titled]
        words = {line: tokens(line) for line in set(chain.from_iterable(lines))}
        texts = [[w for line in ls for w in words[line]] for ls in lines]
        self.bm25 = _BM25([t or ["_"] for t in texts]) if self.ids else None
        if self.ids:
            self.phrases = _BM25([_with_pairs(t) for t in texts])
            groups: dict[tuple, list[str]] = {}
            keys = [(self._doc_of[i], *_article(rows[i].path)) for i in self.ids]
            for key, ls in zip(keys, lines, strict=True):
                groups.setdefault(key, []).extend(ls)
            number = {key: n for n, key in enumerate(groups)}
            self._article_of = [number[key] for key in keys]
            # Tên văn bản và tiêu đề điều lặp ở mọi khoản, chỉ tính một lần.
            self.articles = _BM25([_with_pairs([w for line in dict.fromkeys(ls) for w in words[line]]) for ls in groups.values()])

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

    def _severity(self, i: int, at: date, cache: dict[int, str]) -> str:
        doc_id = self._doc_of[self.ids[i]]
        if doc_id not in cache:
            doc = self._docs.get(doc_id)
            found = resolve(self.db, doc.doc_number, at) if doc and doc.doc_number else None
            cache[doc_id] = found.severity if found else "ok"
            # Luật mới chưa tới ngày áp dụng không được chen vào chỗ của luật cũ còn hiệu lực trong kho.
            if found and found.doc and found.status_at_date == "not_yet_effective" and replaces(self.db, found.doc) & self._numbers:
                cache[doc_id] = "error"
        return cache[doc_id]

    def _same_clause(self, i: int, j: int) -> bool:
        """Cùng một khoản ở bản gốc và bản hợp nhất."""
        if self._labels[i] != self._labels[j] or self._doc_of[self.ids[i]] == self._doc_of[self.ids[j]]:
            return False
        a, b = set(tokens(self.texts[i])), set(tokens(self.texts[j]))
        return len(a & b) > SAME_TEXT * len(a | b)

    def _without_copies(self, ordered: list[int], at: date, cache: dict[int, str], limit: int) -> list[int]:
        """Khoản có ở cả bản gốc và bản hợp nhất chỉ chiếm một chỗ; giữ bản không kèm cảnh báo sửa đổi nếu có."""
        kept: list[int] = []
        for i in ordered:
            twin = next((n for n, j in enumerate(kept) if self._same_clause(i, j)), None)
            if twin is None:
                kept.append(i)
            elif self._severity(i, at, cache) == "ok" != self._severity(kept[twin], at, cache):
                kept[twin] = i
            if len(kept) == limit:
                break
        return kept

    def search(self, query: str, k: int = 5, *, at_date: date | None = None, include_expired: bool = False,
               pool: int = 50) -> list[Hit]:
        if not self.ids:
            return []
        at = at_date or date.today()
        bm_rank = _ranks(self.bm25.get_scores(tokens(query) or ["_"]), pool, positive=True)
        phrase_rank = _ranks(self.phrases.get_scores(_words_and_pairs(query)), pool, positive=True)
        # Câu trống không có nghĩa để so.
        dense_rank = _ranks(self.matrix @ self.embedder.embed_query(query), pool) if self.embedder.semantic and tokens(query) else {}
        fused: dict[int, float] = {}
        for ranks, weight in ((phrase_rank, 1.0), (bm_rank, 1.0), (dense_rank, MEANING_WEIGHT)):
            for i, r in ranks.items():
                fused[i] = fused.get(i, 0.0) + weight / (RRF_K + r)
        by_article = _ranks(self.articles.get_scores(_words_and_pairs(query)), pool, positive=True)
        for i in fused:
            if r := by_article.get(self._article_of[i]):
                fused[i] += 1.0 / (RRF_K + r)
        cache: dict[int, str] = {}
        ordered = sorted(fused, key=fused.__getitem__, reverse=True)
        if not include_expired:
            ordered = [i for i in ordered if self._severity(i, at, cache) != "error"]
        ordered = self._without_copies(ordered, at, cache, k * 3)
        rerank = self.reranker.score(query, [self.texts[i] for i in ordered])
        scored = sorted(zip(ordered, rerank, strict=True), key=lambda p: (fused[p[0]] + p[1] * 0.02), reverse=True)[:k]
        return [Hit(self.ids[i], fused[i] + r * 0.02, dense_rank.get(i), bm_rank.get(i), r) for i, r in scored]
