import os
import time
from datetime import timedelta

from app import scheduler, worker
from app.core.utils import utcnow
from app.models import WorkerHeartbeat
from app.services import worker_service
from tests.conftest import API


def test_health_worker_is_503_without_live_worker(client):
    r = client.get("/health/worker")
    assert r.status_code == 503 and r.json()["status"] == "no_live_worker"


def test_run_once_records_heartbeat_and_health_turns_green(client, db, tmp_path, monkeypatch):
    monkeypatch.setattr(worker_service.settings, "WORKER_HEARTBEAT_FILE", str(tmp_path / "hb"))
    scheduler.run_once()
    assert (tmp_path / "hb").exists()
    body = client.get("/health/worker").json()
    assert client.get("/health/worker").status_code == 200
    assert body["alive_workers"] == 1 and body["failed_reminders"] == 0


def test_stale_heartbeat_is_not_alive(client, db):
    db.add(WorkerHeartbeat(worker_id="old", started_at=utcnow(), last_beat_at=utcnow() - timedelta(hours=1), ticks=1,
                           last_delivered=0))
    db.commit()
    assert client.get("/health/worker").status_code == 503


def test_overdue_and_failed_reminders_are_reported(client, auth, db):
    from app.models import Reminder

    user_id = client.get(f"{API}/auth/me", headers=auth).json()["id"]
    now = utcnow()
    db.add_all([
        Reminder(user_id=user_id, title="overdue", remind_at=now - timedelta(hours=2)),
        Reminder(user_id=user_id, title="dead", remind_at=now - timedelta(hours=2), failed_at=now, attempts=5),
    ])
    db.add(WorkerHeartbeat(worker_id="w", started_at=now, last_beat_at=now, ticks=1, last_delivered=0))
    db.commit()
    body = client.get("/health/worker").json()
    assert body["failed_reminders"] == 1 and body["overdue_pending_reminders"] == 1


def test_heartbeat_file_freshness(tmp_path):
    f = tmp_path / "hb"
    assert worker_service.heartbeat_file_is_fresh(60, str(f)) is False  # missing
    f.touch()
    assert worker_service.heartbeat_file_is_fresh(60, str(f)) is True
    old = time.time() - 3600
    os.utime(f, (old, old))
    assert worker_service.heartbeat_file_is_fresh(60, str(f)) is False


def test_worker_healthcheck_exit_code(tmp_path, monkeypatch):
    monkeypatch.setattr(worker_service.settings, "WORKER_HEARTBEAT_FILE", str(tmp_path / "hb"))
    assert worker.healthcheck() == 1
    (tmp_path / "hb").touch()
    assert worker.healthcheck() == 0


def test_failing_processing_is_reported_and_does_not_refresh_liveness_file(db, tmp_path, monkeypatch):
    monkeypatch.setattr(worker_service.settings, "WORKER_HEARTBEAT_FILE", str(tmp_path / "hb"))

    def broken(_db):
        raise RuntimeError("db down")

    monkeypatch.setattr(scheduler, "process_due_reminders", broken)
    assert scheduler.run_once() == 0
    assert not (tmp_path / "hb").exists()  # unhealthy tick => container healthcheck will fail
    row = db.get(WorkerHeartbeat, worker_service.WORKER_ID)
    assert row is not None and row.last_error == "RuntimeError"
