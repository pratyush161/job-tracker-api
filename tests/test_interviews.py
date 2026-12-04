from datetime import datetime, timedelta, timezone

from tests.conftest import API, future, make_application, past


def schedule(client, headers, app_id, when=None, **extra):
    body = {"interview_type": "technical", "scheduled_at": when or future(days=5)}
    body.update(extra)
    return client.post(f"{API}/applications/{app_id}/interviews", json=body, headers=headers)


def iso(dt: datetime) -> str:
    return dt.isoformat()


def test_schedule_interview(client, auth):
    app = make_application(client, auth)
    r = schedule(
        client, auth, app["id"], duration_minutes=45, location="HQ", interviewer_name="Dana", meeting_link="https://meet.example/x"
    )
    assert r.status_code == 201
    body = r.json()
    assert body["application_id"] == app["id"]
    assert body["status"] == "scheduled"
    assert body["interview_type"] == "technical"
    start = datetime.fromisoformat(body["scheduled_at"])
    assert datetime.fromisoformat(body["end_time"]) - start == timedelta(minutes=45)


def test_naive_datetime_is_treated_as_utc(client, auth):
    app = make_application(client, auth)
    when = (datetime.now(timezone.utc) + timedelta(days=4)).replace(tzinfo=None).isoformat()
    r = schedule(client, auth, app["id"], when=when)
    assert r.status_code == 201
    assert datetime.fromisoformat(r.json()["scheduled_at"]).tzinfo is not None


def test_schedule_validation(client, auth):
    app = make_application(client, auth)
    assert schedule(client, auth, app["id"], duration_minutes=0).status_code == 422
    assert schedule(client, auth, app["id"], duration_minutes=2000).status_code == 422
    assert schedule(client, auth, app["id"], interview_type="karaoke").status_code == 422
    r = client.post(f"{API}/applications/{app['id']}/interviews", json={}, headers=auth)
    assert r.status_code == 422


def test_schedule_on_missing_or_foreign_application(client, auth, other_auth):
    assert schedule(client, auth, 999).status_code == 404
    app = make_application(client, auth)
    assert schedule(client, other_auth, app["id"]).status_code == 404


def test_scheduling_advances_status_to_interviewing(client, auth):
    app = make_application(client, auth)  # applied
    schedule(client, auth, app["id"])
    assert client.get(f"{API}/applications/{app['id']}", headers=auth).json()["status"] == "interviewing"
    history = client.get(f"{API}/applications/{app['id']}/history", headers=auth).json()
    assert history[-1]["new_status"] == "interviewing"
    assert history[-1]["note"] == "Interview scheduled"


def test_scheduling_does_not_change_other_statuses(client, auth):
    wishlist = make_application(client, auth, status="wishlist")
    offer = make_application(client, auth, status="offer")
    schedule(client, auth, wishlist["id"])
    schedule(client, auth, offer["id"], when=future(days=9))
    assert client.get(f"{API}/applications/{wishlist['id']}", headers=auth).json()["status"] == "wishlist"
    assert client.get(f"{API}/applications/{offer['id']}", headers=auth).json()["status"] == "offer"


def test_reminder_auto_created_for_distant_interview(client, auth):
    app = make_application(client, auth, company_name="Hooli")
    interview = schedule(client, auth, app["id"], when=future(days=5)).json()
    reminders = client.get(f"{API}/reminders", headers=auth).json()
    assert len(reminders) == 1
    r = reminders[0]
    assert r["interview_id"] == interview["id"] and r["application_id"] == app["id"]
    assert "Hooli" in r["title"]
    expected = datetime.fromisoformat(interview["scheduled_at"]) - timedelta(hours=24)
    assert abs(datetime.fromisoformat(r["remind_at"]) - expected) < timedelta(seconds=1)


def test_no_reminder_when_interview_is_within_lead_time(client, auth):
    app = make_application(client, auth)
    schedule(client, auth, app["id"], when=future(hours=3))
    assert client.get(f"{API}/reminders", headers=auth).json() == []


def test_overlapping_interviews_conflict(client, auth):
    a = make_application(client, auth, company_name="A")
    b = make_application(client, auth, company_name="B")
    start = datetime.now(timezone.utc) + timedelta(days=3)
    assert schedule(client, auth, a["id"], when=iso(start), duration_minutes=60).status_code == 201
    # starts 30 minutes in -> overlap, even though it belongs to a different application
    r = schedule(client, auth, b["id"], when=iso(start + timedelta(minutes=30)))
    assert r.status_code == 409
    # fully contained
    r = schedule(client, auth, b["id"], when=iso(start + timedelta(minutes=10)), duration_minutes=10)
    assert r.status_code == 409
    # starts earlier and runs into the existing one
    r = schedule(client, auth, b["id"], when=iso(start - timedelta(minutes=30)), duration_minutes=60)
    assert r.status_code == 409


def test_back_to_back_interviews_are_allowed(client, auth):
    a = make_application(client, auth)
    start = datetime.now(timezone.utc) + timedelta(days=3)
    assert schedule(client, auth, a["id"], when=iso(start), duration_minutes=60).status_code == 201
    r = schedule(client, auth, a["id"], when=iso(start + timedelta(minutes=60)), duration_minutes=60)
    assert r.status_code == 201


def test_other_users_do_not_conflict(client, auth, other_auth):
    a = make_application(client, auth)
    b = make_application(client, other_auth)
    when = future(days=3)
    assert schedule(client, auth, a["id"], when=when).status_code == 201
    assert schedule(client, other_auth, b["id"], when=when).status_code == 201


def test_list_interviews_for_application(client, auth):
    a = make_application(client, auth)
    b = make_application(client, auth, company_name="Other")
    schedule(client, auth, a["id"], when=future(days=3))
    schedule(client, auth, a["id"], when=future(days=6))
    schedule(client, auth, b["id"], when=future(days=9))
    r = client.get(f"{API}/applications/{a['id']}/interviews", headers=auth).json()
    assert len(r) == 2
    assert r[0]["scheduled_at"] < r[1]["scheduled_at"]


def test_list_all_interviews_with_filters(client, auth):
    a = make_application(client, auth)
    schedule(client, auth, a["id"], when=future(days=2))
    done = schedule(client, auth, a["id"], when=past(days=3)).json()
    client.patch(f"{API}/interviews/{done['id']}", json={"status": "completed"}, headers=auth)

    assert len(client.get(f"{API}/interviews", headers=auth).json()) == 2
    assert len(client.get(f"{API}/interviews", params={"upcoming_only": True}, headers=auth).json()) == 1
    assert len(client.get(f"{API}/interviews", params={"status": "completed"}, headers=auth).json()) == 1
    r = client.get(f"{API}/interviews", params={"date_from": past(days=5), "date_to": past(days=1)}, headers=auth)
    assert len(r.json()) == 1


def test_get_update_delete_interview(client, auth):
    app = make_application(client, auth)
    iv = schedule(client, auth, app["id"]).json()
    url = f"{API}/interviews/{iv['id']}"

    assert client.get(url, headers=auth).json()["id"] == iv["id"]
    r = client.patch(url, json={"location": "Room 5", "feedback": "Went well"}, headers=auth)
    assert r.status_code == 200 and r.json()["location"] == "Room 5" and r.json()["feedback"] == "Went well"
    assert client.put(url, json={"notes": "bring laptop"}, headers=auth).json()["notes"] == "bring laptop"

    assert client.delete(url, headers=auth).status_code == 204
    assert client.get(url, headers=auth).status_code == 404


def test_interview_isolation_between_users(client, auth, other_auth):
    app = make_application(client, auth)
    iv = schedule(client, auth, app["id"]).json()
    url = f"{API}/interviews/{iv['id']}"
    assert client.get(url, headers=other_auth).status_code == 404
    assert client.patch(url, json={"notes": "x"}, headers=other_auth).status_code == 404
    assert client.delete(url, headers=other_auth).status_code == 404
    assert client.get(f"{API}/interviews", headers=other_auth).json() == []


def test_reschedule_moves_reminder_and_checks_conflicts(client, auth):
    a = make_application(client, auth)
    first = schedule(client, auth, a["id"], when=future(days=5)).json()
    second = schedule(client, auth, a["id"], when=future(days=8)).json()

    # rescheduling onto the other interview's slot is rejected
    r = client.patch(f"{API}/interviews/{second['id']}", json={"scheduled_at": first["scheduled_at"]}, headers=auth)
    assert r.status_code == 409

    # a valid reschedule moves the linked reminder too
    new_time = future(days=12)
    r = client.patch(f"{API}/interviews/{second['id']}", json={"scheduled_at": new_time}, headers=auth)
    assert r.status_code == 200
    reminders = {x["interview_id"]: x for x in client.get(f"{API}/reminders", headers=auth).json()}
    expected = datetime.fromisoformat(r.json()["scheduled_at"]) - timedelta(hours=24)
    assert abs(datetime.fromisoformat(reminders[second["id"]]["remind_at"]) - expected) < timedelta(seconds=1)


def test_updating_own_slot_does_not_conflict_with_itself(client, auth):
    a = make_application(client, auth)
    iv = schedule(client, auth, a["id"], when=future(days=5), duration_minutes=60).json()
    r = client.patch(f"{API}/interviews/{iv['id']}", json={"duration_minutes": 90}, headers=auth)
    assert r.status_code == 200


def test_cancel_removes_reminder_frees_slot_and_notifies(client, auth):
    a = make_application(client, auth)
    when = future(days=5)
    iv = schedule(client, auth, a["id"], when=when).json()
    assert len(client.get(f"{API}/reminders", headers=auth).json()) == 1

    r = client.patch(f"{API}/interviews/{iv['id']}", json={"status": "cancelled"}, headers=auth)
    assert r.json()["status"] == "cancelled"
    assert client.get(f"{API}/reminders", headers=auth).json() == []
    assert schedule(client, auth, a["id"], when=when).status_code == 201  # slot is free again
    titles = [n["title"] for n in client.get(f"{API}/notifications", headers=auth).json()]
    assert any("cancelled" in t for t in titles)


def test_complete_interview_removes_pending_reminder(client, auth):
    a = make_application(client, auth)
    iv = schedule(client, auth, a["id"], when=future(days=5)).json()
    client.patch(f"{API}/interviews/{iv['id']}", json={"status": "completed"}, headers=auth)
    assert client.get(f"{API}/reminders", headers=auth).json() == []


def test_update_rejects_null_required_fields(client, auth):
    a = make_application(client, auth)
    iv = schedule(client, auth, a["id"]).json()
    r = client.patch(f"{API}/interviews/{iv['id']}", json={"scheduled_at": None}, headers=auth)
    assert r.status_code == 422


def test_scheduling_creates_notification(client, auth):
    a = make_application(client, auth, company_name="Umbrella")
    schedule(client, auth, a["id"])
    notes = client.get(f"{API}/notifications", headers=auth).json()
    kinds = {n["type"] for n in notes}
    assert "interview" in kinds
    assert any("Umbrella" in n["title"] for n in notes)


def test_deleting_interview_removes_its_reminder(client, auth):
    a = make_application(client, auth)
    iv = schedule(client, auth, a["id"], when=future(days=5)).json()
    client.delete(f"{API}/interviews/{iv['id']}", headers=auth)
    assert client.get(f"{API}/reminders", headers=auth).json() == []
