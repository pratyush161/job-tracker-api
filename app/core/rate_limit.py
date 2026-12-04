"""Distributed rate limiting (framework-independent core).

Design
------
* Fixed-window counters kept in a shared store, so every API replica sees the same numbers.
* ``RedisStore`` is the production backend: one atomic Lua call (INCR + PEXPIRE + PTTL), no race
  between "count" and "set expiry", and a key that somehow lost its TTL heals itself.
* ``MemoryStore`` is only for development/tests (it is per-process and therefore NOT distributed);
  the configuration refuses to use it in production.
* Identifiers (IP addresses, e-mail addresses) are SHA-256 hashed before they become store keys, so
  Redis never contains personal data and key length is bounded.

This module imports nothing from the web framework or the database layer.
"""
from __future__ import annotations

import hashlib
import ipaddress
import threading
import time
from collections.abc import Callable
from typing import NamedTuple, Protocol


class RateLimitBackendError(Exception):
    """The shared store could not be reached / answered with an error."""


class Decision(NamedTuple):
    allowed: bool
    limit: int
    remaining: int
    retry_after: int  # seconds until the window resets (only meaningful when not allowed)


class Store(Protocol):
    def hit(self, key: str, window_seconds: int) -> tuple[int, float]:
        """Count one hit. Returns (hits in the current window incl. this one, seconds left in window)."""

    def reset(self, key: str) -> None: ...


class MemoryStore:
    """Process-local store (development / tests only)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, max_keys: int = 100_000):
        self._clock = clock
        self._max_keys = max_keys
        self._data: dict[str, tuple[int, float]] = {}  # key -> (count, window_ends_at)
        self._lock = threading.Lock()

    def hit(self, key: str, window_seconds: int) -> tuple[int, float]:
        now = self._clock()
        with self._lock:
            count, ends = self._data.get(key, (0, 0.0))
            if ends <= now:
                count, ends = 0, now + window_seconds
            count += 1
            self._data[key] = (count, ends)
            if len(self._data) > self._max_keys:
                self._evict(now)
            return count, max(ends - now, 0.0)

    def reset(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def _evict(self, now: float) -> None:
        for k in [k for k, (_, ends) in self._data.items() if ends <= now]:
            del self._data[k]
        if len(self._data) > self._max_keys:  # still too many live keys: drop the oldest windows
            for k, _ in sorted(self._data.items(), key=lambda kv: kv[1][1])[: len(self._data) - self._max_keys]:
                del self._data[k]


_LUA_HIT = """
local c = redis.call('INCR', KEYS[1])
local ttl = redis.call('PTTL', KEYS[1])
if c == 1 or ttl < 0 then
  redis.call('PEXPIRE', KEYS[1], ARGV[1])
  ttl = tonumber(ARGV[1])
end
return {c, ttl}
"""


class RedisStore:
    """Redis-backed store, shared by all replicas."""

    def __init__(self, url: str, timeout: float = 0.5, client=None):
        if client is None:
            import redis  # imported lazily so the module works without the package installed

            client = redis.Redis.from_url(
                url, socket_timeout=timeout, socket_connect_timeout=timeout, decode_responses=False
            )
        self._client = client
        self._script = client.register_script(_LUA_HIT)

    def hit(self, key: str, window_seconds: int) -> tuple[int, float]:
        try:
            count, ttl_ms = self._script(keys=[key], args=[window_seconds * 1000])
        except Exception as exc:  # redis.exceptions.RedisError and anything the transport raises
            raise RateLimitBackendError(type(exc).__name__) from exc
        return int(count), max(int(ttl_ms), 0) / 1000.0

    def reset(self, key: str) -> None:
        try:
            self._client.delete(key)
        except Exception as exc:
            raise RateLimitBackendError(type(exc).__name__) from exc

    def ping(self) -> bool:
        try:
            return bool(self._client.ping())
        except Exception:
            return False


def hash_identifier(value: str) -> str:
    return hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()[:32]


class RateLimiter:
    def __init__(self, store: Store, prefix: str = "jt:rl"):
        self.store = store
        self.prefix = prefix

    def key(self, scope: str, identifier: str) -> str:
        return f"{self.prefix}:{scope}:{hash_identifier(identifier)}"

    def check(self, scope: str, identifier: str, limit: int, window_seconds: int) -> Decision:
        count, ttl = self.store.hit(self.key(scope, identifier), window_seconds)
        retry = max(int(ttl + 0.999), 1)
        return Decision(count <= limit, limit, max(limit - count, 0), retry)

    def reset(self, scope: str, identifier: str) -> None:
        self.store.reset(self.key(scope, identifier))


def client_ip(peer: str | None, forwarded_for: str | None, trusted_proxies: int) -> str:
    """Best-effort client address.

    ``X-Forwarded-For`` is attacker-controlled unless the app sits behind a known number of trusted
    proxies. With ``trusted_proxies == N`` the client is the N-th entry from the *right* (each trusted
    proxy appends the address it received the request from). With 0 the header is ignored entirely.
    """
    fallback = peer or "unknown"
    if trusted_proxies <= 0 or not forwarded_for:
        return fallback
    hops = [h.strip() for h in forwarded_for.split(",") if h.strip()]
    if not hops:
        return fallback
    candidate = hops[-trusted_proxies] if len(hops) >= trusted_proxies else hops[0]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return fallback
