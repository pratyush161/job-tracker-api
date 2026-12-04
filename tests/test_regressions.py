"""One regression test per bug found during the audit (see AUDIT.md for the numbered list)."""
from datetime import datetime, timedelta, timezone

import pytest

from tests.conftest import API, future, make_application, past


def get_app(client, auth, app_id):
    return client.get(f"{API}/applications/{app_id}", headers=auth).json()


def history(client, auth, app_id):
    return client.get(f"{API}/applications/{app_id}/history", headers=auth).json()


# ---------------------------------------------------------------- validation (whitespace, currency, ranges)
@pytest.mark.parametrize("field", ["company_name", "job_title"])
def test_patch_rejects_whitespace_only_required_fields(client, auth, field):
    app_ = make_application(client, auth)
    r = client.patch(f"{API}/applications/{app_['id']}", json={field: "    "}, headers=auth)
    assert r.status_code == 422
    assert get_app(client, auth, app_["id"])[field] == app_[field]


def test_create_rejects_whitespace_only_required_fields(client, auth):
    assert client.post(f"{API}/applications", json={"company_name": " \t ", "job_title": "x"}, headers=auth).status_code == 422
    assert client.post(f"{API}/reminders", json={"title": "   ", "remind_at": future(days=1)}, headers=auth).status_code == 422


def test_required_strings_are_stripped_on_update(client, auth):
    app_ = make_application(client, auth)
    r = client.patch(f"{API}/applications/{app_['id']}", json={"company_name": "  Initech  "}, headers=auth)
    assert r.json()["company_name"] == "Initech"


def test_blank_optional_text_becomes_null(client, auth):
    app_ = make_application(client, auth, notes="keep", location="Pune")
    r = client.patch(f"{API}/applications/{app_['id']}", json={"notes": "   ", "location": ""}, headers=auth)
    assert r.json()["notes"] is None and r.json()["location"] is None
    assert make_application(client, auth, source="   ")["source"] is None


@pytest.mark.parametrize("bad", ["123", "US", "USDD", "€€€", "U$D", " ", ""])
def test_currency_must_be_three_letters(client, auth, bad):
    r = client.post(f"{API}/applications", json={"company_name": "A", "job_title": "B", "currency": bad}, headers=auth)
    assert r.status_code == 422
    app_ = make_application(client, auth)
    assert client.patch(f"{API}/applications/{app_['id']}", json={"currency": bad}, headers=auth).status_code == 422


def test_currency_is_normalised_to_uppercase(client, auth):
    assert make_application(client, auth, currency=" inr ")["currency"] == "INR"
    app_ = make_application(client, auth)
    assert client.patch(f"{API}/applications/{app_['id']}", json={"currency": "gbp"}, headers=auth).json()["currency"] == "GBP"


def test_salary_values_beyond_database_integer_range_rejected(client, auth):
    big = 2_147_483_648
    assert client.post(f"{API}/applications", json={"company_name": "A", "job_title": "B", "salary_max": big}, headers=auth).status_code == 422
    app_ = make_application(client, auth)
    assert client.patch(f"{API}/applications/{app_['id']}", json={"salary_min": big}, headers=auth).status_code == 422


def test_future_applied_date_rejected(client, auth):
    far = (datetime.now(timezone.utc) + timedelta(days=30)).date().isoformat()
    assert client.post(f"{API}/applications", json={"company_name": "A", "job_title": "B", "applied_date": far}, headers=auth).status_code == 422
    assert client.post(f"{API}/applications", json={"company_name": "A", "job_title": "B", "applied_date": "not-a-date"}, headers=auth).status_code == 422


def test_out_of_range_ids_and_paging_return_422_not_500(client, auth):
    huge = 99_999_999_999
    for path in [f"/applications/{huge}", f"/interviews/{huge}", f"/reminders/{huge}", f"/applications/{huge}/history",
                 "/applications/0", "/applications/-1"]:
        assert client.get(f"{API}{path}", headers=auth).status_code == 422, path
    assert client.delete(f"{API}/notifications/{huge}", headers=auth).status_code == 422
    assert client.get(f"{API}/applications", params={"page": 10**12}, headers=auth).status_code == 422
    assert client.get(f"{API}/applications", params={"q": "x" * 101}, headers=auth).status_code == 422
    r = client.post(f"{API}/reminders", json={"title": "t", "remind_at": future(days=1), "application_id": huge}, headers=auth)
    assert r.status_code == 422


def test_unreasonable_datetimes_rejected(client, auth):
    app_ = make_application(client, auth)
    for when in ["9999-12-31T23:59:59Z", "0001-01-01T00:00:00Z", "1999-01-01T00:00:00Z"]:
        r = client.post(f"{API}/applications/{app_['id']}/interviews", json={"scheduled_at": when}, headers=auth)
        assert r.status_code == 422, when
        r = client.post(f"{API}/reminders", json={"title": "x", "remind_at": when}, headers=auth)
        assert r.status_code == 422, when


# ---------------------------------------------------------------- PATCH vs dedicated status endpoint
def test_patch_with_unchanged_status_is_rejected_like_status_endpoint(client, auth):
    app_ = make_application(client, auth)
    via_patch = client.patch(f"{API}/applications/{app_['id']}", json={"status": "applied"}, headers=auth)
    via_endpoint = client.post(f"{API}/applications/{app_['id']}/status", json={"status": "applied"}, headers=auth)
    assert via_patch.status_code == via_endpoint.status_code == 400
    assert len(history(client, auth, app_["id"])) == 1  # no phantom history rows


def test_rejected_patch_changes_nothing(client, auth):
    app_ = make_application(client, auth, notes="original")
    r = client.patch(f"{API}/applications/{app_['id']}", json={"notes": "changed", "status": "applied"}, headers=auth)
    assert r.status_code == 400
    assert get_app(client, auth, app_["id"])["notes"] == "original"


def test_patch_field_and_status_change_are_atomic_and_logged_once(client, auth):
    app_ = make_application(client, auth)
    r = client.patch(f"{API}/applications/{app_['id']}", json={"notes": "call booked", "status": "screening", "status_note": "HR"}, headers=auth)
    assert r.status_code == 200 and r.json()["notes"] == "call booked"
    h = history(client, auth, app_["id"])
    assert [(x["old_status"], x["new_status"]) for x in h] == [(None, "applied"), ("applied", "screening")]
    notes = [n for n in client.get(f"{API}/notifications", headers=auth).json() if n["type"] == "status_change"]
    assert len(notes) == 1


def test_patch_without_status_leaves_history_untouched(client, auth):
    app_ = make_application(client, auth)
    client.patch(f"{API}/applications/{app_['id']}", json={"notes": "x"}, headers=auth)
    assert len(history(client, auth, app_["id"])) == 1


# ---------------------------------------------------------------- interview <-> reminder synchronisation
def sched(client, auth, app_id, when, **extra):
    r = client.post(f"{API}/applications/{app_id}/interviews", json={"scheduled_at": when, **extra}, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


def only_reminder(client, auth):
    items = client.get(f"{API}/reminders", headers=auth).json()
    assert len(items) == 1
    return items[0]


def test_editing_notes_or_location_does_not_reopen_completed_reminder(client, auth):
    app_ = make_application(client, auth)
    iv = sched(client, auth, app_["id"], future(days=5))
    rem = only_reminder(client, auth)
    client.patch(f"{API}/reminders/{rem['id']}", json={"is_completed": True}, headers=auth)

    for change in ({"notes": "bring laptop"}, {"location": "Room 4"}, {"feedback": "ok"}, {"interviewer_name": "Dana"}):
        assert client.patch(f"{API}/interviews/{iv['id']}", json=change, headers=auth).status_code == 200
        after = only_reminder(client, auth)
        assert after["is_completed"] is True, change
        assert after["remind_at"] == rem["remind_at"] and after["notified"] is False


def test_editing_duration_keeps_reminder_state(client, auth):
    app_ = make_application(client, auth)
    iv = sched(client, auth, app_["id"], future(days=5))
    rem = only_reminder(client, auth)
    client.patch(f"{API}/reminders/{rem['id']}", json={"is_completed": True}, headers=auth)
    client.patch(f"{API}/interviews/{iv['id']}", json={"duration_minutes": 90}, headers=auth)
    assert only_reminder(client, auth)["is_completed"] is True


def test_editing_notes_after_heads_up_reminder_fired_does_not_delete_it(client, auth, monkeypatch):
    from app.services import interview_service

    app_ = make_application(client, auth)
    iv = sched(client, auth, app_["id"], future(days=3))  # reminder at +2 days
    rem = only_reminder(client, auth)
    client.get(f"{API}/notifications", headers=auth)
    # time passes: the reminder time (+2d) is now in the past
    monkeypatch.setattr(interview_service, "utcnow", lambda: datetime.now(timezone.utc) + timedelta(days=2, hours=12))
    assert client.patch(f"{API}/interviews/{iv['id']}", json={"notes": "late edit"}, headers=auth).status_code == 200
    assert only_reminder(client, auth)["id"] == rem["id"]


def test_genuine_reschedule_rearms_reminder(client, auth):
    app_ = make_application(client, auth)
    iv = sched(client, auth, app_["id"], future(days=5))
    rem = only_reminder(client, auth)
    client.patch(f"{API}/reminders/{rem['id']}", json={"is_completed": True}, headers=auth)
    client.patch(f"{API}/interviews/{iv['id']}", json={"scheduled_at": future(days=9)}, headers=auth)
    after = only_reminder(client, auth)
    assert after["is_completed"] is False and after["notified"] is False and after["remind_at"] != rem["remind_at"]


def test_reschedule_into_lead_time_removes_reminder(client, auth):
    app_ = make_application(client, auth)
    iv = sched(client, auth, app_["id"], future(days=5))
    client.patch(f"{API}/interviews/{iv['id']}", json={"scheduled_at": future(hours=2)}, headers=auth)
    assert client.get(f"{API}/reminders", headers=auth).json() == []


def test_cancel_then_reschedule_gets_exactly_one_reminder(client, auth):
    app_ = make_application(client, auth)
    iv = sched(client, auth, app_["id"], future(days=5))
    client.patch(f"{API}/interviews/{iv['id']}", json={"status": "cancelled"}, headers=auth)
    assert client.get(f"{API}/reminders", headers=auth).json() == []
    client.patch(f"{API}/interviews/{iv['id']}", json={"status": "scheduled"}, headers=auth)
    only_reminder(client, auth)


def test_cancelling_twice_notifies_once(client, auth):
    app_ = make_application(client, auth)
    iv = sched(client, auth, app_["id"], future(days=5))
    client.patch(f"{API}/interviews/{iv['id']}", json={"status": "cancelled"}, headers=auth)
    client.patch(f"{API}/interviews/{iv['id']}", json={"status": "cancelled", "notes": "again"}, headers=auth)
    cancelled = [n for n in client.get(f"{API}/notifications", headers=auth).json() if "cancelled" in n["title"]]
    assert len(cancelled) == 1


def test_cancelled_interview_does_not_block_reactivation_conflicts(client, auth):
    a = make_application(client, auth)
    when = future(days=6)
    first = sched(client, auth, a["id"], when)
    client.patch(f"{API}/interviews/{first['id']}", json={"status": "cancelled"}, headers=auth)
    second = sched(client, auth, a["id"], when)
    r = client.patch(f"{API}/interviews/{first['id']}", json={"status": "scheduled"}, headers=auth)
    assert r.status_code == 409  # slot is taken again
    assert second["id"] != first["id"]


# ---------------------------------------------------------------- dashboard: currencies
def test_salary_statistics_are_reported_per_currency(client, auth):
    make_application(client, auth, currency="EUR", salary_min=100, salary_max=120)
    make_application(client, auth, currency="EUR", salary_min=200, salary_max=220)
    make_application(client, auth, currency="INR", salary_min=1_000_000, salary_max=1_200_000)
    make_application(client, auth, currency="USD")  # no salary: must not appear / skew anything
    make_application(client, auth, currency="GBP", salary_min=50)  # only a lower bound
    stats = client.get(f"{API}/dashboard/statistics", headers=auth).json()
    assert "average_salary_min" not in stats and "average_salary_max" not in stats
    assert stats["salary_by_currency"] == [
        {"currency": "EUR", "applications": 2, "average_min": 150.0, "average_max": 170.0},
        {"currency": "GBP", "applications": 1, "average_min": 50.0, "average_max": None},
        {"currency": "INR", "applications": 1, "average_min": 1_000_000.0, "average_max": 1_200_000.0},
    ]


def test_salary_statistics_do_not_leak_across_users(client, auth, other_auth):
    make_application(client, auth, currency="EUR", salary_min=100, salary_max=120)
    assert client.get(f"{API}/dashboard/statistics", headers=other_auth).json()["salary_by_currency"] == []


def test_timeline_date_window_boundaries(client, auth):
    today = datetime.now(timezone.utc).date()
    first_of_month = today.replace(day=1)
    last_month_end = first_of_month - timedelta(days=1)
    make_application(client, auth, applied_date=first_of_month.isoformat())
    make_application(client, auth, applied_date=last_month_end.isoformat())
    pts = client.get(f"{API}/dashboard/timeline", params={"months": 1}, headers=auth).json()
    assert pts == [{"month": f"{today.year:04d}-{today.month:02d}", "applications": 1}]
    pts2 = client.get(f"{API}/dashboard/timeline", params={"months": 2}, headers=auth).json()
    assert [p["applications"] for p in pts2] == [1, 1]


# ---------------------------------------------------------------- reminders: delivery guarantees (SQLite-safe)
def test_double_processing_creates_one_notification(client, auth, db):
    from app.services.reminder_service import process_due_reminders

    client.post(f"{API}/reminders", json={"title": "x", "remind_at": past(minutes=1)}, headers=auth)
    assert process_due_reminders(db) == 1
    assert process_due_reminders(db) == 0
    assert len(client.get(f"{API}/notifications", headers=auth).json()) == 1


def test_existing_dedupe_key_blocks_duplicate_and_heals_flag(client, auth, db):
    from app.models import Notification, Reminder
    from app.services.reminder_service import process_due_reminders

    rem = client.post(f"{API}/reminders", json={"title": "x", "remind_at": past(minutes=1)}, headers=auth).json()
    row = db.get(Reminder, rem["id"])
    db.add(Notification(user_id=row.user_id, title="already sent", dedupe_key=f"reminder:{row.id}:{row.remind_at.isoformat()}"))
    db.commit()
    assert process_due_reminders(db) == 0
    db.expire_all()
    assert db.get(Reminder, rem["id"]).notified is True
    assert db.query(Notification).count() == 1
    assert process_due_reminders(db) == 0  # healed: not retried forever


def test_failed_delivery_is_not_marked_done_and_is_retried(client, auth, db, monkeypatch):
    from app.models import Notification, Reminder
    from app.services import reminder_service

    ids = {t: client.post(f"{API}/reminders", json={"title": t, "remind_at": past(minutes=5)}, headers=auth).json()["id"]
           for t in ("ok1", "boom", "ok2")}
    real = reminder_service.add_notification

    def flaky(db_, **kw):
        if kw["title"] == "boom":
            raise RuntimeError("simulated failure")
        return real(db_, **kw)

    monkeypatch.setattr(reminder_service, "add_notification", flaky)
    assert reminder_service.process_due_reminders(db) == 2  # the others are not blocked
    db.expire_all()
    assert db.get(Reminder, ids["boom"]).notified is False  # NOT marked processed
    assert db.query(Notification).count() == 2

    monkeypatch.setattr(reminder_service, "add_notification", real)
    assert reminder_service.process_due_reminders(db) == 1  # retried successfully
    assert db.query(Notification).count() == 3


def test_rescheduled_reminder_produces_a_second_distinct_notification(client, auth, db):
    from app.services.reminder_service import process_due_reminders

    rem = client.post(f"{API}/reminders", json={"title": "x", "remind_at": past(hours=2)}, headers=auth).json()
    assert process_due_reminders(db) == 1
    client.patch(f"{API}/reminders/{rem['id']}", json={"remind_at": past(hours=1)}, headers=auth)
    assert process_due_reminders(db) == 1  # new remind_at => new dedupe key
    assert len(client.get(f"{API}/notifications", headers=auth).json()) == 2


def test_batching_processes_everything(client, auth, db):
    from app.services.reminder_service import process_due_reminders

    for i in range(7):
        client.post(f"{API}/reminders", json={"title": f"r{i}", "remind_at": past(minutes=i + 1)}, headers=auth)
    assert process_due_reminders(db, batch_size=3) == 7
    assert process_due_reminders(db, batch_size=3) == 0
