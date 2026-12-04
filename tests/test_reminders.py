from datetime import datetime, timedelta, timezone

from app.models import Reminder
from app.scheduler import run_once
from app.services.reminder_service import process_due_reminders
from tests.conftest import API, future, make_application, past


def create(client, headers, **overrides):
    body = {"title": "Follow up", "remind_at": future(days=1)}
    body.update(overrides)
    return client.post(f"{API}/reminders", json=body, headers=headers)


def test_create_reminder(client, auth):
    app = make_application(client, auth)
    r = create(client, auth, message="Email the recruiter", application_id=app["id"])
    assert r.status_code == 201
    body = r.json()
    assert body["application_id"] == app["id"]
    assert body["is_completed"] is False and body["notified"] is False


def test_create_standalone_reminder(client, auth):
    r = create(client, auth)
    assert r.status_code == 201 and r.json()["application_id"] is None


def test_create_reminder_validation(client, auth):
    assert create(client, auth, title="").status_code == 422
    assert client.post(f"{API}/reminders", json={"title": "x"}, headers=auth).status_code == 422
    assert create(client, auth, remind_at="yesterday-ish").status_code == 422


def test_create_reminder_for_foreign_application(client, auth, other_auth):
    app = make_application(client, other_auth)
    assert create(client, auth, application_id=app["id"]).status_code == 404
    assert create(client, auth, application_id=987).status_code == 404


def test_list_reminders_filters_and_order(client, auth):
    app = make_application(client, auth)
    create(client, auth, title="later", remind_at=future(days=5))
    create(client, auth, title="sooner", remind_at=future(days=1), application_id=app["id"])
    done = create(client, auth, title="done", remind_at=future(days=2)).json()
    client.patch(f"{API}/reminders/{done['id']}", json={"is_completed": True}, headers=auth)

    titles = [r["title"] for r in client.get(f"{API}/reminders", headers=auth).json()]
    assert titles == ["sooner", "done", "later"]
    titles = [r["title"] for r in client.get(f"{API}/reminders", params={"is_completed": False}, headers=auth).json()]
    assert titles == ["sooner", "later"]
    titles = [r["title"] for r in client.get(f"{API}/reminders", params={"application_id": app["id"]}, headers=auth).json()]
    assert titles == ["sooner"]
    titles = [r["title"] for r in client.get(f"{API}/reminders", params={"upcoming_only": True}, headers=auth).json()]
    assert titles == ["sooner", "later"]


def test_get_update_delete_reminder(client, auth):
    rem = create(client, auth).json()
    url = f"{API}/reminders/{rem['id']}"
    assert client.get(url, headers=auth).json()["title"] == "Follow up"
    r = client.patch(url, json={"title": "Call back", "message": "ask about salary"}, headers=auth)
    assert r.json()["title"] == "Call back" and r.json()["message"] == "ask about salary"
    assert client.put(url, json={"is_completed": True}, headers=auth).json()["is_completed"] is True
    assert client.delete(url, headers=auth).status_code == 204
    assert client.get(url, headers=auth).status_code == 404


def test_update_rejects_null_required_fields(client, auth):
    rem = create(client, auth).json()
    r = client.patch(f"{API}/reminders/{rem['id']}", json={"title": None}, headers=auth)
    assert r.status_code == 422


def test_reminder_isolation(client, auth, other_auth):
    rem = create(client, auth).json()
    url = f"{API}/reminders/{rem['id']}"
    assert client.get(url, headers=other_auth).status_code == 404
    assert client.patch(url, json={"title": "x"}, headers=other_auth).status_code == 404
    assert client.delete(url, headers=other_auth).status_code == 404
    assert client.get(f"{API}/reminders", headers=other_auth).json() == []


def test_due_reminder_becomes_notification_exactly_once(client, auth):
    create(client, auth, title="Send thank-you note", message="to Dana", remind_at=past(minutes=5))
    first = client.get(f"{API}/notifications", headers=auth).json()
    assert len(first) == 1
    assert first[0]["type"] == "reminder" and first[0]["title"] == "Send thank-you note"
    assert first[0]["reminder_id"] is not None
    second = client.get(f"{API}/notifications", headers=auth).json()
    assert len(second) == 1  # not duplicated
    assert client.get(f"{API}/reminders", headers=auth).json()[0]["notified"] is True


def test_future_and_completed_reminders_are_not_delivered(client, auth):
    create(client, auth, title="future", remind_at=future(hours=2))
    done = create(client, auth, title="completed", remind_at=past(hours=1)).json()
    client.patch(f"{API}/reminders/{done['id']}", json={"is_completed": True}, headers=auth)
    assert client.get(f"{API}/notifications", headers=auth).json() == []


def test_check_due_endpoint(client, auth):
    create(client, auth, remind_at=past(minutes=1))
    create(client, auth, title="second", remind_at=past(minutes=2))
    r = client.post(f"{API}/reminders/check-due", headers=auth)
    assert r.status_code == 200 and r.json()["detail"] == "2 notification(s) created"
    assert client.post(f"{API}/reminders/check-due", headers=auth).json()["detail"] == "0 notification(s) created"


def test_rescheduled_reminder_notifies_again(client, auth):
    rem = create(client, auth, remind_at=past(minutes=5)).json()
    client.get(f"{API}/notifications", headers=auth)
    r = client.patch(f"{API}/reminders/{rem['id']}", json={"remind_at": future(hours=1)}, headers=auth)
    assert r.json()["notified"] is False


def test_notifications_only_delivered_to_owner(client, auth, other_auth):
    create(client, auth, remind_at=past(minutes=5))
    assert client.get(f"{API}/notifications", headers=other_auth).json() == []
    assert len(client.get(f"{API}/notifications", headers=auth).json()) == 1


def test_process_due_reminders_service_with_explicit_clock(client, auth, db):
    create(client, auth, remind_at=future(hours=5))
    assert process_due_reminders(db) == 0
    later = datetime.now(timezone.utc) + timedelta(hours=6)
    assert process_due_reminders(db, now=later) == 1
    assert process_due_reminders(db, now=later) == 0


def test_scheduler_run_once_delivers_for_all_users(client, auth, other_auth, db):
    create(client, auth, remind_at=past(minutes=1))
    create(client, other_auth, remind_at=past(minutes=1))
    assert run_once() == 2
    assert run_once() == 0
    db.expire_all()
    assert db.query(Reminder).filter(Reminder.notified.is_(True)).count() == 2
