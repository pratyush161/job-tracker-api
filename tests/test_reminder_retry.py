"""Retry with backoff, dead-lettering and recovery (regression tests for 'a failing reminder is retried forever')."""
from datetime import datetime, timedelta, timezone


from app.core.config import settings
from app.models import Notification, Reminder
from app.services import reminder_service
from app.services.reminder_service import process_due_reminders
from tests.conftest import API, future


def make_reminder(client, auth, **overrides):
    body = {"title": "Follow up", "remind_at": future(hours=1)}
    body.update(overrides)
    r = client.post(f"{API}/reminders", json=body, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


def boom(*_a, **_k):
    raise RuntimeError("secret internal detail: password=hunter2")


def test_failed_delivery_is_retried_with_backoff_and_never_marked_notified(client, auth, db, monkeypatch):
    rem = make_reminder(client, auth)
    later = datetime.now(timezone.utc) + timedelta(hours=2)
    monkeypatch.setattr(reminder_service, "add_notification", boom)

    assert process_due_reminders(db, now=later) == 0
    row = db.get(Reminder, rem["id"])
    db.refresh(row)
    assert row.attempts == 1 and row.notified is False and row.failed_at is None
    assert row.last_error == "RuntimeError"  # class name only: never the message
    assert "hunter2" not in (row.last_error or "")
    assert row.next_attempt_at > later

    # still inside the backoff window => not attempted again
    assert process_due_reminders(db, now=later + timedelta(seconds=1)) == 0
    db.refresh(row)
    assert row.attempts == 1


def test_reminder_recovers_when_the_failure_clears(client, auth, db, monkeypatch):
    rem = make_reminder(client, auth)
    later = datetime.now(timezone.utc) + timedelta(hours=2)
    with monkeypatch.context() as m:
        m.setattr(reminder_service, "add_notification", boom)
        process_due_reminders(db, now=later)
    after_backoff = later + timedelta(seconds=settings.REMINDER_RETRY_BASE_SECONDS + 1)
    assert process_due_reminders(db, now=after_backoff) == 1
    assert db.query(Notification).filter_by(reminder_id=rem["id"]).count() == 1
    assert process_due_reminders(db, now=after_backoff + timedelta(days=1)) == 0  # and exactly once


def test_dead_letter_after_max_attempts_and_visible_in_api(client, auth, db, monkeypatch):
    rem = make_reminder(client, auth)
    monkeypatch.setattr(reminder_service, "add_notification", boom)
    t = datetime.now(timezone.utc) + timedelta(hours=2)
    for _ in range(settings.REMINDER_MAX_ATTEMPTS):
        process_due_reminders(db, now=t)
        t += timedelta(hours=2)  # beyond any backoff
    row = db.get(Reminder, rem["id"])
    db.refresh(row)
    assert row.attempts == settings.REMINDER_MAX_ATTEMPTS and row.failed_at is not None
    assert process_due_reminders(db, now=t + timedelta(days=30)) == 0  # dead-lettered: no more automatic retries
    body = client.get(f"{API}/reminders/{rem['id']}", headers=auth).json()
    assert body["failed_at"] is not None and body["attempts"] == settings.REMINDER_MAX_ATTEMPTS
    assert "last_error" not in body


def test_rescheduling_a_dead_lettered_reminder_rearms_it(client, auth, db, monkeypatch):
    rem = make_reminder(client, auth)
    with monkeypatch.context() as m:
        m.setattr(reminder_service, "add_notification", boom)
        t = datetime.now(timezone.utc) + timedelta(hours=2)
        for _ in range(settings.REMINDER_MAX_ATTEMPTS):
            process_due_reminders(db, now=t)
            t += timedelta(hours=2)
    r = client.patch(f"{API}/reminders/{rem['id']}", json={"remind_at": future(hours=3)}, headers=auth)
    assert r.status_code == 200 and r.json()["failed_at"] is None and r.json()["attempts"] == 0
    assert process_due_reminders(db, now=datetime.now(timezone.utc) + timedelta(hours=4)) == 1


def test_completed_reminder_is_never_delivered_even_if_overdue(client, auth, db):
    rem = make_reminder(client, auth)
    client.patch(f"{API}/reminders/{rem['id']}", json={"is_completed": True}, headers=auth)
    assert process_due_reminders(db, now=datetime.now(timezone.utc) + timedelta(days=2)) == 0


def test_unrecordable_failure_leaves_reminder_recoverable(client, auth, db, monkeypatch):
    """Simulates the database failing during delivery *and* while recording the failure."""
    rem = make_reminder(client, auth)
    later = datetime.now(timezone.utc) + timedelta(hours=2)
    with monkeypatch.context() as m:
        m.setattr(reminder_service, "add_notification", boom)
        m.setattr(reminder_service, "_record_failure", lambda *a, **k: None)
        assert process_due_reminders(db, now=later) == 0
    row = db.get(Reminder, rem["id"])
    db.refresh(row)
    assert row.notified is False and row.attempts == 0
    assert process_due_reminders(db, now=later) == 1  # next tick delivers it
