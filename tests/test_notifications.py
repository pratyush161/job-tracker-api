from tests.conftest import API, make_application


def make_notifications(client, headers, n=3):
    """Status changes generate notifications; create n of them."""
    app = make_application(client, headers)
    for status in ["screening", "interviewing", "offer", "accepted"][:n]:
        client.post(f"{API}/applications/{app['id']}/status", json={"status": status}, headers=headers)
    return app


def test_list_newest_first(client, auth):
    make_notifications(client, auth, 3)
    notes = client.get(f"{API}/notifications", headers=auth).json()
    assert len(notes) == 3
    assert "offer" in notes[0]["title"]
    assert all(n["is_read"] is False for n in notes)


def test_unread_count_and_mark_read(client, auth):
    make_notifications(client, auth, 3)
    assert client.get(f"{API}/notifications/unread-count", headers=auth).json() == {"unread": 3}

    first = client.get(f"{API}/notifications", headers=auth).json()[0]
    r = client.patch(f"{API}/notifications/{first['id']}/read", headers=auth)
    assert r.status_code == 200 and r.json()["is_read"] is True
    assert client.get(f"{API}/notifications/unread-count", headers=auth).json() == {"unread": 2}

    unread = client.get(f"{API}/notifications", params={"unread_only": True}, headers=auth).json()
    assert len(unread) == 2 and first["id"] not in {n["id"] for n in unread}


def test_mark_all_read(client, auth):
    make_notifications(client, auth, 3)
    r = client.post(f"{API}/notifications/read-all", headers=auth)
    assert r.json()["detail"] == "3 notification(s) marked as read"
    assert client.get(f"{API}/notifications/unread-count", headers=auth).json() == {"unread": 0}
    assert client.post(f"{API}/notifications/read-all", headers=auth).json()["detail"].startswith("0 ")


def test_delete_notification(client, auth):
    make_notifications(client, auth, 2)
    first = client.get(f"{API}/notifications", headers=auth).json()[0]
    assert client.delete(f"{API}/notifications/{first['id']}", headers=auth).status_code == 204
    assert len(client.get(f"{API}/notifications", headers=auth).json()) == 1
    assert client.delete(f"{API}/notifications/{first['id']}", headers=auth).status_code == 404


def test_pagination(client, auth):
    make_notifications(client, auth, 4)
    page = client.get(f"{API}/notifications", params={"limit": 2, "offset": 2}, headers=auth).json()
    assert len(page) == 2
    assert client.get(f"{API}/notifications", params={"limit": 0}, headers=auth).status_code == 422


def test_notification_isolation(client, auth, other_auth):
    make_notifications(client, auth, 1)
    nid = client.get(f"{API}/notifications", headers=auth).json()[0]["id"]
    assert client.patch(f"{API}/notifications/{nid}/read", headers=other_auth).status_code == 404
    assert client.delete(f"{API}/notifications/{nid}", headers=other_auth).status_code == 404
    assert client.get(f"{API}/notifications/unread-count", headers=other_auth).json() == {"unread": 0}
    assert client.post(f"{API}/notifications/read-all", headers=other_auth).json()["detail"].startswith("0 ")
    assert client.get(f"{API}/notifications/unread-count", headers=auth).json() == {"unread": 1}


def test_notification_survives_application_deletion(client, auth):
    app = make_notifications(client, auth, 1)
    client.delete(f"{API}/applications/{app['id']}", headers=auth)
    notes = client.get(f"{API}/notifications", headers=auth).json()
    assert len(notes) == 1 and notes[0]["application_id"] is None
