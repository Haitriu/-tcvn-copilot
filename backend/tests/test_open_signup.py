"""Mở cho người ngoài: tự đăng ký, chỉ thấy dữ liệu của mình, AI có hạn mức."""

import json
import re
import time
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import anthropic
import docx
import jwt
import pytest
from app.api.main import create_app
from app.auth.models import User
from app.auth.signup import get_google_key
from app.core.config import Settings, get_settings
from app.jobs.worker import run_once
from app.llm.base import FakeLLM, LLMError, LLMResult, LLMUnavailable, get_provider
from app.llm.claude import ClaudeProvider
from app.llm.usage import AiUsage, MeteredProvider, cost_usd, spent
from app.review.models import ReviewRun
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .conftest import login_headers, make_user

PASSWORD = "mat-khau-dai-123"
CLIENT_ID = "thu.apps.googleusercontent.com"
PROJECT = {"name": "Cầu vượt thử", "crs": "EPSG:5897", "design_speed_kmh": 100, "terrain": "dong_bang"}
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def opened(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("OPEN_SIGNUP", "1")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture
def client(opened: Settings, db: Session) -> Iterator[TestClient]:
    app = create_app(opened)
    app.dependency_overrides[get_google_key] = lambda: lambda _token: KEY.public_key()
    make_user(db, "admin", "admin")
    with TestClient(app) as c:
        yield c


def join(client: TestClient, name: str) -> dict[str, str]:
    response = client.post("/auth/signup", json={"username": name, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def google_token(key: rsa.RSAPrivateKey = KEY, **changes: object) -> str:
    claims = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": "g-1", "email": "ky.su@vidu.vn",
              "email_verified": True, "exp": int(time.time()) + 600} | changes
    return jwt.encode(claims, key, algorithm="RS256")


# --- Đăng ký ---------------------------------------------------------------------------------------
def test_signup_is_closed_by_default(settings: Settings, db: Session) -> None:
    with TestClient(create_app(settings)) as c:
        assert c.get("/auth/options").json() == {"signup": False, "google_client_id": None}
        assert c.post("/auth/signup", json={"username": "nguoimoi", "password": PASSWORD}).status_code == 403
        assert c.post("/auth/google", json={"credential": google_token()}).status_code == 403


def test_signup_logs_in_at_once_without_admin_rights(client: TestClient) -> None:
    headers = join(client, "ky.su-1")
    me = client.get("/auth/me", headers=headers).json()
    assert (me["username"], me["role"]) == ("ky.su-1", "contributor")
    assert client.get("/admin/users", headers=headers).status_code == 403
    login_headers(client, "ky.su-1", PASSWORD)


@pytest.mark.parametrize(("name", "password", "status"), [
    ("ab", PASSWORD, 422), ("Admin", PASSWORD, 422), ("a@vidu.vn", PASSWORD, 422), ("đăng ký x", PASSWORD, 422),
    ("hople", "ngan", 422), ("admin", PASSWORD, 409), ("quantri", PASSWORD, 409)])
def test_signup_rejects(client: TestClient, name: str, password: str, status: int) -> None:
    assert client.post("/auth/signup", json={"username": name, "password": password}).status_code == status


def test_signup_cannot_mimic_an_existing_name_with_other_case(client: TestClient, db: Session) -> None:
    make_user(db, "GiamDoc", "admin")
    assert client.post("/auth/signup", json={"username": "giamdoc", "password": PASSWORD}).status_code == 409


def test_one_network_cannot_create_many_accounts(client: TestClient) -> None:
    headers = [join(client, f"nguoi{i}") for i in range(5)]
    blocked = client.post("/auth/signup", json={"username": "nguoi6", "password": PASSWORD})
    assert blocked.status_code == 429 and client.get("/auth/me", headers=headers[0]).status_code == 200
    login_headers(client, "nguoi0", PASSWORD)  # người đã có tài khoản vẫn vào được


# --- Google ----------------------------------------------------------------------------------------
def test_google_creates_once_then_returns_the_same_user(client: TestClient, db: Session) -> None:
    ids = []
    for email in ("ky.su@vidu.vn", "doi-email@vidu.vn"):  # định danh theo sub, không theo email
        tokens = client.post("/auth/google", json={"credential": google_token(email=email)})
        assert tokens.status_code == 200, tokens.text
        ids.append(client.get("/auth/me", headers={"Authorization": f"Bearer {tokens.json()['access_token']}"}).json())
    assert ids[0] == ids[1] and ids[0]["username"] == "ky.su@vidu.vn" and ids[0]["role"] == "contributor"
    db.get(User, ids[0]["id"]).is_active = False
    db.commit()
    assert client.post("/auth/google", json={"credential": google_token()}).status_code == 401


def test_google_never_takes_over_an_existing_account(client: TestClient, db: Session) -> None:
    owner = make_user(db, "ky.su@vidu.vn", "admin")
    tokens = client.post("/auth/google", json={"credential": google_token()}).json()
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}).json()
    assert me["id"] != owner and me["role"] == "contributor"


@pytest.mark.parametrize("changes", [
    {"aud": "app-khac"}, {"iss": "https://ke-gia.vn"}, {"exp": 1}, {"email_verified": False}, {"email_verified": "true"},
    {"key": rsa.generate_private_key(public_exponent=65537, key_size=2048)}])
def test_google_rejects_bad_tokens(client: TestClient, db: Session, changes: dict) -> None:
    assert client.post("/auth/google", json={"credential": google_token(**changes)}).status_code == 401
    assert len(db.scalars(select(User)).all()) == 1


def test_google_rejects_unsigned_tokens(client: TestClient) -> None:
    claims = jwt.decode(google_token(), options={"verify_signature": False})
    assert client.post("/auth/google", json={"credential": jwt.encode(claims, None, algorithm="none")}).status_code == 401


# --- Chỉ thấy dữ liệu của mình -----------------------------------------------------------------------
def test_every_project_route_hides_other_peoples_projects(client: TestClient) -> None:
    an, binh = join(client, "an-an"), join(client, "binh")
    key = client.post("/drawing/projects", headers=an, json=PROJECT).json()["id"]
    missing = client.get("/drawing/projects/" + "0" * 32 + "/runs", headers=binh).json()
    checked = 0
    for path, methods in client.get("/openapi.json").json()["paths"].items():
        if "/projects/{id}" not in path:
            continue
        url = re.sub(r"\{\w+\}", "0" * 32, path.replace("{id}", key))
        for method in methods:
            response = client.request(method.upper(), url, headers=binh)
            assert (response.status_code, response.json()) == (404, missing), (method, path)
            assert client.request(method.upper(), url).status_code == 401, (method, path)
            checked += 1
    assert checked >= 25
    assert client.get(f"/drawing/projects/{key}/runs", headers=an).status_code == 200
    assert client.get(f"/drawing/projects/{key}/runs", headers=login_headers(client, "admin")).status_code == 200
    assert [client.get("/drawing/projects", headers=h).json()["total"] for h in (an, binh)] == [1, 0]
    assert client.get("/drawing/projects", headers=binh).json()["items"] == []


def _upload_review(client: TestClient, headers: dict[str, str]) -> int:
    document, body = docx.Document(), BytesIO()
    document.add_paragraph("Thiết kế theo TCVN 4054:1998 về yêu cầu thiết kế đường ô tô.")
    document.save(body)
    return client.post("/reviews", headers=headers, files={"file": ("ho-so.docx", body.getvalue())}).json()["job_id"]


def test_reviews_and_jobs_are_private_even_for_the_same_file(client: TestClient, db: Session) -> None:
    an, binh = join(client, "an-an"), join(client, "binh")
    jobs = {}
    for name, headers in (("an", an), ("binh", binh), ("an lần 2", an)):
        jobs[name] = _upload_review(client, headers)
        while run_once(db, "t"):
            pass
        # Người khác gửi đúng tệp đó không được làm mất phiên rà soát cũ.
        assert client.get("/jobs", headers=headers).json()[0]["status"] == "succeeded"
    mine, theirs = (client.get("/reviews", headers=h).json() for h in (an, binh))
    assert (len(mine), len(theirs)) == (2, 1)
    run = client.get(f"/reviews/{mine[0]['id']}", headers=an).json()
    finding = {"kind": "finding", "label": "negative", "finding_id": run["findings"][0]["id"]}
    for method, url, body in (("GET", f"/reviews/{run['id']}", None), ("GET", f"/reviews/{run['id']}/export", None),
                              ("GET", f"/jobs/{jobs['an']}", None), ("POST", "/feedback", finding)):
        assert client.request(method, url, headers=binh, json=body).status_code == 404, url
        assert client.request(method, url, headers=an, json=body).status_code in (200, 201), url
    assert [j["id"] for j in client.get("/jobs", headers=binh).json()] == [jobs["binh"]]
    assert len(client.get("/reviews", headers=login_headers(client, "admin")).json()) == 3


def test_outsiders_cannot_change_the_shared_library(client: TestClient) -> None:
    headers, admin = join(client, "an-an"), login_headers(client, "admin")
    for path in ("/corpus/upload", "/validity/import", "/index/reindex", "/index/1/evaluate", "/index/1/promote", "/knowledge/sources"):
        assert client.post(path, headers=headers).status_code == 403, path
        assert client.post(path, headers=admin).status_code != 403, path


def test_team_mode_still_shares_projects(settings: Settings, db: Session) -> None:
    make_user(db, "a", "contributor")
    make_user(db, "b", "viewer")
    with TestClient(create_app(settings)) as c:
        key = c.post("/drawing/projects", headers=login_headers(c, "a"), json=PROJECT).json()["id"]
        other = login_headers(c, "b")
        assert c.get(f"/drawing/projects/{key}/runs", headers=other).status_code == 200
        assert c.get("/drawing/projects", headers=other).json()["total"] == 1


# --- Hạn mức AI ------------------------------------------------------------------------------------
class Paid:
    def __init__(self) -> None:
        self.calls = 0

    def generate(self, system: str, user: str, *, model: str, max_tokens: int = 1024) -> LLMResult:
        self.calls += 1
        return LLMResult(json.dumps({"answer": "", "citations": []}), "claude-sonnet-5-5", 100_000, 10_000)  # 0,30 USD


def test_budget_stops_one_user_then_everyone(opened: Settings, db: Session) -> None:
    a, b, admin = make_user(db, "a", "contributor"), make_user(db, "b", "contributor"), make_user(db, "sep", "admin")
    limits = opened.model_copy(update={"ai_user_monthly_usd": 0.5, "ai_total_monthly_usd": 1.0})
    paid = Paid()

    def call(user_id: int) -> None:
        MeteredProvider(paid, limits, db, user_id).generate("s", "u", model="m")

    call(a), call(a)
    with pytest.raises(LLMUnavailable, match="Bạn đã dùng hết hạn mức"):
        call(a)
    call(b), call(admin)
    assert spent(db) == pytest.approx(1.2) and spent(db, a) == pytest.approx(0.6)
    with pytest.raises(LLMUnavailable, match="ngân sách AI"):
        call(admin)
    assert paid.calls == 4
    for row in db.scalars(select(AiUsage)):
        row.month = "2020-01"  # sang tháng mới
    db.commit()
    call(a)


def test_cost_counts_cache_and_unknown_models_at_the_top_price() -> None:
    assert cost_usd(LLMResult("", "claude-sonnet-5-5", 1000, 1000, 1000, 1000)) == pytest.approx((3250 * 2 + 1000 * 10) / 1e6)
    assert cost_usd(LLMResult("", "model-moi", 1000, 1000)) == pytest.approx(0.06)


def test_ask_and_review_go_through_the_budget(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from .test_llm_personal import seed_index

    seed_index(db, tmp_path)
    db.commit()
    paid = Paid()
    monkeypatch.setattr("app.llm.personal.get_provider", lambda _s: paid)
    monkeypatch.setenv("RULES_PATH", str(Path(__file__).resolve().parents[2] / "data" / "samples" / "rules_sample.yaml"))
    get_settings.cache_clear()
    headers = join(client, "an-an")
    question = {"question": "Bề rộng một làn xe tối thiểu là bao nhiêu?"}
    client.post("/qa/ask", headers=headers, json=question)
    assert paid.calls == 1
    _upload_review(client, headers)
    while run_once(db, "t"):
        pass
    assert paid.calls == 2 and spent(db) == pytest.approx(0.6)
    # Hết hạn mức: hỏi đáp vẫn đưa điều khoản và nói rõ lý do, không gọi thêm.
    limited = client.post("/qa/ask", headers=headers, json=question).json()
    assert "Bạn đã dùng hết hạn mức" in limited["answer"] and limited["sources"] and paid.calls == 2


def test_claude_without_a_key_is_the_same_as_no_model(opened: Settings, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    make_user(db, "a", "contributor")
    chosen = opened.model_copy(update={"llm_provider": "claude"})
    assert isinstance(get_provider(chosen), FakeLLM)
    with TestClient(create_app(chosen)) as c:
        assert c.get("/ai/status", headers=login_headers(c, "a")).json()["source"] is None
    monkeypatch.setenv("ANTHROPIC_API_KEY", "thu")
    assert isinstance(get_provider(chosen), ClaudeProvider)


def test_status_shows_percent_to_users_and_money_only_to_admin(opened: Settings, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "thu")
    a = make_user(db, "a", "contributor")
    make_user(db, "sep", "admin")
    paying = opened.model_copy(update={"llm_provider": "claude"})
    MeteredProvider(Paid(), paying, db, a).generate("s", "u", model="m")
    with TestClient(create_app(paying)) as c:
        assert c.get("/ai/status", headers=login_headers(c, "a")).json() == {"source": "system", "message": None, "used_percent": 60}
        assert c.get("/ai/status", headers=login_headers(c, "sep")).json() == {
            "source": "system", "message": None, "used_percent": 2, "spent_usd": 0.3, "limit_usd": 20.0}


def test_failed_review_still_counts_what_was_spent(opened: Settings, db: Session) -> None:
    user = make_user(db, "a", "contributor")
    MeteredProvider(Paid(), opened, db, user).generate("s", "u", model="m")
    db.add(ReviewRun(source_document_id=1, at_date=None))  # type: ignore[arg-type]
    db.rollback()
    assert spent(db, user) == pytest.approx(0.3)


def test_personal_plan_and_open_signup_cannot_be_combined() -> None:
    with pytest.raises(ValidationError, match="gói cá nhân không dùng cho người khác"):
        Settings(open_signup=True, personal_ai=True)


def test_api_provider_leaves_room_to_think_and_reports_refusal() -> None:
    sent = {}

    def create(**kwargs: object) -> SimpleNamespace:
        sent.update(kwargs)
        usage = anthropic.types.Usage(input_tokens=5, output_tokens=6, cache_read_input_tokens=7, cache_creation_input_tokens=8)
        return SimpleNamespace(stop_reason=reason, content=[SimpleNamespace(type="text", text="xong")], usage=usage)

    provider = ClaudeProvider(SimpleNamespace(messages=SimpleNamespace(create=create)))  # type: ignore[arg-type]
    reason = "end_turn"
    result = provider.generate("s", "u", model="claude-sonnet-5-5", max_tokens=800)
    assert (result.input_tokens, result.output_tokens, result.cache_read_tokens, result.cache_write_tokens) == (5, 6, 7, 8)
    assert sent["max_tokens"] > 800 + 1000 and sent["output_config"] == {"effort": "low"}
    reason = "refusal"
    with pytest.raises(LLMError, match="từ chối"):
        provider.generate("s", "u", model="claude-sonnet-5-5")


# --- Dung lượng ------------------------------------------------------------------------------------
def test_storage_limit_blocks_new_data_but_not_reading(client: TestClient, opened: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    a, b = join(client, "nguoi-a"), join(client, "nguoi-b")
    key = client.post("/drawing/projects", json=PROJECT, headers=a).json()["id"]
    review = {"file": ("ho-so.txt", b"x" * 10, "text/plain")}
    monkeypatch.setattr("app.auth.quota.MB", 1)  # đếm theo byte: hạn mức 500 byte
    with (opened.data_dir / "drawing" / key / "ket-qua.glb").open("wb") as out:
        out.write(b"0" * 600)
    assert client.post("/drawing/projects", json=PROJECT, headers=a).status_code == 413
    assert client.post(f"/drawing/projects/{key}/process", headers=a).status_code == 413
    assert client.post("/reviews", files=review, headers=a).status_code == 413
    assert client.get("/drawing/projects", headers=a).json()["total"] == 1
    assert client.post("/drawing/projects", json=PROJECT, headers=b).status_code == 201
    admin = login_headers(client, "admin")
    assert client.post("/drawing/projects", json=PROJECT, headers=admin).status_code == 201


def test_review_files_count_towards_the_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    a = join(client, "nguoi-a")
    monkeypatch.setattr("app.auth.quota.MB", 1)
    big = {"file": ("ho-so.txt", b"x" * 600, "text/plain")}
    assert client.post("/reviews", files=big, headers=a).status_code == 202
    assert client.post("/reviews", files=big, headers=a).status_code == 413


def test_team_mode_has_no_storage_limit(settings: Settings, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    make_user(db, "a", "contributor")
    monkeypatch.setattr("app.auth.quota.MB", 0)
    with TestClient(create_app(settings)) as c:
        assert c.post("/drawing/projects", json=PROJECT, headers=login_headers(c, "a")).status_code == 201


# --- Mật khẩu --------------------------------------------------------------------------------------
def test_changing_password_signs_out_other_devices(client: TestClient) -> None:
    headers = join(client, "nguoi-a")
    other = client.post("/auth/login", json={"username": "nguoi-a", "password": PASSWORD}).json()
    assert client.get("/auth/me", headers=headers).json()["google"] is False
    change = {"current": PASSWORD, "new": "mat-khau-moi-456"}
    assert client.post("/auth/password", json=change | {"current": "sai-mat-khau"}, headers=headers).status_code == 400
    assert client.post("/auth/password", json=change | {"new": "ngan"}, headers=headers).status_code == 422
    mine = client.post("/auth/password", json=change, headers=headers).json()
    assert client.post("/auth/refresh", json={"refresh_token": mine["refresh_token"]}).status_code == 200
    assert client.post("/auth/login", json={"username": "nguoi-a", "password": PASSWORD}).status_code == 401
    assert client.post("/auth/login", json={"username": "nguoi-a", "password": "mat-khau-moi-456"}).status_code == 200
    assert client.post("/auth/refresh", json={"refresh_token": other["refresh_token"]}).status_code == 401


def test_current_password_cannot_be_guessed_without_limit(client: TestClient) -> None:
    headers = join(client, "nguoi-a")
    tries = [client.post("/auth/password", json={"current": f"doan-{i}", "new": "mat-khau-moi-456"}, headers=headers).status_code
             for i in range(6)]
    assert tries == [400] * 5 + [429]


def test_admin_resets_a_forgotten_password(client: TestClient) -> None:
    headers = join(client, "nguoi-a")
    old = client.post("/auth/login", json={"username": "nguoi-a", "password": PASSWORD}).json()
    user_id = client.get("/auth/me", headers=headers).json()["id"]
    assert client.post(f"/admin/users/{user_id}/password", headers=headers).status_code == 403
    password = client.post(f"/admin/users/{user_id}/password", headers=login_headers(client, "admin")).json()["password"]
    assert client.post("/auth/refresh", json={"refresh_token": old["refresh_token"]}).status_code == 401
    assert client.post("/auth/login", json={"username": "nguoi-a", "password": PASSWORD}).status_code == 401
    assert client.post("/auth/login", json={"username": "nguoi-a", "password": password}).status_code == 200


def test_google_accounts_have_no_password_here(client: TestClient) -> None:
    token = client.post("/auth/google", json={"credential": google_token()}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/auth/me", headers=headers).json()
    assert me["google"] is True
    assert client.post("/auth/password", json={"current": "x", "new": "mat-khau-moi-456"}, headers=headers).status_code == 409
    assert client.post(f"/admin/users/{me['id']}/password", headers=login_headers(client, "admin")).status_code == 409


def test_owner_can_reset_from_the_server(client: TestClient, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from app.auth import reset_password

    monkeypatch.setattr("sys.argv", ["reset_password", "--username", "admin"])
    reset_password.main()
    password = capsys.readouterr().out.strip().rsplit(" ", 1)[-1]
    assert client.post("/auth/login", json={"username": "admin", "password": password}).status_code == 200
