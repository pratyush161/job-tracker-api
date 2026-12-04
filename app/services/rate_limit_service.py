"""Application-level rate limiting policy (wires app.core.rate_limit to the settings/requests)."""
import logging
from functools import lru_cache

from fastapi import Request

from app.core.config import settings
from app.core.exceptions import RateLimitError, ServiceUnavailableError
from app.core.rate_limit import MemoryStore, RateLimitBackendError, RateLimiter, RedisStore, client_ip

logger = logging.getLogger("job_tracker.ratelimit")

LOGIN_IP_WINDOW = 60
LOGIN_ACCOUNT_WINDOW = 900
REGISTER_IP_WINDOW = 3600
API_USER_WINDOW = 60


@lru_cache
def get_limiter() -> RateLimiter:
    if settings.REDIS_URL:
        logger.info("Rate limiting uses Redis (shared by all replicas)")
        return RateLimiter(RedisStore(settings.REDIS_URL))
    logger.warning("REDIS_URL not set: rate limiting uses a per-process memory store (development only)")
    return RateLimiter(MemoryStore())


def reset_limiter_cache() -> None:  # used by tests
    get_limiter.cache_clear()


def request_ip(request: Request) -> str:
    peer = request.client.host if request.client else None
    return client_ip(peer, request.headers.get("x-forwarded-for"), settings.TRUSTED_PROXY_COUNT)


def _enforce(scope: str, identifier: str, limit: int, window: int, *, fail_closed: bool) -> None:
    if not settings.RATE_LIMIT_ENABLED:
        return
    try:
        decision = get_limiter().check(scope, identifier, limit, window)
    except RateLimitBackendError as exc:
        logger.error("Rate-limit store unavailable (%s); fail_closed=%s", exc, fail_closed)
        if fail_closed:  # login/registration must not become unthrottled when the store is down
            raise ServiceUnavailableError()
        return
    if not decision.allowed:
        logger.warning("Rate limit exceeded: scope=%s", scope)
        raise RateLimitError(decision.retry_after)


def enforce_login(request: Request, email: str) -> None:
    """Per-IP limit (bulk guessing) + per-account limit (distributed credential stuffing)."""
    _enforce("login-ip", request_ip(request), settings.RATE_LIMIT_LOGIN_PER_IP, LOGIN_IP_WINDOW, fail_closed=True)
    _enforce(
        "login-acct", email, settings.RATE_LIMIT_LOGIN_PER_ACCOUNT, LOGIN_ACCOUNT_WINDOW, fail_closed=True
    )


def record_login_success(email: str) -> None:
    """A correct password clears the failure counter of that account."""
    if not settings.RATE_LIMIT_ENABLED:
        return
    try:
        get_limiter().reset("login-acct", email)
    except RateLimitBackendError:
        logger.warning("Could not reset login counter (store unavailable)")


def enforce_register(request: Request) -> None:
    _enforce(
        "register-ip", request_ip(request), settings.RATE_LIMIT_REGISTER_PER_IP, REGISTER_IP_WINDOW,
        fail_closed=True,
    )


def enforce_api(user_id: int) -> None:
    _enforce("api-user", str(user_id), settings.RATE_LIMIT_API_PER_USER, API_USER_WINDOW, fail_closed=False)
