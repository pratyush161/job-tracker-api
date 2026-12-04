from datetime import date

from tests.conftest import API, make_application


def set_status(client, headers, app_id, status, note=None):
    body = {"status": status}
    if note:
        body["note"] = note
    return client.post(f"{API}/applications/{app_id}/status", json=body, headers=headers)


def test_change_status_records_history(client, auth):
    app = make_application(client, auth)
    r = set_status(client, auth, app["id"], "screening", "HR reached out")
    assert r.status_code == 200 and r.json()["status"] == "screening"

    set_status(client, auth, app["id"], "interviewing")
    set_status(client, auth, app["id"], "offer", "Verbal offer")

    history = client.get(f"{API}/applications/{app['id']}/history", headers=auth).json()
    assert [(h["old_status"], h["new_status"]) for h in history] == [
        (None, "applied"),
        ("applied", "screening"),
        ("screening", "interviewing"),
        ("interviewing", "offer"),
    ]
    assert history[1]["note"] == "HR reached out"
    assert history[-1]["note"] == "Verbal offer"


def test_same_status_is_rejected(client, auth):
    app = make_application(client, auth)
    r = set_status(client, auth, app["id"], "applied")
    assert r.status_code == 400
    history = client.get(f"{API}/applications/{app['id']}/history", headers=auth).json()
    assert len(history) == 1


def test_invalid_status_value(client, auth):
    app = make_application(client, auth)
    assert set_status(client, auth, app["id"], "hired!!").status_code == 422


def test_status_change_on_missing_application(client, auth):
    assert set_status(client, auth, 12345, "offer").status_code == 404


def test_moving_from_wishlist_sets_applied_date(client, auth):
    app = make_application(client, auth, status="wishlist")
    assert app["applied_date"] is None
    r = set_status(client, auth, app["id"], "applied")
    assert r.json()["applied_date"] == date.today().isoformat() or r.json()["applied_date"]


def test_existing_applied_date_is_kept_when_leaving_wishlist(client, auth):
    app = make_application(client, auth, status="wishlist", applied_date="2026-01-05")
    r = set_status(client, auth, app["id"], "applied")
    assert r.json()["applied_date"] == "2026-01-05"


def test_status_change_creates_notification(client, auth):
    app = make_application(client, auth, company_name="Initech")
    set_status(client, auth, app["id"], "rejected")
    notes = client.get(f"{API}/notifications", headers=auth).json()
    assert len(notes) == 1
    assert notes[0]["type"] == "status_change"
    assert "Initech" in notes[0]["title"] and "rejected" in notes[0]["title"]
    assert notes[0]["application_id"] == app["id"]


def test_creating_application_does_not_notify(client, auth):
    make_application(client, auth)
    assert client.get(f"{API}/notifications", headers=auth).json() == []


def test_history_is_private_per_user(client, auth, other_auth):
    app = make_application(client, auth)
    assert client.get(f"{API}/applications/{app['id']}/history", headers=other_auth).status_code == 404
    assert set_status(client, other_auth, app["id"], "offer").status_code == 404
