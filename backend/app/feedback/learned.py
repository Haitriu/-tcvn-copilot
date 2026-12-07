"""Reranker học từ phản hồi (logistic regression trên đặc trưng rẻ) — phần "train lại" chạy được không cần GPU.

Đặc trưng cặp (truy vấn, đoạn): tỷ lệ phủ từ truy vấn, độ trùng bigram, phủ trong nhãn/đường dẫn, độ dài log, có số liệu.
Khi có GPU/VPS có thể thay bằng cross-encoder fine-tune qua cùng giao diện `Reranker`.
"""

import itertools
import re
from dataclasses import dataclass, field

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression

from app.feedback.models import Feedback
from app.ingest.models import Chunk
from app.retrieval.embed import tokens


def _features(query: str, text: str) -> list[float]:
    q, t = tokens(query), tokens(text)
    qs, ts = set(q), set(t)
    qb = set(itertools.pairwise(q))
    tb = set(itertools.pairwise(t))
    head = set(tokens(text.split("\n", 1)[0]))
    return [len(qs & ts) / max(len(qs), 1), len(qb & tb) / max(len(qb), 1), len(qs & head) / max(len(qs), 1),
            float(np.log1p(len(t))), float(bool(re.search(r"\d", text)))]


@dataclass
class LearnedReranker:
    model: LogisticRegression | None = None
    trained_on: int = 0
    classes_seen: set = field(default_factory=set)

    def fit(self, pairs: list[tuple[str, str, int]]) -> "LearnedReranker":
        labels = {y for _, _, y in pairs}
        if labels != {0, 1}:
            raise ValueError("Cần cả mẫu dương và âm để huấn luyện reranker")
        x = np.array([_features(q, t) for q, t, _ in pairs])
        y = np.array([label for _, _, label in pairs])
        self.model = LogisticRegression(max_iter=500, class_weight="balanced").fit(x, y)
        self.trained_on = len(pairs)
        return self

    def score(self, query: str, passages: list[str]) -> list[float]:
        if self.model is None:
            return [0.0] * len(passages)
        x = np.array([_features(query, p) for p in passages])
        return [float(v) for v in self.model.predict_proba(x)[:, 1]]

    def save(self, path: str) -> None:
        joblib.dump(self, path)

    @staticmethod
    def load(path: str) -> "LearnedReranker":
        # Chỉ nạp artifact do chính hệ thống tạo trong thư mục dữ liệu.
        return joblib.load(path)


def training_pairs(db, negatives_per_positive: int = 3) -> list[tuple[str, str, int]]:
    """Cặp (truy vấn, văn bản đoạn, nhãn) từ bảng Feedback loại `retrieval`."""
    from sqlalchemy import select

    pairs = []
    rows = db.execute(select(Feedback.query, Feedback.label, Chunk.text).join(Chunk, Chunk.id == Feedback.chunk_id).where(
        Feedback.kind == "retrieval", Feedback.query.is_not(None)))
    for query, label, text in rows:
        pairs.append((query, text, 1 if label == "positive" else 0))
    return pairs
