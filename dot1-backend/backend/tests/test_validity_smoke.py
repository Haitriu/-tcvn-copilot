import io
from datetime import date
from pathlib import Path

import pytest
from app.validity.importer import import_docs_csv, import_relations_csv
from app.validity.models import Alias, LegalDoc, Relation
from app.validity.refs import extract_refs, normalize_ref
from app.validity.service import check_text, resolve, worst
from sqlalchemy.orm import Session

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        ("TCVN 4054:2005", "TCVN 4054:2005"),
        ("TCVN4054-2005", "TCVN 4054:2005"),
        ("tcvn 4054 : 2005", "TCVN 4054:2005"),
        ("QCVN 41:2019/BGTVT", "QCVN 41:2019/BGTVT"),
        ("QCVN41:2019/BGTVT", "QCVN 41:2019/BGTVT"),
        ("Nghị định 10/2021/NĐ-CP", "10/2021/NĐ-CP"),
        ("NĐ 10/2021/NĐ-CP", "10/2021/NĐ-CP"),
        ("nghị định số 10/2021/ND-CP", "10/2021/NĐ-CP"),
        ("Thông tư 11/2021/TT-BXD", "11/2021/TT-BXD"),
        ("TT 11/2021/TT-BXD", "11/2021/TT-BXD"),
        ("Luật số 50/2014/QH13", "50/2014/QH13"),
        ("TCVN 4054", "TCVN 4054"),
    ],
)
def test_normalize_variants(raw: str, key: str) -> None:
    assert normalize_ref(raw) == key


def test_extract_no_false_positive_and_dedupe() -> None:
    assert extract_refs("Mặt đường rộng 4054 m, dày 3.5 m, năm 2005 và 10/2021 tháng") == []
    mentions = extract_refs("Theo TCVN 4054:2005 và Nghị định 10/2021/NĐ-CP; không như TCVN 4054")
    assert [m.key for m in mentions] == ["TCVN 4054:2005", "10/2021/NĐ-CP", "TCVN 4054"]
    assert [m.ambiguous for m in mentions] == [False, False, True]


def _doc(db: Session, key: str, **kw: object) -> LegalDoc:
    doc = LegalDoc(key=key, doc_type="KHAC", **kw)
    db.add(doc)
    db.flush()
    return doc


def _rel(db: Session, a: LegalDoc, kind: str, b: LegalDoc, eff: date | None = None) -> None:
    db.add(Relation(from_doc_id=a.id, relation=kind, to_doc_id=b.id, effective_date=eff))
    db.flush()


def test_replacement_chain_two_steps(db: Session) -> None:
    a = _doc(db, "TCVN 1:1990", status="in_force", effective_date=date(1990, 1, 1))
    b = _doc(db, "TCVN 1:2000", status="in_force", effective_date=date(2000, 1, 1))
    c = _doc(db, "TCVN 1:2010", status="in_force", effective_date=date(2010, 1, 1))
    _rel(db, b, "replaces", a, date(2000, 1, 1))
    _rel(db, c, "replaces", b, date(2010, 1, 1))
    res = resolve(db, "TCVN 1:1990", date(2020, 1, 1))
    assert res.severity == "error" and res.replaced_by_chain == ["TCVN 1:2000", "TCVN 1:2010"]
    assert res.current_doc_key == "TCVN 1:2010"
    # Tại 2005 chỉ mới bị thay bởi bản 2000.
    assert resolve(db, "TCVN 1:1990", date(2005, 1, 1)).current_doc_key == "TCVN 1:2000"
    # Trước khi bản mới có hiệu lực, bản cũ còn ok.
    assert resolve(db, "TCVN 1:1990", date(1995, 1, 1)).severity == "ok"
    assert resolve(db, "TCVN 1:2010", date(2020, 1, 1)).severity == "ok"


def test_future_relation_not_counted_and_cycle_terminates(db: Session) -> None:
    a = _doc(db, "10/2000/NĐ-CP", status="in_force", effective_date=date(2000, 1, 1))
    b = _doc(db, "11/2001/NĐ-CP", status="in_force", effective_date=date(2001, 1, 1))
    _rel(db, b, "replaces", a, date(2030, 1, 1))
    assert resolve(db, "10/2000/NĐ-CP", date(2025, 1, 1)).severity == "ok"
    _rel(db, a, "replaces", b, date(2001, 1, 1))  # vòng a↔b
    res = resolve(db, "10/2000/NĐ-CP", date(2040, 1, 1))
    assert res.severity == "error" and len(res.replaced_by_chain) <= 2


def test_not_found_amended_not_yet_effective(db: Session) -> None:
    assert resolve(db, "TCVN 999:2001", date(2025, 1, 1)).severity == "warning"
    law = _doc(db, "50/2014/QH13", status="in_force", effective_date=date(2015, 1, 1))
    amend = _doc(db, "62/2020/QH14", status="in_force", effective_date=date(2020, 7, 1))
    _rel(db, amend, "amends", law, date(2020, 7, 1))
    res = resolve(db, "50/2014/QH13", date(2024, 1, 1))
    assert res.severity == "warning" and res.amended_by == ["62/2020/QH14"]
    assert resolve(db, "50/2014/QH13", date(2018, 1, 1)).severity == "ok"
    future = _doc(db, "99/2090/NĐ-CP", status="not_yet_effective", effective_date=date(2090, 1, 1))
    assert resolve(db, future.key, date(2025, 1, 1)).status_at_date == "not_yet_effective"


def test_ambiguous_tcvn_picks_version_in_force(db: Session) -> None:
    old = _doc(db, "TCVN 4054:1998", status="in_force", effective_date=date(1998, 1, 1))
    new = _doc(db, "TCVN 4054:2005", status="in_force", effective_date=date(2005, 1, 1))
    _rel(db, new, "replaces", old, date(2005, 1, 1))
    res = check_text(db, "Thiết kế theo TCVN 4054.", date(2025, 1, 1))[0]
    assert res.doc is not None and res.doc.key == "TCVN 4054:2005"
    assert res.severity == "warning" and "không ghi năm" in res.message


def test_alias_and_check_text(db: Session) -> None:
    law = _doc(db, "50/2014/QH13", status="in_force", effective_date=date(2015, 1, 1))
    db.add(Alias(alias="luật xây dựng 2014", doc_id=law.id))
    db.flush()
    results = check_text(db, "Căn cứ Luật Xây dựng 2014 và Luật số 50/2014/QH13", date(2025, 1, 1))
    assert len(results) == 2 and all(r.found for r in results)
    assert worst(results) == "ok"


def test_import_with_bad_lines(db: Session) -> None:
    docs = (
        "key,doc_type,title,issuer,issued_date,effective_date,expired_date,status,source_url,aliases,note\n"
        "TCVN 4054:2005,TCVN,Đường ô tô,,,01/01/2006,,in_force,,,\n"
        "TCVN 9:2000,TCVN,x,,,not-a-date,,in_force,,,\n"
        "TCVN 8:2000,TCVN,x,,,,,bogus,,,\n"
        "50/2014/QH13,LUAT,Luật XD,,,2015-01-01,,in_force,,Luật Xây dựng 2014,\n"
    )
    report = import_docs_csv(db, io.BytesIO(docs.encode()))
    assert report.created == 2 and [e[0] for e in report.errors] == [3, 4]
    assert db.query(LegalDoc).count() == 2 and db.query(Alias).count() == 1
    assert import_docs_csv(db, io.StringIO(docs)).updated == 2

    rels = (
        "from_doc,relation,to_doc,effective_date,note\n"
        "TCVN 4054:2005,thay_the,TCVN 4054:1998,2006-01-01,\n"
        "A,loan,B,,\n"
        "TCVN 4054:2005,replaces,TCVN 4054:2005,,\n"
    )
    r = import_relations_csv(db, io.StringIO(rels))
    assert r.created == 1 and [e[0] for e in r.errors] == [3, 4]
    assert db.query(LegalDoc).filter_by(key="TCVN 4054:1998").one().status == "unknown"


def test_sample_csvs_import_cleanly(db: Session) -> None:
    assert import_docs_csv(db, (SAMPLES / "legal_docs.csv").open("rb")).errors == []
    assert import_relations_csv(db, (SAMPLES / "legal_relations.csv").open("rb")).errors == []
