from datetime import date

import numpy as np
import pytest
from app.documents.models import StoredFile
from app.ingest.models import Chunk, SourceDocument
from app.jobs import queue
from app.jobs.worker import run_once
from app.retrieval.embed import FakeEmbedder, fold, get_embedder, tokens
from app.retrieval.hybrid import Retriever
from app.retrieval.index import active_index, build_index, load_index, promote_index
from app.retrieval.rerank import OverlapReranker
from app.validity.models import LegalDoc, Relation
from app.validity.service import upcoming
from sqlalchemy.orm import Session

from .conftest import corpus_version_id

CORPUS = {
    "TCVN 4054:2005": [
        "Bề rộng một làn xe tối thiểu bằng 3,5 m đối với đường cấp III trở lên",
        "Tầm nhìn tối thiểu phải bảo đảm an toàn giao thông ở mọi vị trí trên tuyến",
        "Độ dốc dọc lớn nhất của đường cấp IV vùng núi không vượt quá 9 phần trăm",
    ],
    "10/2021/NĐ-CP": [
        "Chi phí đầu tư xây dựng bao gồm chi phí bồi thường và chi phí quản lý dự án",
        "Dự toán xây dựng được xác định theo định mức và giá xây dựng công trình",
    ],
    "TCVN 4054:1998": [
        "Bề rộng một làn xe tối thiểu bằng 3,0 m đối với đường cấp III",
    ],
}


@pytest.fixture
def corpus(db: Session) -> dict[str, list[int]]:
    from app.auth.models import User

    db.add(User(username="seed", password_hash="x", role="admin"))
    old = LegalDoc(key="TCVN 4054:1998", doc_type="TCVN", status="in_force", effective_date=date(1998, 1, 1))
    new = LegalDoc(key="TCVN 4054:2005", doc_type="TCVN", status="in_force", effective_date=date(2005, 1, 1))
    db.add_all([old, new])
    db.flush()
    db.add(Relation(from_doc_id=new.id, relation="replaces", to_doc_id=old.id, effective_date=date(2005, 1, 1)))
    ids: dict[str, list[int]] = {}
    for number, texts in CORPUS.items():
        stored = StoredFile(sha256=number.replace(" ", "x"), original_name=number, size=1, path="-")
        db.add(stored)
        db.flush()
        source = SourceDocument(stored_file_id=stored.id, dataset_version_id=corpus_version_id(db, stored.id), doc_type="TCVN", doc_number=number)
        db.add(source)
        db.flush()
        ids[number] = []
        for seq, text in enumerate(texts):
            chunk = Chunk(source_document_id=source.id, seq=seq, label=f"Mục {seq}", path=[number], kind="text",
                          text=text, page_from=1, page_to=1, char_start=0, char_end=len(text))
            db.add(chunk)
            db.flush()
            ids[number].append(chunk.id)
    db.commit()
    return ids


def make_retriever(db: Session, tmp_path, reranker=None) -> Retriever:
    emb = FakeEmbedder()
    version = build_index(db, emb, root=tmp_path / "idx")
    return Retriever(db, version, emb, reranker)


def test_fold_and_tokens() -> None:
    assert fold("Đường Ô TÔ, độ dốc") == "duong o to, do doc"
    assert tokens("Bề rộng làn xe") == tokens("be rong lan xe")


def test_fake_embedder_deterministic_and_normalized() -> None:
    e = FakeEmbedder()
    a, b = e.embed(["làn xe rộng 3,5 m", "làn xe rộng 3,5 m"])
    assert np.allclose(a, b) and np.linalg.norm(a) == pytest.approx(1.0, abs=1e-5)
    sim_near = float(e.embed(["bề rộng làn xe"])[0] @ e.embed(["bề rộng một làn xe tối thiểu"])[0])
    sim_far = float(e.embed(["bề rộng làn xe"])[0] @ e.embed(["dự toán chi phí quản lý dự án"])[0])
    assert sim_near > sim_far
    assert get_embedder(FakeEmbedder.name).name == get_embedder("fake").name  # tên lưu trong IndexVersion tra ngược được
    with pytest.raises(ValueError):
        get_embedder("khong-co")


def test_index_roundtrip_and_promote(db: Session, corpus, tmp_path) -> None:
    v1 = build_index(db, FakeEmbedder(), root=tmp_path)
    v2 = build_index(db, FakeEmbedder(), root=tmp_path)
    matrix, ids = load_index(v1)
    assert matrix.shape == (6, 256) and sorted(ids) == sorted(i for v in corpus.values() for i in v)
    promote_index(db, v1.id)
    promote_index(db, v2.id)
    db.commit()
    db.refresh(v1)
    assert active_index(db).id == v2.id and v1.status == "archived"


def test_search_finds_relevant_chunk_and_excludes_replaced_doc(db: Session, corpus, tmp_path) -> None:
    r = make_retriever(db, tmp_path)
    hits = r.search("bề rộng làn xe tối thiểu đường cấp III", k=3, at_date=date(2024, 1, 1))
    assert hits[0].chunk_id == corpus["TCVN 4054:2005"][0]
    assert corpus["TCVN 4054:1998"][0] not in [h.chunk_id for h in hits]  # văn bản đã bị thay thế bị loại
    with_expired = r.search("bề rộng làn xe tối thiểu đường cấp III", k=3, at_date=date(2024, 1, 1), include_expired=True)
    assert corpus["TCVN 4054:1998"][0] in [h.chunk_id for h in with_expired]
    # Tại năm 2000 bản 1998 còn hiệu lực nên được trả về.
    old = r.search("bề rộng làn xe tối thiểu đường cấp III", k=3, at_date=date(2000, 1, 1))
    assert corpus["TCVN 4054:1998"][0] in [h.chunk_id for h in old]


def test_hit_at_k_on_queries_without_diacritics(db: Session, corpus, tmp_path) -> None:
    r = make_retriever(db, tmp_path)
    cases = {
        "cho toi biet do doc doc toi da duong cap IV vung nui": corpus["TCVN 4054:2005"][2],
        "dutoan xay dung xac dinh theo dinh muc": corpus["10/2021/NĐ-CP"][1],
        "chi phi boi thuong va quan ly du an": corpus["10/2021/NĐ-CP"][0],
        "tam nhin an toan giao thong": corpus["TCVN 4054:2005"][1],
    }
    found = sum(expected in [h.chunk_id for h in r.search(q, k=3, at_date=date(2024, 1, 1))]
                for q, expected in cases.items())
    assert found >= 3


def test_hybrid_ranks_reported_and_reranker_used(db: Session, corpus, tmp_path) -> None:
    r = make_retriever(db, tmp_path, OverlapReranker())
    hits = r.search("tầm nhìn tối thiểu", k=2, at_date=date(2024, 1, 1))
    assert hits[0].chunk_id == corpus["TCVN 4054:2005"][1] and hits[0].rerank_score > 0
    assert hits[0].bm25_rank is not None and hits[0].dense_rank is None  # vector băm từ không được tính
    assert r.search("", k=2) is not None


def test_vectors_count_only_when_the_embedder_understands_meaning(db: Session, corpus, tmp_path) -> None:
    class Meaning(FakeEmbedder):
        semantic = True

    version = build_index(db, FakeEmbedder(), root=tmp_path)
    hits = Retriever(db, version, Meaning()).search("tầm nhìn tối thiểu", k=2, at_date=date(2024, 1, 1))
    assert hits[0].chunk_id == corpus["TCVN 4054:2005"][1] and hits[0].dense_rank is not None


def test_word_pairs_beat_the_same_syllables_apart() -> None:
    """"tĩnh không" là một từ; đoạn có "tĩnh" và "không" rời nhau nói chuyện khác."""
    from app.retrieval.hybrid import _BM25, _ranks, _words_and_pairs

    texts = ["xe không được đỗ khi mạng tĩnh tải", "tĩnh không dưới cầu là năm mét", "chiều rộng làn xe", "bán kính cong nằm", "độ dốc dọc"]
    scores = _BM25([_words_and_pairs(t) for t in texts]).get_scores(_words_and_pairs("tĩnh không"))
    assert scores[1] > scores[0] > 0 and _ranks(scores, 5, positive=True) == {1: 1, 0: 2}
    assert _words_and_pairs("") == ["_"]
    # Kho chỉ có một đoạn vẫn phải tìm được đoạn đó.
    assert _BM25([_words_and_pairs(texts[1])]).get_scores(_words_and_pairs("tĩnh không"))[0] > 0


def test_embedder_mismatch_rejected_and_empty_corpus(db: Session, tmp_path) -> None:
    version = build_index(db, FakeEmbedder(), root=tmp_path)
    assert version.n_chunks == 0 and Retriever(db, version, FakeEmbedder()).search("bất kỳ") == []

    class Other(FakeEmbedder):
        name = "other"

    with pytest.raises(ValueError):
        Retriever(db, version, Other())


def test_reindex_job(db: Session, corpus, settings) -> None:
    job = queue.enqueue(db, "reindex", {})
    db.commit()
    assert run_once(db, "w")
    db.refresh(job)
    assert job.status == "succeeded" and job.result["n_chunks"] == 6


def test_naming_the_document_finds_its_clauses(db: Session, corpus, tmp_path) -> None:
    from sqlalchemy import select

    source = db.scalar(select(SourceDocument).where(SourceDocument.doc_number == "10/2021/NĐ-CP"))
    query, at = "kiểm lâm", date(2024, 1, 1)
    assert make_retriever(db, tmp_path / "a").search(query, k=2, at_date=at) == []
    source.title = "Nghị định về kiểm lâm"
    db.commit()
    after = make_retriever(db, tmp_path / "b").search(query, k=2, at_date=at)
    assert {h.chunk_id for h in after} == set(corpus["10/2021/NĐ-CP"])


def _law(db: Session, number: str, clauses: list[tuple[str, str, str]]) -> list[int]:
    """Một văn bản gồm các (điều, khoản, chữ), trả về id từng đoạn."""
    stored = StoredFile(sha256=number, original_name=number, size=1, path="-")
    db.add(stored)
    db.flush()
    source = SourceDocument(stored_file_id=stored.id, dataset_version_id=corpus_version_id(db, stored.id), doc_type="law", doc_number=number)
    db.add(source)
    db.flush()
    chunks = [Chunk(source_document_id=source.id, seq=n, label=f"{article} {clause}", path=[number, "Chương I", article, clause],
                    kind="text", text=text, page_from=1, page_to=1, char_start=0, char_end=len(text))
              for n, (article, clause, text) in enumerate(clauses)]
    db.add_all(chunks)
    db.commit()
    return [c.id for c in chunks]


def test_clause_ranks_higher_when_its_article_covers_the_rest_of_the_question(db: Session, corpus, tmp_path) -> None:
    # Khoản của Điều 9 và Điều 5 có cùng các từ, Điều 5 còn có cặp từ liền nhau. Chỉ Điều 9 nói tới xử phạt và tạm giữ.
    ids = _law(db, "1/2026/QH16", [
        ("Điều 9", "Khoản 1", "Ô tô không được dùng vỉa để đỗ hè"),
        ("Điều 9", "Khoản 2", "Mức xử phạt do Chính phủ quy định chi tiết theo từng hành vi, từng khu vực và từng thời kỳ"),
        ("Điều 9", "Khoản 3", "Việc tạm giữ do người có thẩm quyền quyết định bằng văn bản, ghi rõ lý do và thời hạn"),
        ("Điều 5", "Khoản 1", "Vỉa hè không được dùng để đỗ ô tô"),
    ])
    search = make_retriever(db, tmp_path).search
    at = date(2026, 12, 1)
    assert search("đỗ ô tô trên vỉa hè", k=1, at_date=at)[0].chunk_id == ids[3]
    assert search("đỗ ô tô trên vỉa hè có bị xử phạt, tạm giữ không", k=1, at_date=at)[0].chunk_id == ids[0]


def test_clause_in_original_and_consolidated_law_takes_one_place(db: Session, corpus, tmp_path) -> None:
    text = "Bộ Xây dựng công bố tải trọng, khổ giới hạn của đường bộ và cập nhật hằng năm trên trang thông tin"
    clause = ("Điều 27", "Khoản 3", text)
    old = _law(db, "35/2024/QH15", [clause, ("Điều 28", "Khoản 1", "Xe quá tải trọng phải có giấy phép lưu hành")])
    new = _law(db, "49/VBHN-VPQH", [clause])
    amending, law = LegalDoc(key="118/2025/QH15", doc_type="law", status="in_force"), LegalDoc(key="35/2024/QH15", doc_type="law", status="in_force")
    merged = LegalDoc(key="49/VBHN-VPQH", doc_type="law", status="in_force")
    db.add_all([amending, law, merged])
    db.flush()
    db.add(Relation(from_doc_id=amending.id, relation="amends", to_doc_id=law.id, effective_date=date(2026, 7, 1)))
    db.commit()
    search = make_retriever(db, tmp_path).search

    def found(at: date, k: int = 5) -> list[int]:
        return [h.chunk_id for h in search("ai công bố tải trọng khổ giới hạn đường bộ", k=k, at_date=at)]

    # Sau ngày sửa đổi giữ bản hợp nhất, trước ngày đó giữ bản gốc. Khoản không có bản sao vẫn còn.
    assert new[0] in found(date(2026, 12, 1)) and old[0] not in found(date(2026, 12, 1))
    assert old[0] in found(date(2026, 1, 1)) and new[0] not in found(date(2026, 1, 1))
    assert found(date(2026, 12, 1), k=2) == [new[0], old[1]]


def test_new_law_waits_for_its_date_while_the_old_one_is_in_the_corpus(db: Session, corpus, tmp_path) -> None:
    old = _law(db, "133/VBHN-VPQH", [("Điều 85", "Khoản 1", "Thông báo thu hồi đất được gửi tới người sử dụng đất")])
    new = _law(db, "47/2026/QH16", [("Điều 38", "Khoản 4", "Thông báo thu hồi đất được gửi tới người sử dụng đất và có hiệu lực một năm")])
    alone = _law(db, "74/2026/TT-BXD", [("Điều 1", "Khoản 1", "Thông báo thu hồi đất làm bãi đỗ xe")])
    start = date(2027, 7, 1)
    docs = {k: LegalDoc(key=k, doc_type="law", status="unknown", effective_date=d) for k, d in (
        ("133/VBHN-VPQH", date(2026, 1, 1)), ("47/2026/QH16", start), ("74/2026/TT-BXD", start), ("01/2016/TT-BXD", date(2016, 5, 1)))}
    db.add_all(docs.values())
    db.flush()
    for a, b in (("47/2026/QH16", "133/VBHN-VPQH"), ("74/2026/TT-BXD", "01/2016/TT-BXD")):
        db.add(Relation(from_doc_id=docs[a].id, relation="replaces", to_doc_id=docs[b].id, effective_date=start))
    # Sửa đổi sắp tới không phải thay thế, nên không được nhắc như một văn bản mới.
    db.add(Relation(from_doc_id=docs["74/2026/TT-BXD"].id, relation="amends", to_doc_id=docs["133/VBHN-VPQH"].id, effective_date=date(2027, 6, 30)))
    db.commit()
    search = make_retriever(db, tmp_path).search

    def found(at: date) -> set[int]:
        return {h.chunk_id for h in search("thông báo thu hồi đất", at_date=at)} & {*old, *new, *alone}

    # Kho không có văn bản cũ của bãi đỗ xe, nên văn bản mới vẫn hiện (kèm cảnh báo chưa có hiệu lực).
    assert found(date(2027, 6, 30)) == {*old, *alone}
    assert found(start) == {*new, *alone}
    assert upcoming(db, "133/VBHN-VPQH", date(2027, 6, 29)) == (
        "Từ ngày 01/07/2027, 133/VBHN-VPQH được thay bằng 47/2026/QH16. Chọn ngày áp dụng từ ngày đó để tra văn bản mới.")
    assert upcoming(db, "133/VBHN-VPQH", start) is None and upcoming(db, "47/2026/QH16", start) is None


def test_same_clause_number_with_different_words_is_not_a_copy(db: Session, corpus, tmp_path) -> None:
    same = _law(db, "3/2026/QH16", [("Điều 1", "Khoản 1", "Rào chắn công trường cao hai mét"), ("Điều 2", "Khoản 1", "Rào chắn công trường cao hai mét"),
                                    ("Điều 2", "Khoản 1", "Rào chắn công trường cao hai mét")])
    other = _law(db, "4/2026/QH16", [("Điều 3", "Khoản 1", "Rào chắn công trường cao hai mét")])
    a = _law(db, "1/2026/QH16", [("Điều 9", "Khoản 2", "Dự án nhóm A có tổng mức đầu tư từ 1.600 tỷ đồng")])
    b = _law(db, "2/2026/QH16", [("Điều 9", "Khoản 2", "Dự án nhóm A phải lập báo cáo giám sát hằng quý gửi bộ")])
    hits = make_retriever(db, tmp_path).search("dự án nhóm A", k=5, at_date=date(2026, 12, 1))
    assert {a[0], b[0]} <= {h.chunk_id for h in hits}
    # Cùng chữ nhưng khác điều, dù cùng hay khác văn bản, thì đều phải hiện. Một văn bản trích lại chính mình cũng vậy.
    hits = make_retriever(db, tmp_path / "2").search("rào chắn công trường", k=5, at_date=date(2026, 12, 1))
    assert {*same, *other} <= {h.chunk_id for h in hits}
