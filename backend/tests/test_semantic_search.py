"""Tìm theo nghĩa bằng e5-small: ghép thứ hạng, tải tệp mô hình, và cách chạy khi máy thiếu tệp. Không gọi mạng, không cần mô hình thật."""

import hashlib
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from app.ingest import official
from app.retrieval import embed, model_files
from app.retrieval.embed import E5Embedder, FakeEmbedder, WordsOnly, embedder_of_index, get_embedder
from app.retrieval.hybrid import Retriever
from app.retrieval.index import active_index, build_index, promote_index
from sqlalchemy.orm import Session

from . import test_retrieval_smoke as smoke

AT = date(2024, 1, 1)
corpus = smoke.corpus


class Meaning(FakeEmbedder):
    """Mô hình giả: chỉ đoạn chứa `target` là gần nghĩa với mọi câu hỏi."""

    name = "nghia-gia"
    semantic = True

    def __init__(self, target: str) -> None:
        self.target, self.seen = target, []

    def embed(self, texts: list[str]) -> np.ndarray:
        self.seen += texts
        return np.array([[1.0, 0.0] if self.target in t else [0.0, 1.0] for t in texts], dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return np.array([1.0, 0.0], dtype=np.float32)


def test_meaning_finds_a_passage_that_shares_no_word(db: Session, corpus, tmp_path: Path) -> None:
    chunk_id = corpus["TCVN 4054:2005"][1]
    question = "zzz"
    words = FakeEmbedder()
    assert Retriever(db, build_index(db, words, root=tmp_path / "a"), words).search(question, at_date=AT) == []
    model = Meaning("Tầm nhìn")
    r = Retriever(db, build_index(db, model, root=tmp_path / "b"), model)
    first = r.search(question, k=1, at_date=AT)[0]
    assert "tầm nhìn" in r.texts[r.ids.index(first.chunk_id)].lower() and first.dense_rank == 1 and first.bm25_rank is None
    assert chunk_id in r.ids
    # Câu trống không có nghĩa để so, nên không trả về đoạn ngẫu nhiên.
    assert r.search("  ?", at_date=AT) == []


def test_vectors_carry_the_title_of_the_document(db: Session, corpus, tmp_path: Path) -> None:
    from app.ingest.models import SourceDocument

    document = db.query(SourceDocument).filter_by(doc_number="TCVN 4054:2005").one()
    document.title = "Tên để thử"
    db.flush()
    model = Meaning("x")
    build_index(db, model, root=tmp_path)
    assert any(t.startswith("Tên để thử\n") for t in model.seen)


def test_words_still_count_next_to_meaning(db: Session, corpus, tmp_path: Path) -> None:
    model = Meaning("không có trong kho")
    hits = Retriever(db, build_index(db, model, root=tmp_path), model).search("tầm nhìn tối thiểu", k=6, at_date=AT)
    assert any(h.bm25_rank for h in hits) and all(h.dense_rank for h in hits)


@pytest.mark.parametrize("target", ["Tầm nhìn", "Bề rộng"])
def test_meaning_breaks_the_tie_between_word_matches(db: Session, corpus, tmp_path: Path, target: str) -> None:
    model = Meaning(target)
    r = Retriever(db, build_index(db, model, root=tmp_path), model)
    assert r.texts[r.ids.index(r.search("tối thiểu", k=1, at_date=AT)[0].chunk_id)].startswith(target)


def test_loader_rebuilds_a_word_index_once_the_model_is_there(db: Session, corpus, settings, monkeypatch: pytest.MonkeyPatch) -> None:
    from contextlib import nullcontext

    model = Meaning("Tầm nhìn")
    monkeypatch.setattr(settings, "embedder", "auto")
    monkeypatch.setattr(official, "SessionLocal", lambda: nullcontext(db))
    monkeypatch.setattr(official, "init_db", lambda _engine: None)
    monkeypatch.setattr(official, "load", lambda *_: [])
    monkeypatch.setattr("sys.argv", ["official", "--kich-hoat"])
    promote_index(db, build_index(db, FakeEmbedder()).id)
    before = active_index(db).id
    # Không tải được mô hình: giữ chỉ mục cũ, không báo lỗi.
    monkeypatch.setattr(model_files, "main", lambda: 1)
    assert official.main() == 0 and active_index(db).id == before
    monkeypatch.setattr(model_files, "main", lambda: 0)
    monkeypatch.setattr(official, "get_embedder", lambda _name: model)
    assert official.main() == 0 and active_index(db).embedder == model.name
    rebuilt = active_index(db).id
    assert official.main() == 0 and active_index(db).id == rebuilt


def test_e5_marks_questions_and_passages_and_averages_real_tokens_only() -> None:
    model = E5Embedder.__new__(E5Embedder)
    asked: list[str] = []

    def encode(texts: list[str]):
        asked.extend(texts)
        return [SimpleNamespace(ids=[1, 2, 3], attention_mask=[1, 1, 0]) for _ in texts]

    def run(_names, feed):
        assert set(feed) == {"input_ids", "attention_mask"}
        # Từ thứ ba là phần chèn thêm; tính nhầm nó thì vector lệch hẳn.
        return [np.tile(np.array([[3.0, 0.0], [3.0, 8.0], [900.0, 0.0]], dtype=np.float32), (len(feed["input_ids"]), 1, 1))]

    model._tokenizer, model._session, model._inputs = SimpleNamespace(encode_batch=encode), SimpleNamespace(run=run), {"input_ids", "attention_mask"}
    assert model.embed_query("hỏi") == pytest.approx([0.6, 0.8])
    assert asked == ["query: hỏi"]


def test_e5_keeps_the_order_of_passages_when_batching_by_length(monkeypatch: pytest.MonkeyPatch) -> None:
    model = E5Embedder.__new__(E5Embedder)
    monkeypatch.setattr(model, "BATCH", 2, raising=False)
    monkeypatch.setattr(model, "_run", lambda texts: np.array([[float(t.removeprefix("passage: ").strip("x"))] * 384 for t in texts]), raising=False)
    assert model.embed(["1xxxxxx", "2", "3xxx", "4x", "5xxxxxxxxx"])[:, 0].tolist() == [1, 2, 3, 4, 5]


def test_missing_model_falls_back_to_words(settings) -> None:
    assert get_embedder("auto").name == FakeEmbedder.name
    with pytest.raises(RuntimeError, match="model_files"):
        get_embedder("e5-small")
    # Chỉ mục đã lập bằng mô hình vẫn tra được theo từ.
    stand_in = embedder_of_index(E5Embedder.name)
    assert isinstance(stand_in, WordsOnly) and stand_in.name == E5Embedder.name and not stand_in.semantic
    assert embedder_of_index("fake").name == FakeEmbedder.name


def test_auto_uses_the_model_once_both_files_are_there(settings, monkeypatch: pytest.MonkeyPatch) -> None:
    made = SimpleNamespace(name=E5Embedder.name)
    monkeypatch.setattr(embed, "_e5", lambda directory: made)
    folder = embed.e5_directory()
    folder.mkdir(parents=True)
    (folder / "model.onnx").write_bytes(b"m")
    assert get_embedder("auto").name == FakeEmbedder.name
    (folder / "tokenizer.json").write_bytes(b"t")
    assert get_embedder("auto") is made and embedder_of_index(E5Embedder.name) is made


def _client(bodies: dict[str, bytes], calls: list[str]) -> httpx.Client:
    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=bodies[str(request.url)])

    return httpx.Client(transport=httpx.MockTransport(answer))


def test_model_files_are_checked_and_fetched_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    good, calls = b"mo hinh", []
    monkeypatch.setattr(model_files, "FILES", {"model.onnx": ("https://a/m", hashlib.sha256(good).hexdigest())})
    with _client({"https://a/m": good}, calls) as client:
        assert model_files.fetch(client, tmp_path) and not model_files.fetch(client, tmp_path)
    assert (tmp_path / "model.onnx").read_bytes() == good and len(calls) == 1


def test_tampered_model_file_is_never_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_files, "FILES", {"model.onnx": ("https://a/m", "0" * 64)})
    with _client({"https://a/m": b"la"}, []) as client, pytest.raises(ValueError, match="SHA-256"):
        model_files.fetch(client, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_model_sources_are_pinned() -> None:
    for url, sha256 in model_files.FILES.values():
        assert url.startswith("https://huggingface.co/") and "/main/" not in url and len(sha256) == 64
