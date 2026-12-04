from datetime import timedelta

from app.core.security import create_access_token
from tests.conftest import API


def register(client, **overrides):
    payload = {"email": "alice@example.com", "full_name": "Alice", "password": "Password123"}
    payload.update(overrides)
    return client.post(f"{API}/auth/register", json=payload)


def test_register_success(client):
    r = register(client)
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "alice@example.com"
    assert body["is_active"] is True
    assert "password" not in body and "hashed_password" not in body


def test_register_normalises_email(client):
    r = register(client, email="Alice@Example.COM")
    assert r.status_code == 201
    assert r.json()["email"] == "alice@example.com"


def test_register_duplicate_email(client):
    assert register(client).status_code == 201
    r = register(client, email="ALICE@example.com")
    assert r.status_code == 409


def test_register_weak_password(client):
    assert register(client, password="short1").status_code == 422
    assert register(client, password="onlyletters").status_code == 422
    assert register(client, password="12345678").status_code == 422


def test_register_invalid_email(client):
    assert register(client, email="not-an-email").status_code == 422


def test_register_blank_name(client):
    assert register(client, full_name="   ").status_code == 422


def test_login_form_success(client):
    register(client)
    r = client.post(f"{API}/auth/login", data={"username": "alice@example.com", "password": "Password123"})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["expires_in"] > 0


def test_login_json_success(client):
    register(client)
    r = client.post(f"{API}/auth/login/json", json={"email": "alice@example.com", "password": "Password123"})
    assert r.status_code == 200
    assert r.json()["access_token"]


def test_login_wrong_password(client):
    register(client)
    r = client.post(f"{API}/auth/login", data={"username": "alice@example.com", "password": "Wrong12345"})
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


def test_login_unknown_user(client):
    r = client.post(f"{API}/auth/login/json", json={"email": "ghost@example.com", "password": "Password123"})
    assert r.status_code == 401


def test_me_returns_current_user(client, auth):
    r = client.get(f"{API}/auth/me", headers=auth)
    assert r.status_code == 200
    assert r.json()["email"] == "alice@example.com"


def test_me_requires_token(client):
    assert client.get(f"{API}/auth/me").status_code == 401


def test_me_rejects_garbage_token(client):
    r = client.get(f"{API}/auth/me", headers={"Authorization": "Bearer not.a.token"})
    assert r.status_code == 401


def test_me_rejects_expired_token(client, auth):
    token = create_access_token(1, expires_delta=timedelta(seconds=-1))
    r = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_token_for_deleted_user_rejected(client):
    token = create_access_token(9999)
    r = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_disabled_user_cannot_login(client, db):
    from app.models.user import User

    register(client)
    user = db.query(User).filter_by(email="alice@example.com").one()
    user.is_active = False
    db.commit()
    r = client.post(f"{API}/auth/login", data={"username": "alice@example.com", "password": "Password123"})
    assert r.status_code == 403


def test_protected_routes_require_auth(client):
    for path in ["/applications", "/interviews", "/reminders", "/notifications", "/dashboard/summary"]:
        assert client.get(f"{API}{path}").status_code == 401, path
