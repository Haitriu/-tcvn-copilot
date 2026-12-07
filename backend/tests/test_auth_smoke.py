import base64
import json
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from app.api.main import create_app
from app.auth.models import RefreshToken, User
from app.core.config import Settings
from app.documents.models import AuditLog
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from .conftest import login_headers, make_user

PASSWORD = "mat-khau-an-toan-123"


@pytest.fixture
def client(settings: Settings) -> TestClient:
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def _login(client: TestClient, username: str, password: str = PASSWORD) -> dict:
    response = client.post("/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def test_login_json_and_form_then_me(client: TestClient, db: Session) -> None:
    make_user(db, "alice", "contributor")
    tokens = _login(client, "alice")
    assert tokens["token_type"] == "bearer" and tokens["expires_in"] == 15 * 60

    form = client.post("/auth/login", data={"username": "alice", "password": PASSWORD})
    assert form.status_code == 200

    me = client.get("/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me.status_code == 200
    assert me.json()["username"] == "alice" and me.json()["role"] == "contributor"


def test_wrong_password_and_unknown_user_are_401_and_audited_without_secrets(
    client: TestClient, db: Session
) -> None:
    make_user(db, "bob", "viewer")
    assert client.post("/auth/login", json={"username": "bob", "password": "sai-mat-khau-0000"}).status_code == 401
    assert client.post("/auth/login", json={"username": "ghost", "password": PASSWORD}).status_code == 401
    assert client.post("/auth/login", json={"username": "bob"}).status_code == 422

    db.expire_all()
    logs = db.scalars(select(AuditLog).where(AuditLog.action == "auth.login_failed")).all()
    assert len(logs) == 2
    dumped = json.dumps([log.detail for log in logs])
    assert "sai-mat-khau" not in dumped and PASSWORD not in dumped


def test_rate_limit_by_username(client: TestClient, db: Session) -> None:
    make_user(db, "carol", "viewer")
    for _ in range(5):
        assert client.post("/auth/login", json={"username": "carol", "password": "x" * 12}).status_code == 401
    # Đúng mật khẩu vẫn bị chặn trong cửa sổ 15 phút.
    assert client.post("/auth/login", json={"username": "carol", "password": PASSWORD}).status_code == 429


def test_role_hierarchy_and_role_read_from_db(client: TestClient, db: Session) -> None:
    make_user(db, "root", "admin")
    viewer_id = make_user(db, "vic", "viewer")
    viewer = login_headers(client, "vic")
    admin = login_headers(client, "root")

    assert client.get("/admin/users", headers=viewer).status_code == 403
    assert client.get("/admin/users", headers=admin).status_code == 200
    assert client.get("/admin/users").status_code == 401

    # Nâng quyền trong DB ⇒ token cũ (claim role=viewer) có quyền mới ngay; khoá ⇒ 401.
    assert client.patch(f"/admin/users/{viewer_id}", json={"role": "admin"}, headers=admin).status_code == 200
    assert client.get("/admin/users", headers=viewer).status_code == 200
    assert client.patch(f"/admin/users/{viewer_id}", json={"is_active": False}, headers=admin).status_code == 200
    assert client.get("/auth/me", headers=viewer).status_code == 401


def test_admin_create_user_validation(client: TestClient, db: Session) -> None:
    make_user(db, "root", "admin")
    admin = login_headers(client, "root")
    ok = client.post("/admin/users", json={"username": "dan", "password": PASSWORD, "role": "viewer"}, headers=admin)
    assert ok.status_code == 201
    assert client.post(
        "/admin/users", json={"username": "dan", "password": PASSWORD, "role": "viewer"}, headers=admin
    ).status_code == 409
    assert client.post(
        "/admin/users", json={"username": "eve", "password": "short", "role": "viewer"}, headers=admin
    ).status_code == 422
    assert client.post(
        "/admin/users", json={"username": "eve12345678", "password": "eve12345678", "role": "viewer"}, headers=admin
    ).status_code == 422
    assert client.post(
        "/admin/users", json={"username": "eve", "password": PASSWORD, "role": "superuser"}, headers=admin
    ).status_code == 422
    _login(client, "dan")


def test_last_admin_cannot_demote_or_deactivate_self(client: TestClient, db: Session) -> None:
    root_id = make_user(db, "root", "admin")
    admin = login_headers(client, "root")
    assert client.patch(f"/admin/users/{root_id}", json={"role": "viewer"}, headers=admin).status_code == 409
    assert client.patch(f"/admin/users/{root_id}", json={"is_active": False}, headers=admin).status_code == 409


def test_refresh_rotation_and_reuse_revokes_family(client: TestClient, db: Session) -> None:
    user_id = make_user(db, "fay", "viewer")
    first = _login(client, "fay")

    second = client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert second.status_code == 200
    second_tokens = second.json()
    assert second_tokens["refresh_token"] != first["refresh_token"]

    # Dùng lại token cũ ⇒ 401 và thu hồi cả token mới.
    assert client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]}).status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": second_tokens["refresh_token"]}).status_code == 401
    db.expire_all()
    active = db.scalars(
        select(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
    ).all()
    assert active == []
    assert db.scalar(select(AuditLog).where(AuditLog.action == "auth.refresh_reused")) is not None


def test_logout_revokes_refresh(client: TestClient, db: Session) -> None:
    make_user(db, "gus", "viewer")
    tokens = _login(client, "gus")
    assert client.post("/auth/logout", json={"refresh_token": tokens["refresh_token"]}).status_code == 204
    assert client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401


def test_token_type_confusion_and_forgery(client: TestClient, db: Session, settings: Settings) -> None:
    user_id = make_user(db, "hal", "viewer")
    tokens = _login(client, "hal")

    # Access token không dùng làm refresh và ngược lại.
    assert client.post("/auth/refresh", json={"refresh_token": tokens["access_token"]}).status_code == 401
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"}).status_code == 401

    now = datetime.now(UTC)
    claims = {"sub": str(user_id), "role": "admin", "type": "access", "jti": "x", "iat": now,
              "exp": now + timedelta(minutes=5)}
    wrong_key = jwt.encode(claims, "not-the-secret", algorithm="HS256")
    expired = jwt.encode({**claims, "exp": now - timedelta(seconds=1)}, settings.jwt_secret, algorithm="HS256")

    def b64(part: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(part, default=str).encode()).rstrip(b"=").decode()

    alg_none = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({**claims, 'iat': 0, 'exp': 9999999999})}."
    for bad in (wrong_key, expired, alg_none, "garbage"):
        assert client.get("/auth/me", headers={"Authorization": f"Bearer {bad}"}).status_code == 401


def test_prod_rejects_default_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValueError):
        Settings()


def test_create_admin_cli(settings: Settings, monkeypatch: pytest.MonkeyPatch, db: Session) -> None:
    from app.auth import create_admin

    monkeypatch.setenv("ADMIN_PASSWORD", PASSWORD)
    from app.core.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr("sys.argv", ["create_admin", "--username", "boss"])
    create_admin.main()
    db.expire_all()
    assert db.scalar(select(User).where(User.username == "boss")).role == "admin"
    with pytest.raises(SystemExit):
        create_admin.main()


def test_prod_rejects_short_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("JWT_SECRET", "too-short-secret")
    with pytest.raises(ValueError):
        Settings()
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    assert Settings().env == "prod"
