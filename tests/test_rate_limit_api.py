import pytest

from app.core.rate_limit import MemoryStore, RateLimiter, RateLimitBackendError
from app.core.config import settings
from app.services import rate_limit_service
from tests.conftest import API


@pytest.fixture
def limited(monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_PER_IP", 1000)
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_PER_ACCOUNT", 3)
    limiter = RateLimiter(MemoryStore())
    monkeypatch.setattr(rate_limit_service, "get_limiter", lambda: limiter)
    return limiter


def login(client, email="a@example.com", password="wrong-password"):
    return client.post(f"{API}/auth/login/json", json={"email": email, "password": password})


def test_bruteforce_on_one_account_is_throttled_with_retry_after(client, limited):
    codes = [login(client).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]
    r = login(client)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
    assert r.json() == {"detail": "Too many requests. Please try again later."}


def test_throttle_is_per_account_not_global(client, limited):
    for _ in range(5):
        login(client, "victim@example.com")
    assert login(client, "someone-else@example.com").status_code == 401


def test_form_login_endpoint_is_throttled_too(client, limited):
    codes = [client.post(f"{API}/auth/login", data={"username": "a@example.com", "password": "x"}).status_code
             for _ in range(5)]
    assert codes[-1] == 429


def test_successful_login_resets_the_account_counter(client, limited):
    client.post(f"{API}/auth/register", json={"email": "ok@example.com", "full_name": "Ok", "password": "Password123"})
    login(client, "ok@example.com")
    login(client, "ok@example.com")
    assert login(client, "ok@example.com", "Password123").status_code == 200
    assert [login(client, "ok@example.com").status_code for _ in range(3)] == [401, 401, 401]


def test_registration_is_throttled_per_ip(client, limited, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_REGISTER_PER_IP", 2)
    codes = [client.post(f"{API}/auth/register",
                         json={"email": f"u{i}@example.com", "full_name": "U", "password": "Password123"}).status_code
             for i in range(4)]
    assert codes == [201, 201, 429, 429]


def test_authenticated_api_limit(client, auth, limited, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_API_PER_USER", 3)
    codes = [client.get(f"{API}/applications", headers=auth).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3:] == [429, 429]


def test_auth_endpoints_fail_closed_when_store_is_down(client, monkeypatch):
    class Down:
        def check(self, *a, **k):
            raise RateLimitBackendError("ConnectionError")

        def reset(self, *a, **k):
            raise RateLimitBackendError("ConnectionError")

    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(rate_limit_service, "get_limiter", lambda: Down())
    r = login(client)
    assert r.status_code == 503 and "Connection" not in r.text


def test_general_api_fails_open_when_store_is_down(client, auth, monkeypatch):
    class Down:
        def check(self, *a, **k):
            raise RateLimitBackendError("ConnectionError")

    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(rate_limit_service, "get_limiter", lambda: Down())
    assert client.get(f"{API}/applications", headers=auth).status_code == 200


def test_x_forwarded_for_is_ignored_unless_proxies_are_trusted(client, limited, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_PER_IP", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_PER_ACCOUNT", 1000)
    codes = [client.post(f"{API}/auth/login/json", json={"email": f"x{i}@example.com", "password": "p"},
                         headers={"X-Forwarded-For": f"9.9.9.{i}"}).status_code for i in range(4)]
    assert codes == [401, 401, 429, 429]  # rotating the spoofed header does not evade the limit
