"""Danh mục hồ sơ pháp lý: lọc theo khai báo, lưu đánh dấu, không bao giờ kết luận hợp pháp."""

from collections.abc import Iterator
from datetime import date, timedelta
from io import BytesIO

import pytest
from app.api.main import create_app
from app.core.config import Settings
from app.core.db import utcnow
from app.drawing.dossier import Catalog, Saved, build, catalog, need
from app.drawing.samples import DEFAULT_DIR
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pydantic import ValidationError
from sqlalchemy.orm import Session

from tests.conftest import login_headers, make_user
from tests.test_drawing_legal import PROJECT, ROOT

AT = date(2026, 12, 23)
PUBLIC = {"invest": "cong", "report": "nckt", "major": "co", "permit": "e", "live_road": "co", "minor_road": "khong",
          "env_impact": "khong", "waste": "nho", "fire": "khong", "land": "khong"}
SMALL = {"invest": "kinh_doanh", "report": "ktkt", "major": "khong", "permit": "khong", "live_road": "khong", "minor_road": "co",
         "env_impact": "khong", "waste": "nho", "fire": "khong", "land": "khong"}
ALWAYS = {"khao-sat", "quy-hoach", "tham-dinh-du-an", "quyet-dinh", "chung-chi", "mat-bang", "ban-ve-thi-cong",
          "hop-dong", "nghiem-thu", "hoan-cong", "ban-giao", "thong-bao", "chi-dan-ky-thuat", "ho-so-hoan-thanh"}
ENVIRONMENT = {"giay-phep-moi-truong", "dang-ky-moi-truong"}
LAND = {"ke-hoach-thu-hoi-dat", "thong-bao-thu-hoi-dat", "phuong-an-boi-thuong", "quyet-dinh-thu-hoi-dat"}
RESETTLE = {"bo-tri-tai-dinh-cu"}
BIDDING = {"ke-hoach-nha-thau", "ket-qua-nha-thau"}
PPP = {"ket-qua-nha-dau-tu", "hop-dong-ppp", "quy-dinh-nha-thau-ppp"}
PPP_POLICY = {"chu-truong-ppp"}
PUBLIC_POLICY = {"chu-truong-cong", "ke-hoach-von-cong"}
NOT_DECLARED = ENVIRONMENT | {"danh-gia-moi-truong", "phong-chay", "nghiem-thu-phong-chay"} | LAND | RESETTLE


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    make_user(db, "ky-su", "contributor")
    make_user(db, "nguoi-xem", "viewer")
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def _needs(answers: dict[str, str]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {"required": set(), "check": set(), "not_applicable": set()}
    for item in catalog().items:
        out[need(item, answers, AT)].add(item.id)
    return out


def test_public_project_with_appraised_feasibility_study() -> None:
    needs = _needs(PUBLIC)
    assert needs["required"] == ALWAYS | BIDDING | {
        "bcnckt", "tham-tra-thiet-ke", "an-toan-giao-thong", "tham-dinh-chuyen-mon", "thiet-ke-sau",
        "ho-so-kem-thong-bao", "kiem-tra-nghiem-thu", "ho-so-trinh-tham-dinh", "giay-to-dat", "ban-ve-giay-phep"}
    # Điều 32 khoản 3 miễn giấy phép thi công cho nhiều dự án, nên không khẳng định là bắt buộc.
    assert needs["check"] == PUBLIC_POLICY | {"giay-phep-thi-cong", "bim"}
    assert needs["not_applicable"] == NOT_DECLARED | PPP | PPP_POLICY | {"bcktkt", "giay-phep"}


def test_small_private_project_needs_a_permit_but_no_agency_appraisal() -> None:
    needs = _needs(SMALL)
    assert needs["required"] == ALWAYS | {"bcktkt", "giay-phep", "giay-to-dat", "ban-ve-giay-phep"}
    assert needs["check"] == set()
    assert needs["not_applicable"] >= NOT_DECLARED | BIDDING | PPP | PPP_POLICY | PUBLIC_POLICY


@pytest.mark.parametrize(("changes", "expected"), [
    ({}, "required"),
    ({"invest": "ppp", "major": "khong"}, "required"),
    ({"invest": "kinh_doanh"}, "required"),
    ({"invest": "kinh_doanh", "major": "khong"}, "check"),  # Quốc hội, Thủ tướng chấp thuận chủ trương thì vẫn phải thẩm định
    ({"invest": "kinh_doanh", "major": "unknown"}, "check"),
    ({"invest": "unknown", "major": "khong"}, "check"),
    ({"report": "ktkt"}, "not_applicable"),
])
def test_agency_appraisal_follows_article_27(changes: dict[str, str], expected: str) -> None:
    item = next(i for i in catalog().items if i.id == "tham-dinh-chuyen-mon")
    assert need(item, PUBLIC | changes, AT) == expected


@pytest.mark.parametrize(("answer", "now", "after"), [
    ("dat50", "required", "required"),
    ("nhay_cam", "required", "required"),
    # Luật 46/2026/QH16 bỏ hai trường hợp này khỏi khoản 1 Điều 30 từ 01/3/2027.
    ("tai_dinh_cu", "required", "check"),
    ("chu_truong", "required", "check"),
    ("khac", "check", "check"),
    ("unknown", "check", "check"),
    ("khong", "not_applicable", "not_applicable"),
])
def test_environmental_impact_assessment_follows_the_date(answer: str, now: str, after: str) -> None:
    def item(at: date):
        saved = Saved(version="1", answers=PUBLIC | {"env_impact": answer}, marks={}, updated_at=utcnow(), updated_by="a")
        return next(i for i in build(saved, at).items if i.id == "danh-gia-moi-truong")

    assert (item(date(2027, 2, 28)).need, item(date(2027, 3, 1)).need) == (now, after)
    old, new = ({c.doc for c in item(at).cites} for at in (date(2027, 2, 28), date(2027, 3, 1)))
    assert "72/2020/QH14" in old and "181/2026/VBHN-LQ-VPQH" not in old
    assert "181/2026/VBHN-LQ-VPQH" in new and "72/2020/QH14" not in new


@pytest.mark.parametrize(("waste", "impact", "at", "permit", "registration"), [
    ("lon", "khong", date(2027, 2, 28), "required", "not_applicable"),
    ("lon", "dat50", date(2027, 3, 1), "required", "not_applicable"),
    ("vua", "khong", date(2027, 2, 28), "not_applicable", "required"),
    ("vua", "khong", date(2027, 3, 1), "not_applicable", "required"),
    # Luật 46/2026/QH16: dự án phải đánh giá tác động môi trường không còn phải đăng ký từ 01/3/2027.
    ("vua", "dat50", date(2027, 2, 28), "not_applicable", "required"),
    ("vua", "dat50", date(2027, 3, 1), "not_applicable", "not_applicable"),
    ("vua", "tai_dinh_cu", date(2027, 3, 1), "not_applicable", "check"),
    ("nho", "dat50", AT, "not_applicable", "not_applicable"),
    ("unknown", "khong", AT, "check", "check"),
    ("unknown", "nhay_cam", date(2027, 3, 1), "check", "not_applicable"),
])
def test_environmental_permit_and_registration(waste: str, impact: str, at: date, permit: str, registration: str) -> None:
    saved = Saved(version="1", answers=PUBLIC | {"waste": waste, "env_impact": impact}, marks={}, updated_at=utcnow(), updated_by="a")
    items = {i.id: i for i in build(saved, at).items}
    assert [items[k].need for k in ("giay-phep-moi-truong", "dang-ky-moi-truong")] == [permit, registration]
    for key in ENVIRONMENT:
        docs = {c.doc for c in items[key].cites}
        assert ("181/2026/VBHN-LQ-VPQH" in docs) == (at >= date(2027, 3, 1))
        assert ("72/2020/QH14" in docs) == (at < date(2027, 3, 1))
        assert "49/VBHN-BNNMT" in docs  # ngưỡng nước thải, khí thải nằm ở nghị định


@pytest.mark.parametrize(("answer", "expected"), [
    ("ham", "required"), ("nha", "required"), ("khac", "required"), ("unknown", "check"), ("khong", "not_applicable")])
def test_fire_safety_items_follow_appendix_three(answer: str, expected: str) -> None:
    items = [i for i in catalog().items if i.id in {"phong-chay", "nghiem-thu-phong-chay"}]
    assert [need(i, PUBLIC | {"fire": answer}, AT) for i in items] == [expected, expected]


@pytest.mark.parametrize(("answer", "at", "land", "resettle"), [
    ("co", date(2027, 6, 30), "required", "not_applicable"),
    ("tdc", date(2027, 6, 30), "required", "required"),
    ("unknown", date(2027, 6, 30), "check", "check"),
    ("khong", date(2027, 6, 30), "not_applicable", "not_applicable"),
    ("co", date(2027, 7, 1), "required", "not_applicable"),
    ("tdc", date(2027, 7, 1), "required", "required"),
    ("unknown", date(2027, 7, 1), "check", "check"),
    ("khong", date(2027, 7, 1), "not_applicable", "not_applicable"),
])
def test_land_recovery_steps_follow_the_answer_and_the_date(answer: str, at: date, land: str, resettle: str) -> None:
    got = {i.id: need(i, PUBLIC | {"land": answer}, at) for i in catalog().items if i.id in LAND | RESETTLE}
    assert got == dict.fromkeys(LAND, land) | dict.fromkeys(RESETTLE, resettle)


def test_outdated_notice_periods_are_not_quoted_as_the_rule() -> None:
    # Nghị quyết 254/2025/QH15 đặt thời hạn báo trước khác với khoản 1 Điều 85 Luật Đất đai.
    notice = next(i for i in catalog().items if i.id == "thong-bao-thu-hoi-dat")
    assert not any(f"{days} ngày" in c.quote for c in notice.cites for days in (60, 90, 120, 180))
    assert notice.note is not None and "254/2025/QH15" in notice.note


@pytest.mark.parametrize(("ids", "last_day", "old", "new"), [
    # Khoản 1 Điều 109 Luật Đất đai 47/2026/QH16.
    (LAND | RESETTLE, date(2027, 6, 30), {"133/VBHN-VPQH", "46/VBHN-BNNMT", "49/2026/NĐ-CP, Phụ lục"}, "47/2026/QH16"),
    # Khoản 1 Điều 58 Luật Đấu thầu 60/2026/QH16.
    (BIDDING, date(2027, 2, 28), {"74/VBHN-VPQH"}, "60/2026/QH16"),
])
def test_replaced_law_is_quoted_only_until_its_last_day(ids: set[str], last_day: date, old: set[str], new: str) -> None:
    def docs(at: date) -> dict[str, set[str]]:
        return {i.id: {c.doc for c in i.cites} for i in build(None, at).items if i.id in ids}

    before, after = docs(last_day), docs(last_day + timedelta(days=1))
    assert set(before) == set(after) == ids
    assert all(d and d <= old for d in before.values()), before
    assert all(d == {new} for d in after.values()), after


@pytest.mark.parametrize(("doc", "first_day"), [
    ("47/2026/QH16", date(2027, 7, 1)), ("60/2026/QH16", date(2027, 3, 1)), ("42/2026/QH16", date(2027, 3, 1))])
def test_every_quote_of_a_new_law_starts_on_its_first_day(doc: str, first_day: date) -> None:
    starts = [c.since for i in catalog().items for c in i.cites if c.doc == doc]
    assert starts and set(starts) == {first_day}


def test_fire_acceptance_no_longer_needs_agency_consent_from_march_2027() -> None:
    def quotes(at: date) -> dict[str, str]:
        item = next(i for i in build(None, at).items if i.id == "nghiem-thu-phong-chay")
        return {f"{c.doc} {c.at}": c.quote for c in item.cites}

    before, after = quotes(date(2027, 2, 28)), quotes(date(2027, 3, 1))
    assert any("chấp thuận kết quả nghiệm thu" in q for q in before.values()) and not any(k.startswith("42/") for k in before)
    assert not any("chấp thuận" in q for q in after.values()) and sum(k.startswith("42/") for k in after) == 2


@pytest.mark.parametrize(("invest", "at", "bidding", "ppp", "policy"), [
    ("cong", AT, "required", "not_applicable", "not_applicable"),
    ("cong", date(2027, 2, 28), "required", "not_applicable", "not_applicable"),
    ("cong", date(2027, 3, 1), "required", "not_applicable", "not_applicable"),
    ("ppp", AT, "not_applicable", "required", "check"),  # khoản 3 đến khoản 5 Điều 11 miễn chủ trương cho một số dự án
    ("kinh_doanh", AT, "not_applicable", "not_applicable", "not_applicable"),
    ("unknown", AT, "check", "check", "check"),
    ("unknown", date(2027, 3, 1), "check", "check", "check"),
])
def test_bidding_and_ppp_steps_follow_the_funding(invest: str, at: date, bidding: str, ppp: str, policy: str) -> None:
    got = {i.id: need(i, PUBLIC | {"invest": invest}, at) for i in catalog().items if i.id in BIDDING | PPP | PPP_POLICY}
    assert got == dict.fromkeys(BIDDING, bidding) | dict.fromkeys(PPP, ppp) | dict.fromkeys(PPP_POLICY, policy)


@pytest.mark.parametrize(("invest", "expected"), [
    ("cong", "check"),  # khoản 6 Điều 19 miễn cho một số dự án; chi thường xuyên không theo Luật Đầu tư công
    ("unknown", "check"),
    ("ppp", "not_applicable"),
    ("kinh_doanh", "not_applicable"),
])
def test_public_investment_policy_is_never_asserted(invest: str, expected: str) -> None:
    got = {i.id: need(i, PUBLIC | {"invest": invest}, AT) for i in catalog().items if i.id in PUBLIC_POLICY}
    assert got == dict.fromkeys(PUBLIC_POLICY, expected)


def test_nothing_is_dropped_when_nothing_is_declared() -> None:
    dossier = build(None, AT)
    assert all(i.need != "not_applicable" for i in dossier.items)
    assert "không phải kết luận hồ sơ hợp pháp" in dossier.message and any("chưa có luật sư" in w for w in dossier.warnings)


def test_quotes_follow_the_amendment_date() -> None:
    def docs(at: date) -> list[str]:
        return [c.doc for c in next(i for i in build(None, at).items if i.id == "chung-chi").cites]

    assert docs(date(2027, 2, 28)) == ["135/2025/QH15"]
    assert docs(date(2027, 3, 1)) == ["146/2026/VBHN-LQ-VPQH"]
    assert all(i.cites for at in (AT, date(2027, 3, 1)) for i in build(None, at).items)
    assert any("Không dùng danh mục này" in w for w in build(None, date(2026, 6, 30)).warnings)
    assert not any("Không dùng danh mục này" in w for w in build(None, date(2026, 7, 1)).warnings)


def test_catalog_rejects_unknown_answers_and_sources() -> None:
    raw = catalog().model_dump(by_alias=True)
    next(i for i in raw["items"] if i["id"] == "bcnckt")["when"][0]["report"]["need"] = ["khong-co"]
    with pytest.raises(ValidationError, match="câu trả lời lạ"):
        Catalog.model_validate(raw)
    raw = catalog().model_dump(by_alias=True)
    raw["items"][0]["cites"][0]["doc"] = "1/2000/QH1"
    with pytest.raises(ValidationError, match="chưa khai nguồn"):
        Catalog.model_validate(raw)


def test_save_reload_conflict_and_reports(client: TestClient) -> None:
    headers = login_headers(client, "ky-su")
    key = client.post(ROOT, headers=headers, json=PROJECT).json()["id"]
    url = f"{ROOT}/{key}/legal-dossier"
    assert client.get(url).status_code == 401
    assert client.get(url, headers=headers).json()["version"] is None

    body = {"answers": PUBLIC, "marks": {"khao-sat": {"state": "have", "note": " =1+1 <b>số 12</b> "}, "bcktkt": {"state": "missing"}}}
    saved = client.put(url, headers=headers, json=body)
    assert saved.status_code == 200 and saved.json()["updated_by"] == "ky-su"
    again = client.get(url, headers=headers).json()
    mark = next(i for i in again["items"] if i["id"] == "khao-sat")
    assert (mark["state"], mark["user_note"]) == ("have", "=1+1 <b>số 12</b>")
    # Mục không áp dụng vẫn giữ đánh dấu nhưng không được đếm.
    assert "1 đã có, 0 chưa có" in again["message"]

    assert client.put(url, headers=headers, json=body).status_code == 409
    body["based_on"] = again["version"]
    assert client.put(url, headers=headers, json=body | {"answers": {"invest": "la"}}).status_code == 422
    assert client.put(url, headers=headers, json=body | {"marks": {"la": {"state": "have"}}}).status_code == 422
    assert client.put(url, headers=headers, json=body).status_code == 200

    viewer = login_headers(client, "nguoi-xem")
    assert client.get(url, headers=viewer).status_code == 200
    assert client.put(url, headers=viewer, json=body).status_code == 403
    missing = f"{ROOT}/{'0' * 32}/legal-dossier"
    assert client.get(missing, headers=headers).status_code == 404
    assert client.put(missing, headers=headers, json=body).status_code == 404

    data = (DEFAULT_DIR / "tuyen_mau.xml").read_bytes()
    client.post(f"{ROOT}/{key}/files", headers=headers, files={"file": ("tuyen_mau.xml", data)}).raise_for_status()
    client.post(f"{ROOT}/{key}/process", headers=headers).raise_for_status()
    page = client.get(f"{ROOT}/{key}/report.html", headers=headers).text
    assert "Danh mục hồ sơ pháp lý" in page and "&lt;b&gt;số 12" in page and "<b>số 12" not in page
    book = load_workbook(BytesIO(client.get(f"{ROOT}/{key}/report.xlsx", headers=headers).content))
    note = next(r[4] for r in book["Danh mục hồ sơ"].iter_rows() if r[4].value and "số 12" in r[4].value)
    assert note.data_type == "s"
