"""Runs the real Lua script against a real Redis (skipped unless TEST_REDIS_URL is set; CI provides one)."""
import os
import threading
import time

import pytest

from app.core.rate_limit import RateLimiter, RedisStore

URL = os.environ.get("TEST_REDIS_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_REDIS_URL not set")


@pytest.fixture
def limiter():
    store = RedisStore(URL)
    assert store.ping()
    return RateLimiter(store, prefix=f"jt:test:{time.time_ns()}")


def test_counts_blocks_and_expires(limiter):
    results = [limiter.check("s", "a", 3, 1).allowed for _ in range(5)]
    assert results == [True, True, True, False, False]
    time.sleep(1.2)
    assert limiter.check("s", "a", 3, 1).allowed


def test_two_limiter_instances_share_state_like_two_api_replicas(limiter):
    other = RateLimiter(RedisStore(URL), prefix=limiter.prefix)
    for _ in range(2):
        limiter.check("login", "victim@example.com", 3, 60)
    assert other.check("login", "victim@example.com", 3, 60).allowed  # 3rd hit
    assert not limiter.check("login", "victim@example.com", 3, 60).allowed  # 4th hit, seen by the *other* instance too


def test_concurrent_hits_are_atomic(limiter):
    allowed = []

    def worker():
        for _ in range(25):
            allowed.append(limiter.check("race", "x", 100, 60).allowed)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert allowed.count(True) == 100 and allowed.count(False) == 100


def test_key_without_ttl_heals_itself(limiter):
    key = limiter.key("heal", "x")
    limiter.store._client.set(key, 99)  # a key that lost its expiry
    assert not limiter.check("heal", "x", 3, 60).allowed
    assert limiter.store._client.pttl(key) > 0


def test_reset(limiter):
    for _ in range(4):
        limiter.check("r", "x", 3, 60)
    limiter.reset("r", "x")
    assert limiter.check("r", "x", 3, 60).allowed


def test_unreachable_redis_raises_backend_error():
    from app.core.rate_limit import RateLimitBackendError

    dead = RedisStore("redis://127.0.0.1:1/0", timeout=0.2)
    with pytest.raises(RateLimitBackendError):
        dead.hit("k", 60)
