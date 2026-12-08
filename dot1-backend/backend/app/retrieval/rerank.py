from typing import Protocol

from app.retrieval.embed import tokens


class Reranker(Protocol):
    def score(self, query: str, passages: list[str]) -> list[float]: ...


class NoopReranker:
    def score(self, query: str, passages: list[str]) -> list[float]:
        return [0.0] * len(passages)


class OverlapReranker:
    """Tỷ lệ từ truy vấn xuất hiện trong đoạn (đơn giản, xác định). Thay bằng cross-encoder fine-tune ở bản thật."""

    def score(self, query: str, passages: list[str]) -> list[float]:
        q = set(tokens(query))
        return [len(q & set(tokens(p))) / max(len(q), 1) for p in passages]
