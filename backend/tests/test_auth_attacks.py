"""Test tấn công module xác thực: mỗi test khẳng định hành vi AN TOÀN."""

import base64
import json
import time
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from app.api.main import create_app
from app.auth.models import User
from app.core.config import Settings
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from .conftest import login_headers, make_user

PASSWORD = "mat-khau-an-toan-123"


@pytest.fixture
def client(settings: Settings) -> TestClient:
    with TestClient(create_app(settings)) as c:
        yield c


def b64(obj: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()


def login(client: TestClient, username: str, password: str = PASSWORD) -> dict:
    r = client.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def forge(settings: Settings, secret: str | None = None, **overrides: object) -> str:
    now = datetime.now(UTC)
    claims = {"sub": "1", "role": "admin", "type": "access", "jti": "x" * 32, "iat": now, "exp": now + timedelta(minutes=5)} | overrides
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, secret or settings.jwt_secret, algorithm="HS256")


def test_alg_none_token_rejected(client: TestClient, db: Session) -> None:
    make_user(db, "root", "admin")
    token = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'sub': '1', 'type': 'access', 'jti': 'a', 'iat': int(time.time()), 'exp': int(time.time()) + 600})}."
    assert client.get("/auth/me", headers=bearer(token)).status_code == 401


def test_token_signed_with_other_secret_rejected(client: TestClient, db: Session, settings: Settings) -> None:
    make_user(db, "root", "admin")
    assert client.get("/auth/me", headers=bearer(forge(settings, secret="k" * 40))).status_code == 401
    assert client.get("/auth/me", headers=bearer(forge(settings))).status_code == 200  # đối chứng: token hợp lệ được chấp nhận


def test_expired_and_missing_claims_rejected(client: TestClient, db: Session, settings: Settings) -> None:
    make_user(db, "root", "admin")
    past = datetime.now(UTC) - timedelta(minutes=1)
    assert client.get("/auth/me", headers=bearer(forge(settings, exp=past))).status_code == 401
    for missing in ("exp", "jti", "type", "iat", "sub"):
        assert client.get("/auth/me", headers=bearer(forge(settings, **{missing: None}))).status_code == 401, missing


def test_token_types_not_interchangeable(client: TestClient, db: Session) -> None:
    make_user(db, "alice", "viewer")
    t = login(client, "alice")
    assert client.get("/auth/me", headers=bearer(t["refresh_token"])).status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": t["access_token"]}).status_code == 401
    assert client.post("/auth/logout", json={"refresh_token": t["access_token"]}).status_code == 401


def test_role_claim_in_token_is_ignored(client: TestClient, db: Session, settings: Settings) -> None:
    uid = make_user(db, "alice", "viewer")
    token = forge(settings, sub=str(uid), role="admin")  # tự nâng vai trò trong claim
    assert client.get("/auth/me", headers=bearer(token)).json()["role"] == "viewer"
    assert client.get("/admin/users", headers=bearer(token)).status_code == 403


def test_refresh_reuse_revokes_whole_family(client: TestClient, db: Session) -> None:
    make_user(db, "alice", "viewer")
    first = login(client, "alice")
    second = client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]}).json()
    assert client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]}).status_code == 401  # dùng lại token cũ
    assert client.post("/auth/refresh", json={"refresh_token": second["refresh_token"]}).status_code == 401  # token mới cũng bị thu hồi


def test_logout_invalidates_refresh_token(client: TestClient, db: Session) -> None:
    make_user(db, "alice", "viewer")
    t = login(client, "alice")
    assert client.post("/auth/logout", json={"refresh_token": t["refresh_token"]}).status_code == 204
    assert client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401


def test_deactivated_user_loses_access_and_refresh(client: TestClient, db: Session) -> None:
    make_user(db, "root", "admin")
    uid = make_user(db, "alice", "contributor")
    t = login(client, "alice")
    admin = login_headers(client, "root")
    assert client.patch(f"/admin/users/{uid}", headers=admin, json={"is_active": False}).status_code == 200
    assert client.get("/auth/me", headers=bearer(t["access_token"])).status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401
    assert client.post("/auth/login", json={"username": "alice", "password": PASSWORD}).status_code == 401


def test_demoted_user_loses_privilege_immediately(client: TestClient, db: Session) -> None:
    root = make_user(db, "root", "admin")
    other = make_user(db, "other", "admin")
    h = login_headers(client, "other")
    assert client.get("/admin/users", headers=h).status_code == 200
    assert client.patch(f"/admin/users/{other}", headers=login_headers(client, "root"), json={"role": "viewer"}).status_code == 200
    assert client.get("/admin/users", headers=h).status_code == 403  # token cũ nhưng vai trò lấy từ DB
    assert root


def test_admin_endpoints_denied_for_lower_roles_and_anonymous(client: TestClient, db: Session) -> None:
    make_user(db, "viewer1", "viewer")
    make_user(db, "contrib1", "contributor")
    body = {"username": "evil", "password": PASSWORD, "role": "admin"}
    for who in ("viewer1", "contrib1"):
        h = login_headers(client, who)
        assert client.post("/admin/users", headers=h, json=body).status_code == 403
        assert client.get("/admin/users", headers=h).status_code == 403
        assert client.patch("/admin/users/1", headers=h, json={"role": "admin"}).status_code == 403
    assert client.post("/admin/users", json=body).status_code == 401
    assert client.get("/admin/users", headers={"Authorization": "Bearer "}).status_code == 401
    assert client.get("/admin/users", headers={"Authorization": "Basic YWRtaW46YWRtaW4="}).status_code == 401


def test_last_admin_cannot_demote_or_disable_self(client: TestClient, db: Session) -> None:
    uid = make_user(db, "root", "admin")
    h = login_headers(client, "root")
    assert client.patch(f"/admin/users/{uid}", headers=h, json={"role": "viewer"}).status_code == 409
    assert client.patch(f"/admin/users/{uid}", headers=h, json={"is_active": False}).status_code == 409
    assert client.get("/auth/me", headers=h).json()["role"] == "admin"


def test_mass_assignment_and_bad_admin_payloads(client: TestClient, db: Session) -> None:
    make_user(db, "root", "admin")
    h = login_headers(client, "root")
    ok = {"username": "u1", "password": PASSWORD, "role": "viewer"}
    assert client.post("/admin/users", headers=h, json=ok | {"password_hash": "x"}).status_code == 422  # trường lạ bị cấm
    assert client.post("/admin/users", headers=h, json=ok | {"role": "superuser"}).status_code == 422
    assert client.post("/admin/users", headers=h, json=ok | {"password": "ngắn"}).status_code == 422
    assert client.post("/admin/users", headers=h, json=ok | {"username": "a\x00b"}).status_code == 422
    assert client.post("/admin/users", headers=h, json=ok | {"username": "  "}).status_code == 422
    assert client.post("/admin/users", headers=h, json=ok).status_code == 201
    assert client.post("/admin/users", headers=h, json=ok).status_code == 409


def test_bruteforce_locks_username_but_not_others(client: TestClient, db: Session) -> None:
    make_user(db, "victim", "viewer")
    make_user(db, "bystander", "viewer")
    codes = [client.post("/auth/login", json={"username": "victim", "password": f"sai-mat-khau-{i:04d}"}).status_code for i in range(8)]
    assert codes[:5] == [401] * 5 and codes[-1] == 429
    assert client.post("/auth/login", json={"username": "victim", "password": PASSWORD}).status_code == 429  # đúng mật khẩu vẫn bị chặn
    assert client.post("/auth/login", json={"username": "bystander", "password": PASSWORD}).status_code == 200


def test_login_errors_do_not_reveal_whether_user_exists(client: TestClient, db: Session) -> None:
    make_user(db, "real", "viewer")
    a = client.post("/auth/login", json={"username": "real", "password": "sai-mat-khau-0000"})
    b = client.post("/auth/login", json={"username": "ghost", "password": "sai-mat-khau-0000"})
    assert (a.status_code, a.json(), dict(a.headers).get("www-authenticate")) == (b.status_code, b.json(), dict(b.headers).get("www-authenticate"))


def test_secrets_never_in_responses(client: TestClient, db: Session) -> None:
    make_user(db, "root", "admin")
    t = login(client, "root")
    h = bearer(t["access_token"])
    texts = [client.get("/auth/me", headers=h).text, client.get("/admin/users", headers=h).text,
             client.post("/admin/users", headers=h, json={"username": "n1", "password": "mat-khau-bi-mat-99", "role": "viewer"}).text]
    for text in texts:
        assert "password" not in text.lower().replace("is_active", "") and "argon2" not in text and "mat-khau-bi-mat-99" not in text
    assert db.query(User).filter_by(username="n1").one().password_hash.startswith("$argon2")


@pytest.mark.parametrize("payload", [
    {}, {"username": "x"}, {"password": "y"}, {"username": None, "password": None}, {"username": 5, "password": ["a"]},
    {"username": "' OR 1=1 --", "password": "' OR '1'='1"}, {"username": "a\x00b", "password": "pw-bat-ky-0001"},
    {"username": "u" * 100_000, "password": "pw-bat-ky-0001"}, {"username": "real", "password": "p" * 100_000},
])
def test_weird_login_payloads_never_500(client: TestClient, db: Session, payload: dict) -> None:
    make_user(db, "real", "viewer")
    r = client.post("/auth/login", json=payload)
    assert 400 <= r.status_code < 500, (payload.keys(), r.status_code)


def test_malformed_bearer_headers_never_500(client: TestClient) -> None:
    for header in ("Bearer", "Bearer a.b.c", "Bearer " + "A" * 10_000, "Bearer ..", "Bearer null"):
        assert client.get("/auth/me", headers={"Authorization": header}).status_code == 401, header


def test_login_rejects_nul_and_oversized_input_before_database(client: TestClient, db: Session) -> None:
    make_user(db, "real", "viewer")
    assert client.post("/auth/login", json={"username": "a\x00b", "password": PASSWORD}).status_code == 422
    assert client.post("/auth/login", json={"username": "real", "password": "p" * 5000}).status_code == 422
    assert client.post("/auth/login", json={"username": "u" * 300, "password": PASSWORD}).status_code == 422
    assert client.post("/auth/login", json={"username": "real", "password": PASSWORD}).status_code == 200
