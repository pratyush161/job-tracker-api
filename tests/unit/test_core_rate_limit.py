"""Pure unit tests (no database / web framework needed)."""
import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _load(name: str, rel: str):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


rl = _load("_rl", "app/core/rate_limit.py")


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def limiter(clock=None):
    clock = clock or Clock()
    return rl.RateLimiter(rl.MemoryStore(clock=clock)), clock


def test_allows_up_to_limit_then_blocks():
    lim, _ = limiter()
    results = [lim.check("login", "1.2.3.4", 3, 60) for _ in range(5)]
    assert [r.allowed for r in results] == [True, True, True, False, False]
    assert results[0].remaining == 2 and results[2].remaining == 0 and results[3].remaining == 0


def test_window_expires_and_counter_restarts():
    lim, clock = limiter()
    for _ in range(4):
        lim.check("login", "a", 3, 60)
    assert not lim.check("login", "a", 3, 60).allowed
    clock.t += 61
    assert lim.check("login", "a", 3, 60).allowed


def test_retry_after_reflects_remaining_window_and_is_at_least_one():
    lim, clock = limiter()
    for _ in range(4):
        d = lim.check("s", "a", 3, 60)
    assert d.retry_after == 60
    clock.t += 59.5
    assert lim.check("s", "a", 3, 60).retry_after == 1


def test_scopes_and_identifiers_are_isolated():
    lim, _ = limiter()
    for _ in range(4):
        lim.check("login", "alice@x.com", 3, 60)
    assert not lim.check("login", "alice@x.com", 3, 60).allowed
    assert lim.check("login", "bob@x.com", 3, 60).allowed
    assert lim.check("register", "alice@x.com", 3, 60).allowed


def test_identifier_is_case_and_whitespace_insensitive_and_hashed():
    lim, _ = limiter()
    assert lim.key("login", "Alice@X.com ") == lim.key("login", "alice@x.com")
    assert "alice" not in lim.key("login", "alice@x.com")


def test_reset_clears_counter():
    lim, _ = limiter()
    for _ in range(4):
        lim.check("login-acct", "a", 3, 60)
    lim.reset("login-acct", "a")
    assert lim.check("login-acct", "a", 3, 60).allowed


def test_memory_store_evicts_expired_keys_and_is_bounded():
    clock = Clock()
    store = rl.MemoryStore(clock=clock, max_keys=10)
    for i in range(10):
        store.hit(f"k{i}", 10)
    clock.t += 11
    for i in range(10, 25):
        store.hit(f"k{i}", 10)
    assert len(store._data) <= 10


def test_concurrent_hits_are_counted_exactly():
    import threading

    store = rl.MemoryStore()
    counts = []

    def worker():
        for _ in range(100):
            counts.append(store.hit("k", 60)[0])

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(counts) == list(range(1, 801))


# ---- Redis store against a fake client (the Lua script itself needs a real Redis: see CI) ---------
class FakeScript:
    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.calls = []

    def __call__(self, keys, args):
        self.calls.append((keys, args))
        return self.behaviour()


class FakeRedis:
    def __init__(self, behaviour):
        self.script = FakeScript(behaviour)
        self.deleted = []

    def register_script(self, src):
        assert "INCR" in src and "PEXPIRE" in src and "PTTL" in src
        return self.script

    def delete(self, key):
        self.deleted.append(key)

    def ping(self):
        return True


def test_redis_store_translates_script_result():
    client = FakeRedis(lambda: [3, 42_500])
    store = rl.RedisStore("redis://x", client=client)
    assert store.hit("k", 60) == (3, 42.5)
    assert client.script.calls == [(["k"], [60_000])]
    store.reset("k")
    assert client.deleted == ["k"]


def test_redis_store_maps_any_transport_error_to_backend_error():
    def boom():
        raise ConnectionError("down")

    store = rl.RedisStore("redis://x", client=FakeRedis(boom))
    try:
        store.hit("k", 60)
    except rl.RateLimitBackendError as exc:
        assert "ConnectionError" in str(exc) and "down" not in str(exc)
    else:
        raise AssertionError("expected RateLimitBackendError")


def test_limiter_propagates_backend_errors_so_callers_can_choose_fail_open_or_closed():
    def boom():
        raise TimeoutError()

    lim = rl.RateLimiter(rl.RedisStore("redis://x", client=FakeRedis(boom)))
    try:
        lim.check("s", "a", 1, 60)
    except rl.RateLimitBackendError:
        return
    raise AssertionError("expected RateLimitBackendError")


# ---- client_ip -------------------------------------------------------------------------------------
def test_forwarded_header_ignored_without_trusted_proxies():
    assert rl.client_ip("10.0.0.1", "6.6.6.6", 0) == "10.0.0.1"


def test_client_is_nth_from_right_so_spoofed_prefix_is_ignored():
    assert rl.client_ip("10.0.0.1", "1.1.1.1, 203.0.113.9", 1) == "203.0.113.9"
    assert rl.client_ip("10.0.0.1", "spoof, 203.0.113.9, 10.0.0.5", 2) == "203.0.113.9"


def test_invalid_or_missing_forwarded_values_fall_back_to_peer():
    assert rl.client_ip("10.0.0.1", "not-an-ip", 1) == "10.0.0.1"
    assert rl.client_ip("10.0.0.1", None, 1) == "10.0.0.1"
    assert rl.client_ip(None, None, 0) == "unknown"
    assert rl.client_ip("10.0.0.1", " , ", 1) == "10.0.0.1"


def test_ipv6_is_normalised():
    assert rl.client_ip("::1", "2001:DB8:0:0:0:0:0:1", 1) == "2001:db8::1"
