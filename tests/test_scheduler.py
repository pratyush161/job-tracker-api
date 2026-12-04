import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app import scheduler


def test_loop_runs_repeatedly_and_stops_gracefully(monkeypatch):
    calls = []
    monkeypatch.setattr(scheduler, "run_once", lambda: calls.append(time.monotonic()) or 0)

    async def go():
        stop = asyncio.Event()
        task = asyncio.create_task(scheduler.scheduler_loop(0.05, stop))
        await asyncio.sleep(0.3)
        started = time.monotonic()
        stop.set()
        await asyncio.wait_for(task, timeout=2)
        return time.monotonic() - started

    shutdown_time = asyncio.run(go())
    assert len(calls) >= 3
    assert shutdown_time < 1.0  # does not wait for a full interval


def test_loop_survives_failing_ticks_and_logs_them(monkeypatch, caplog):
    attempts = {"n": 0}

    def flaky():
        attempts["n"] += 1
        if attempts["n"] <= 2:
            raise RuntimeError("tick exploded")
        return 0

    monkeypatch.setattr(scheduler, "run_once", flaky)

    async def go():
        stop = asyncio.Event()
        task = asyncio.create_task(scheduler.scheduler_loop(0.02, stop))
        await asyncio.sleep(0.3)
        stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(go())
    assert attempts["n"] >= 3
    assert "Scheduler tick failed" in caplog.text


def test_loop_does_not_start_when_already_stopped(monkeypatch):
    calls = []
    monkeypatch.setattr(scheduler, "run_once", lambda: calls.append(1) or 0)

    async def go():
        stop = asyncio.Event()
        stop.set()
        await scheduler.scheduler_loop(0.01, stop)

    asyncio.run(go())
    assert calls == []


def test_run_once_delivers_due_reminders(client, auth, db):
    from tests.conftest import API, past

    client.post(f"{API}/reminders", json={"title": "x", "remind_at": past(minutes=1)}, headers=auth)
    assert scheduler.run_once() == 1
    assert scheduler.run_once() == 0


def test_app_lifespan_with_embedded_scheduler_starts_and_stops(monkeypatch):
    from app.core.config import settings
    from app.main import app

    ticks = []
    monkeypatch.setattr(scheduler, "run_once", lambda: ticks.append(1) or 0)
    monkeypatch.setattr(settings, "ENABLE_SCHEDULER", True)
    monkeypatch.setattr(settings, "SCHEDULER_INTERVAL_SECONDS", 0.05)
    with TestClient(app) as c:
        time.sleep(0.25)
        assert c.get("/health").status_code == 200
    assert len(ticks) >= 2
    n = len(ticks)
    time.sleep(0.2)
    assert len(ticks) == n  # nothing runs after shutdown


def test_lifespan_refuses_unmigrated_schema_when_not_auto_creating(monkeypatch):
    import app.main as main

    monkeypatch.setattr(main.settings, "AUTO_CREATE_TABLES", False)
    monkeypatch.setattr(main, "is_up_to_date", lambda: False)
    with pytest.raises(RuntimeError, match="not at the latest migration"):
        with TestClient(main.app):
            pass


def test_lifespan_does_not_create_tables_in_migration_mode(monkeypatch):
    import app.main as main

    created = []
    monkeypatch.setattr(main.settings, "AUTO_CREATE_TABLES", False)
    monkeypatch.setattr(main.settings, "ENABLE_SCHEDULER", False)
    monkeypatch.setattr(main, "is_up_to_date", lambda: True)
    monkeypatch.setattr(main, "init_db", lambda: created.append(1))
    with TestClient(main.app):
        pass
    assert created == []  # create_all is never a substitute for migrations
