"""Embedder: giao diện + bản Fake xác định (băm n-gram, có tương đồng từ vựng) + e5-small chạy trên CPU + bge-m3 tùy chọn."""

import hashlib
import itertools
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import numpy as np

from app.core.config import get_settings


class Embedder(Protocol):
    name: str
    dim: int
    semantic: bool  # vector có mang nghĩa hay chỉ băm từ

    def embed(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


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

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed([text])[0]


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

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed([text])[0]


class E5Embedder:
    """multilingual-e5-small (giấy phép MIT) chạy bằng onnxruntime, không cần GPU. Tệp tải bằng app.retrieval.model_files.

    Dùng bản trọng số uint8 vì cho cùng kết quả trên mọi CPU; bản int8 cho AVX-512 có thể tràn số trên máy không có lệnh VNNI.
    """

    name = "e5-small-uint8"
    dim = 384
    semantic = True
    MAX_TOKENS = 512
    BATCH = 4  # lô lớn hơn không nhanh hơn trên CPU mà tốn bộ nhớ: lô 16 đỉnh 1,1 GB, lô 4 đỉnh 0,64 GB

    def __init__(self, directory: Path) -> None:
        import onnxruntime
        from tokenizers import Tokenizer

        self._tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self._tokenizer.enable_truncation(self.MAX_TOKENS)
        self._tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        options = onnxruntime.SessionOptions()
        options.enable_cpu_mem_arena = options.enable_mem_pattern = False  # vùng đệm giữ thêm 0,7 GB mà không nhanh hơn
        self._session = onnxruntime.InferenceSession(str(directory / "model.onnx"), options, providers=["CPUExecutionProvider"])
        self._inputs = {i.name for i in self._session.get_inputs()}

    def _run(self, texts: list[str]) -> np.ndarray:
        encoded = self._tokenizer.encode_batch(texts)
        ids = np.array([e.ids for e in encoded], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        hidden = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        mean = (hidden * mask[..., None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        return (mean / np.linalg.norm(mean, axis=1, keepdims=True)).astype(np.float32)

    def embed(self, texts: list[str]) -> np.ndarray:
        """Vector của các đoạn văn bản. Gom đoạn dài gần bằng nhau vào một lượt để đỡ phải chèn thêm."""
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        for start in range(0, len(order), self.BATCH):
            batch = order[start:start + self.BATCH]
            out[batch] = self._run([f"passage: {texts[i]}" for i in batch])
        return out

    def embed_query(self, text: str) -> np.ndarray:
        return self._run([f"query: {text}"])[0]


class WordsOnly(FakeEmbedder):
    """Thay cho mô hình của một chỉ mục khi máy này thiếu tệp mô hình: vẫn tra được theo từ."""

    def __init__(self, name: str) -> None:
        self.name = name


@lru_cache(maxsize=1)
def _e5(directory: Path) -> E5Embedder:
    return E5Embedder(directory)


def e5_directory() -> Path:
    return get_settings().data_dir / "models" / "e5-small"


def e5_ready() -> bool:
    return all((e5_directory() / name).is_file() for name in ("model.onnx", "tokenizer.json"))


def embedder_of_index(name: str) -> Embedder:
    """Embedder để tra một chỉ mục đã lập. Thiếu tệp mô hình thì tra theo từ, không báo lỗi cho người hỏi."""
    return WordsOnly(name) if name == E5Embedder.name and not e5_ready() else get_embedder(name)


def get_embedder(name: str) -> Embedder:
    if name == "auto":
        name = E5Embedder.name if e5_ready() else "fake"
    if name in ("fake", FakeEmbedder.name):
        return FakeEmbedder()
    if name in ("e5-small", E5Embedder.name):
        if not e5_ready():
            raise RuntimeError("Chưa có tệp mô hình e5-small. Chạy python -m app.retrieval.model_files để tải.")
        return _e5(e5_directory())
    if name in ("bge-m3", "bge_m3", BgeM3Embedder.name):
        return BgeM3Embedder()
    raise ValueError(f"embedder không hỗ trợ: {name}")
