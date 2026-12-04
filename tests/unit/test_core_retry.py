import importlib.util
import pathlib

_spec = importlib.util.spec_from_file_location("_retry", pathlib.Path(__file__).resolve().parents[2] / "app/core/retry.py")
rt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rt)


def test_backoff_doubles_and_is_capped():
    assert [rt.retry_delay_seconds(n, 30) for n in range(1, 6)] == [30, 60, 120, 240, 480]
    assert rt.retry_delay_seconds(30, 30) == rt.MAX_BACKOFF_SECONDS


def test_zero_attempts_means_no_delay():
    assert rt.retry_delay_seconds(0) == 0.0


def test_dead_letter_threshold():
    assert not rt.is_dead(4, 5)
    assert rt.is_dead(5, 5) and rt.is_dead(6, 5)
