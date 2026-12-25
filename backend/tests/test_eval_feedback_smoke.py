import json
from datetime import date

import pytest
from app.documents.models import StoredFile
from app.eval.runner import GoldenCase, _matches, challenge, evaluate_retriever, load_golden
from app.feedback.learned import LearnedReranker, training_pairs
from app.feedback.models import Feedback
from app.ingest.models import Chunk, SourceDocument
from app.jobs import queue
from app.jobs.worker import run_once
from app.retrieval.embed import FakeEmbedder
from app.retrieval.hybrid import Retriever
from app.retrieval.index import active_index, build_index, promote_index
from app.retrieval.rerank import OverlapReranker
from sqlalchemy.orm import Session

from .conftest import corpus_version_id

TEXTS = {
    ("TCVN 1:2000", "Mục 1"): "Bề rộng một làn xe tối thiểu bằng 3,5 m đối với đường cấp III",
    ("TCVN 1:2000", "Mục 2"): "Tầm nhìn tối thiểu phải bảo đảm an toàn giao thông ở mọi vị trí",
    ("TCVN 1:2000", "Mục 3"): "Độ dốc dọc lớn nhất của đường cấp IV vùng núi không vượt quá 9 phần trăm",
    ("10/2021/NĐ-CP", "Điều 1"): "Chi phí đầu tư xây dựng bao gồm chi phí bồi thường và quản lý dự án",
    ("10/2021/NĐ-CP", "Điều 2"): "Dự toán xây dựng được xác định theo định mức và giá xây dựng công trình",
}


@pytest.fixture
def corpus(db: Session) -> dict[tuple[str, str], int]:
    ids, sources = {}, {}
    for (number, label), text in TEXTS.items():
        if number not in sources:
            f = StoredFile(sha256=number, original_name=number, size=1, path="-")
            db.add(f)
            db.flush()
            s = SourceDocument(stored_file_id=f.id, dataset_version_id=corpus_version_id(db, f.id), doc_type="TCVN", doc_number=number)
            db.add(s)
            db.flush()
            sources[number] = s.id
        c = Chunk(source_document_id=sources[number], seq=len(ids), label=label, path=[number], kind="text", text=text,
                  page_from=1, page_to=1, char_start=0, char_end=len(text))
        db.add(c)
        db.flush()
        ids[(number, label)] = c.id
    db.commit()
    return ids


CASES = [
    GoldenCase("bề rộng làn xe tối thiểu cấp III", (("TCVN 1:2000", "Mục 1"),), date(2024, 1, 1)),
    GoldenCase("tầm nhìn an toàn giao thông", (("TCVN 1:2000", "Mục 2"),), date(2024, 1, 1)),
    GoldenCase("dự toán xây dựng theo định mức", (("10/2021/NĐ-CP", "Điều 2"),), date(2024, 1, 1)),
    GoldenCase("hoàn toàn không liên quan xyz", (("TCVN 1:2000", "Mục 3"),), date(2024, 1, 1)),
]


def test_load_golden_valid_and_invalid() -> None:
    good = json.dumps({"question": "Q?", "expected": [{"doc_number": "TCVN 1:2000", "label": "Mục 1"}],
                       "at_date": "2024-01-01", "facts": ["3,5 m"]})
    cases = load_golden(good + "\n\n")
    assert cases[0].expected == (("TCVN 1:2000", "Mục 1"),) and cases[0].at_date == date(2024, 1, 1)
    for bad in ('{"question": "Q"}', "không json", '{"question": " ", "expected": []}'):
        with pytest.raises(ValueError, match="dòng 1"):
            load_golden(bad)


def test_metrics_hit_and_mrr(db: Session, corpus, tmp_path) -> None:
    emb = FakeEmbedder()
    r = Retriever(db, build_index(db, emb, root=tmp_path), emb)
    cases = [*CASES[:3], GoldenCase("qwerty xyz", (("TCVN 1:2000", "Mục 3"),), date(2024, 1, 1))]
    m = evaluate_retriever(db, r, cases, k=1)
    assert m["hit@1"] == pytest.approx(0.75) and m["mrr"] == pytest.approx(0.75)  # ca cuối không trùng từ nào
    assert evaluate_retriever(db, r, [], k=1) == {"hit@1": 0.0, "mrr": 0.0}


def test_split_or_merged_clauses_count_as_the_same_clause() -> None:
    case = GoldenCase("?", (("1/2026", "Điều 4 Khoản 2"),))
    for label in ("Điều 4 Khoản 2", "Điều 4 Khoản 2 (phần 1/2)", "Điều 4 Khoản 1 – Điều 4 Khoản 2"):
        assert _matches(("1/2026", label), case), label
    assert not _matches(("1/2026", "Điều 4 Khoản 20"), case) and not _matches(("2/2026", "Điều 4 Khoản 2"), case)


class AntiReranker:
    def score(self, query: str, passages: list[str]) -> list[float]:
        return [-1000.0 * s for s in OverlapReranker().score(query, passages)]


def test_champion_challenger_gate(db: Session, corpus, tmp_path) -> None:
    emb = FakeEmbedder()
    first = build_index(db, emb, root=tmp_path)
    would_promote, _, old = challenge(db, first, emb, CASES, k=3)
    assert would_promote and old is None and active_index(db) is None
    promote_index(db, first.id)

    worse = build_index(db, emb, root=tmp_path)
    would_promote, new, old = challenge(db, worse, emb, CASES, k=1, reranker=AntiReranker())
    assert not would_promote and new.metrics["hit@1"] < old.metrics["hit@1"] and active_index(db).id == first.id

    better = build_index(db, emb, root=tmp_path)
    would_promote, new, old = challenge(db, better, emb, CASES, k=3, reranker=OverlapReranker())
    assert would_promote and active_index(db).id == first.id and new.metrics["hit@3"] >= old.metrics["hit@3"]


def test_eval_job_reports_would_promote(db: Session, corpus, tmp_path) -> None:
    golden = tmp_path / "golden.jsonl"
    golden.write_text("\n".join(json.dumps({"question": c.question, "expected": [
        {"doc_number": d, "label": label} for d, label in c.expected], "at_date": "2024-01-01"}) for c in CASES))
    version = build_index(db, FakeEmbedder(), root=tmp_path)
    job = queue.enqueue(db, "eval_index", {"index_version_id": version.id, "golden_path": str(golden), "k": 3})
    db.commit()
    assert run_once(db, "w")
    db.refresh(job)
    assert job.status == "succeeded", job.error
    assert job.result["would_promote"] and job.result["metrics"]["hit@3"] == pytest.approx(1.0)


def test_learned_reranker_trains_from_feedback_and_improves_ranking(db: Session, corpus) -> None:
    pos, neg = corpus[("TCVN 1:2000", "Mục 1")], corpus[("10/2021/NĐ-CP", "Điều 1")]
    queries = ["bề rộng làn xe", "làn xe tối thiểu", "rộng làn xe cấp III", "bề rộng một làn", "làn xe đường cấp III"]
    for q in queries:
        db.add_all([Feedback(kind="retrieval", query=q, chunk_id=pos, label="positive"),
                    Feedback(kind="retrieval", query=q, chunk_id=neg, label="negative")])
    db.commit()
    pairs = training_pairs(db)
    assert len(pairs) == 10 and {p[2] for p in pairs} == {0, 1}
    rr = LearnedReranker().fit(pairs)
    scores = rr.score("bề rộng làn xe tối thiểu", [TEXTS[("TCVN 1:2000", "Mục 1")], TEXTS[("10/2021/NĐ-CP", "Điều 1")]])
    assert scores[0] > scores[1] and rr.trained_on == 10
    assert LearnedReranker().score("q", ["a", "b"]) == [0.0, 0.0]  # chưa train ⇒ trung tính
    with pytest.raises(ValueError):
        LearnedReranker().fit([("q", "t", 1)])


def test_learned_reranker_save_load(tmp_path) -> None:
    rr = LearnedReranker().fit([("làn xe", "làn xe rộng 3,5 m", 1), ("làn xe", "chi phí quản lý dự án", 0)] * 3)
    rr.save(str(tmp_path / "rr.joblib"))
    loaded = LearnedReranker.load(str(tmp_path / "rr.joblib"))
    assert loaded.score("làn xe", ["làn xe rộng"]) == rr.score("làn xe", ["làn xe rộng"])
