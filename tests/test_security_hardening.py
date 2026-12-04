import logging
from datetime import datetime, timedelta, timezone

import jwt
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.config import settings
from app.core.security import create_access_token
from app.main import app
from tests.conftest import API, make_application, register_and_login


def forged(claims: dict, key: str | None = None, alg: str = "HS256") -> dict:
    token = jwt.encode(claims, key if key is not None else settings.SECRET_KEY, algorithm=alg)
    return {"Authorization": f"Bearer {token}"}


def good_claims(**over):
    now = datetime.now(timezone.utc)
    claims = {"sub": "1", "type": "access", "iat": now, "exp": now + timedelta(minutes=5)}
    claims.update(over)
    return claims


# ---- validation errors must not echo secrets ------------------------------------------------------
def test_validation_error_does_not_echo_submitted_password(client):
    r = client.post(f"{API}/auth/register",
                    json={"email": "a@example.com", "full_name": "A", "password": "weakpassword"})
    assert r.status_code == 422
    assert "weakpassword" not in r.text
    for err in r.json()["detail"]:
        assert set(err) == {"loc", "msg", "type"}  # no 'input' / 'ctx'


def test_validation_errors_have_consistent_shape(client, auth):
    r = client.post(f"{API}/applications", json={}, headers=auth)
    assert r.status_code == 422
    assert all(set(e) == {"loc", "msg", "type"} for e in r.json()["detail"])


def test_error_bodies_always_use_detail(client, auth):
    for resp in [client.get(f"{API}/applications/999", headers=auth), client.get(f"{API}/auth/me"),
                 client.post(f"{API}/auth/login/json", json={"email": "x@example.com", "password": "Nope12345"})]:
        assert "detail" in resp.json()


# ---- JWT validation ------------------------------------------------------------------------------
def test_token_without_expiry_rejected(client, auth):
    claims = good_claims()
    del claims["exp"]
    assert client.get(f"{API}/auth/me", headers=forged(claims)).status_code == 401


def test_token_without_subject_or_type_rejected(client, auth):
    for missing in ("sub", "type", "iat"):
        claims = good_claims()
        del claims[missing]
        assert client.get(f"{API}/auth/me", headers=forged(claims)).status_code == 401, missing


def test_unsigned_alg_none_token_rejected(client, auth):
    token = jwt.encode(good_claims(), key=None, algorithm="none")
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_token_with_other_algorithm_rejected(client, auth):
    key = settings.SECRET_KEY * 2  # long enough for HS512
    assert client.get(f"{API}/auth/me", headers=forged(good_claims(), key=key, alg="HS512")).status_code == 401


def test_token_signed_with_wrong_key_rejected(client, auth):
    assert client.get(f"{API}/auth/me", headers=forged(good_claims(), key="x" * 40)).status_code == 401


def test_wrong_token_type_and_bad_subject_rejected(client, auth):
    assert client.get(f"{API}/auth/me", headers=forged(good_claims(type="refresh"))).status_code == 401
    assert client.get(f"{API}/auth/me", headers=forged(good_claims(sub="not-a-number"))).status_code == 401
    assert client.get(f"{API}/auth/me", headers=forged(good_claims(sub=["1"]))).status_code == 401


def test_expired_token_rejected(client, auth):
    token = create_access_token(1, expires_delta=timedelta(seconds=-10))
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_non_bearer_scheme_rejected(client, auth):
    assert client.get(f"{API}/auth/me", headers={"Authorization": "Basic abc"}).status_code == 401


def test_valid_token_of_disabled_user_is_forbidden(client, auth, db):
    from app.models.user import User

    db.query(User).filter_by(email="alice@example.com").one().is_active = False
    db.commit()
    assert client.get(f"{API}/auth/me", headers=auth).status_code == 403


# ---- data exposure + mass assignment -----------------------------------------------------------------
def test_user_payloads_never_expose_password_material(client, auth):
    me = client.get(f"{API}/auth/me", headers=auth).json()
    assert set(me) == {"id", "email", "full_name", "is_active", "created_at"}
    reg = client.post(f"{API}/auth/register",
                      json={"email": "n@example.com", "full_name": "N", "password": "Password123"}).json()
    assert "password" not in reg and "hashed_password" not in reg


def test_registration_ignores_privileged_fields(client):
    r = client.post(f"{API}/auth/register", json={
        "email": "mass@example.com", "full_name": "M", "password": "Password123",
        "id": 9999, "is_active": False, "hashed_password": "x", "is_admin": True})
    assert r.status_code == 201
    assert r.json()["id"] != 9999 and r.json()["is_active"] is True


def test_application_create_ignores_ownership_and_server_fields(client, auth, other_auth):
    app_ = make_application(client, auth, user_id=999, id=12345, created_at="2001-01-01T00:00:00Z",
                            status_history=[{"x": 1}])
    assert app_["id"] != 12345 and not app_["created_at"].startswith("2001")
    assert client.get(f"{API}/applications/{app_['id']}", headers=auth).status_code == 200
    assert client.get(f"{API}/applications/{app_['id']}", headers=other_auth).status_code == 404


def test_application_patch_cannot_reassign_owner(client, auth, other_auth):
    app_ = make_application(client, auth)
    other_id = client.get(f"{API}/auth/me", headers=other_auth).json()["id"]
    r = client.patch(f"{API}/applications/{app_['id']}", json={"user_id": other_id, "notes": "x"}, headers=auth)
    assert r.status_code == 200
    assert client.get(f"{API}/applications/{app_['id']}", headers=other_auth).status_code == 404


# ---- authentication hygiene --------------------------------------------------------------------------
def test_failed_login_is_logged_without_password_or_full_email(client, caplog):
    register_and_login(client, "victim@example.com")
    with caplog.at_level(logging.INFO):
        client.post(f"{API}/auth/login", data={"username": "victim@example.com", "password": "SuperSecret999"})
    assert "Failed login attempt" in caplog.text
    assert "SuperSecret999" not in caplog.text
    assert "victim@example.com" not in caplog.text


def test_unknown_email_still_runs_password_verification(client, monkeypatch):
    from app.services import auth_service

    calls = []
    real = auth_service.verify_password
    monkeypatch.setattr(auth_service, "verify_password", lambda p, h: calls.append(1) or real(p, h))
    r = client.post(f"{API}/auth/login/json", json={"email": "ghost@example.com", "password": "Password123"})
    assert r.status_code == 401 and calls == [1]  # no timing difference revealing unknown emails


def test_login_and_register_do_not_log_tokens(client, caplog):
    with caplog.at_level(logging.DEBUG):
        headers = register_and_login(client, "log@example.com")
    token = headers["Authorization"].split()[1]
    assert token not in caplog.text and "Password123" not in caplog.text


# ---- unexpected failures: sanitised responses ------------------------------------------------------------
def test_unexpected_exception_returns_generic_500(auth, monkeypatch):
    from app.api.routes import applications

    def boom(*a, **k):
        raise RuntimeError("secret internal detail /etc/passwd")

    monkeypatch.setattr(applications.application_service, "list_applications", boom)
    r = TestClient(app, raise_server_exceptions=False).get(f"{API}/applications", headers=auth)
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal server error"}
    assert "secret" not in r.text


def test_database_outage_maps_to_503(auth, monkeypatch):
    from app.api.routes import applications

    def down(*a, **k):
        raise OperationalError("SELECT 1", {}, Exception("connection refused host=10.0.0.5 password=hunter2"))

    monkeypatch.setattr(applications.application_service, "list_applications", down)
    r = TestClient(app, raise_server_exceptions=False).get(f"{API}/applications", headers=auth)
    assert r.status_code == 503 and "hunter2" not in r.text and "10.0.0.5" not in r.text


def test_unhandled_integrity_error_maps_to_409(auth, monkeypatch):
    from app.api.routes import applications

    def clash(*a, **k):
        raise IntegrityError("INSERT", {}, Exception('duplicate key value violates unique constraint "x"'))

    monkeypatch.setattr(applications.application_service, "create_application", clash)
    r = TestClient(app, raise_server_exceptions=False).post(
        f"{API}/applications", json={"company_name": "A", "job_title": "B"}, headers=auth)
    assert r.status_code == 409 and "constraint" not in r.text


def test_health_reports_503_when_database_is_down(client, monkeypatch):
    import app.main as main

    def refuse():
        raise OperationalError("connect", {}, Exception("refused"))

    monkeypatch.setattr(main.engine, "connect", refuse)
    assert client.get("/health").status_code == 503
    assert client.get("/health/live").status_code == 200  # liveness never touches the DB


def test_dangerous_urls_are_rejected_on_applications_and_interviews(client, auth):
    from tests.conftest import API, make_application

    for bad in ["javascript:alert(1)", "data:text/html,x", "//evil.example", "ftp://x.example"]:
        r = client.post(f"{API}/applications", json={"company_name": "A", "job_title": "B", "job_url": bad}, headers=auth)
        assert r.status_code == 422, bad
    app = make_application(client, auth)
    r = client.patch(f"{API}/applications/{app['id']}", json={"job_url": "javascript:alert(1)"}, headers=auth)
    assert r.status_code == 422
    r = client.post(f"{API}/applications/{app['id']}/interviews",
                    json={"scheduled_at": "2030-01-01T10:00:00Z", "meeting_link": "javascript:alert(1)"}, headers=auth)
    assert r.status_code == 422
