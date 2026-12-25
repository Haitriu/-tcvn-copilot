"""Embedder: giao diện + bản Fake xác định (băm n-gram, có tương đồng từ vựng) + bge-m3 tùy chọn."""

import hashlib
import itertools
import re
import unicodedata
from typing import Protocol

import numpy as np


class Embedder(Protocol):
    name: str
    dim: int
    semantic: bool  # vector có mang nghĩa hay chỉ băm từ

    def embed(self, texts: list[str]) -> np.ndarray: ...


def fold(text: str) -> str:
    """Chữ thường, bỏ dấu tiếng Việt (đ→d) để khớp cả khi người dùng gõ không dấu."""
    text = unicodedata.normalize("NFD", unicodedata.normalize("NFC", text).casefold().replace("đ", "d"))
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def tokens(text: str) -> list[str]:
    return re.findall(r"\w+", fold(text))


def pairs(text: str) -> list[str]:
    """Cặp âm tiết liền nhau. Phần lớn từ tiếng Việt có hai âm tiết, ví dụ "tĩnh không", "lan can"."""
    return joined(tokens(text))


def joined(words: list[str]) -> list[str]:
    return [f"{a} {b}" for a, b in itertools.pairwise(words)]


class FakeEmbedder:
    """Băm unigram + bigram từ vào vector 256 chiều rồi chuẩn hoá L2. Chỉ dùng cho test/dev."""

    name = "fake-hash-256"
    dim = 256
    semantic = False

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, text in enumerate(texts):
            toks = tokens(text)
            for gram in toks + pairs(text):
                h = int.from_bytes(hashlib.blake2b(gram.encode(), digest_size=8).digest(), "big")
                out[i, h % self.dim] += 1.0 if h & 1 << 40 else -1.0
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.maximum(norms, 1e-9)


class BgeM3Embedder:
    """bge-m3 qua sentence-transformers (cài riêng trên VPS). Tải trễ vì ~2,3 GB."""

    name = "bge-m3"
    dim = 1024
    semantic = True

    def __init__(self, model_name: str = "BAAI/bge-m3", batch_size: int = 16) -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError("Cần cài sentence-transformers để dùng embedder bge-m3 (xem docs/architecture.md)") from exc
        self._model = SentenceTransformer(model_name)
        self._batch = batch_size

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self._model.encode(texts, batch_size=self._batch, normalize_embeddings=True), dtype=np.float32)


def get_embedder(name: str) -> Embedder:
    if name in ("fake", FakeEmbedder.name):
        return FakeEmbedder()
    if name in ("bge-m3", "bge_m3", BgeM3Embedder.name):
        return BgeM3Embedder()
    raise ValueError(f"embedder không hỗ trợ: {name}")
