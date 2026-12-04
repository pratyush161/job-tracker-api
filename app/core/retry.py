"""Retry/backoff policy for reminder delivery (pure functions)."""
from __future__ import annotations

MAX_BACKOFF_SECONDS = 3600


def retry_delay_seconds(attempts: int, base_seconds: float = 30.0, cap_seconds: float = MAX_BACKOFF_SECONDS) -> float:
    """Exponential backoff: base * 2**(attempts-1), capped. ``attempts`` counts failures so far (>= 1)."""
    if attempts < 1:
        return 0.0
    return float(min(base_seconds * (2 ** (attempts - 1)), cap_seconds))


def is_dead(attempts: int, max_attempts: int) -> bool:
    """True once a job has failed often enough that it must stop being retried automatically."""
    return attempts >= max_attempts
