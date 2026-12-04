from datetime import date

from tests.conftest import API, future, make_application


def status(client, headers, app_id, new):
    r = client.post(f"{API}/applications/{app_id}/status", json={"status": new}, headers=headers)
    assert r.status_code == 200, r.text


def seed(client, headers):
    """4 submitted + 1 wishlist application with varied outcomes."""
    a = make_application(client, headers, company_name="A", source="LinkedIn", salary_min=100, salary_max=150)
    b = make_application(client, headers, company_name="B", source="LinkedIn", salary_min=200, salary_max=250)
    c = make_application(client, headers, company_name="C", source="Referral")
    d = make_application(client, headers, company_name="D")  # stays applied, no response
    e = make_application(client, headers, company_name="E", status="wishlist")

    status(client, headers, a["id"], "screening")
    status(client, headers, a["id"], "interviewing")
    status(client, headers, a["id"], "offer")
    status(client, headers, a["id"], "accepted")
    status(client, headers, b["id"], "screening")
    status(client, headers, b["id"], "rejected")
    status(client, headers, c["id"], "withdrawn")
    return a, b, c, d, e


def test_empty_dashboard(client, auth):
    s = client.get(f"{API}/dashboard/summary", headers=auth).json()
    assert s["total_applications"] == 0 and s["active_applications"] == 0
    assert s["response_rate"] == s["interview_rate"] == s["offer_rate"] == 0
    assert set(s["by_status"]) == {
        "wishlist", "applied", "screening", "interviewing", "offer", "accepted", "rejected", "withdrawn",
    }
    assert all(v == 0 for v in s["by_status"].values())

    stats = client.get(f"{API}/dashboard/statistics", headers=auth).json()
    assert stats["average_days_to_first_response"] is None
    assert stats["salary_by_currency"] == []
    assert client.get(f"{API}/dashboard/sources", headers=auth).json() == []


def test_summary_counts_and_rates(client, auth):
    seed(client, auth)
    s = client.get(f"{API}/dashboard/summary", headers=auth).json()
    assert s["total_applications"] == 5
    assert s["by_status"]["accepted"] == 1
    assert s["by_status"]["rejected"] == 1
    assert s["by_status"]["withdrawn"] == 1
    assert s["by_status"]["applied"] == 1
    assert s["by_status"]["wishlist"] == 1
    assert s["active_applications"] == 2  # D (applied) + E (wishlist)
    # submitted = 4 (A, B, C, D). Responded: A and B -> 50%. Interviewed: A -> 25%. Offer: A -> 25%.
    assert s["response_rate"] == 50.0
    assert s["interview_rate"] == 25.0
    assert s["offer_rate"] == 25.0
    assert s["unread_notifications"] == 7  # one per status change


def test_summary_counts_interviews_and_reminders(client, auth):
    a = make_application(client, auth)
    client.post(f"{API}/applications/{a['id']}/interviews", json={"scheduled_at": future(days=4)}, headers=auth)
    client.post(f"{API}/reminders", json={"title": "x", "remind_at": future(days=2)}, headers=auth)
    s = client.get(f"{API}/dashboard/summary", headers=auth).json()
    assert s["upcoming_interviews"] == 1
    assert s["pending_reminders"] == 2  # manual + the auto interview reminder


def test_statistics_funnel(client, auth):
    seed(client, auth)
    stats = client.get(f"{API}/dashboard/statistics", headers=auth).json()
    funnel = {f["stage"]: f["count"] for f in stats["funnel"]}
    assert funnel == {"applied": 4, "screening": 2, "interviewing": 1, "offer": 1, "accepted": 1}
    assert stats["average_days_to_first_response"] is not None
    assert stats["average_days_to_first_response"] >= 0
    assert stats["salary_by_currency"] == [
        {"currency": "USD", "applications": 2, "average_min": 150.0, "average_max": 200.0}
    ]


def test_statistics_interviews(client, auth):
    a = make_application(client, auth)
    r1 = client.post(
        f"{API}/applications/{a['id']}/interviews",
        json={"scheduled_at": future(days=3), "interview_type": "phone"},
        headers=auth,
    ).json()
    client.post(
        f"{API}/applications/{a['id']}/interviews",
        json={"scheduled_at": future(days=6), "interview_type": "technical"},
        headers=auth,
    )
    client.patch(f"{API}/interviews/{r1['id']}", json={"status": "completed"}, headers=auth)
    stats = client.get(f"{API}/dashboard/statistics", headers=auth).json()
    assert stats["total_interviews"] == 2 and stats["completed_interviews"] == 1
    assert stats["interviews_by_type"] == {"phone": 1, "technical": 1}


def test_timeline_is_zero_filled_and_ordered(client, auth):
    today = date.today()
    make_application(client, auth)
    make_application(client, auth)
    make_application(client, auth, applied_date="2020-01-01")  # outside the window
    points = client.get(f"{API}/dashboard/timeline", params={"months": 4}, headers=auth).json()
    assert len(points) == 4
    months = [p["month"] for p in points]
    assert months == sorted(months)
    assert points[-1]["month"] == f"{today.year:04d}-{today.month:02d}"
    assert points[-1]["applications"] == 2
    assert sum(p["applications"] for p in points) == 2
    assert client.get(f"{API}/dashboard/timeline", params={"months": 0}, headers=auth).status_code == 422
    assert client.get(f"{API}/dashboard/timeline", params={"months": 25}, headers=auth).status_code == 422


def test_timeline_crosses_year_boundary(client, auth):
    points = client.get(f"{API}/dashboard/timeline", params={"months": 24}, headers=auth).json()
    assert len(points) == 24 and len({p["month"] for p in points}) == 24


def test_sources_breakdown(client, auth):
    seed(client, auth)
    sources = client.get(f"{API}/dashboard/sources", headers=auth).json()
    assert sources[0] == {"source": "LinkedIn", "count": 2}
    assert {s["source"]: s["count"] for s in sources} == {"LinkedIn": 2, "Referral": 1, "Unknown": 2}


def test_upcoming_items(client, auth):
    a = make_application(client, auth)
    b = make_application(client, auth, company_name="Far")
    client.post(f"{API}/applications/{a['id']}/interviews", json={"scheduled_at": future(days=2)}, headers=auth)
    client.post(f"{API}/applications/{b['id']}/interviews", json={"scheduled_at": future(days=30)}, headers=auth)
    client.post(f"{API}/reminders", json={"title": "soon", "remind_at": future(days=1)}, headers=auth)
    client.post(f"{API}/reminders", json={"title": "far", "remind_at": future(days=40)}, headers=auth)

    up = client.get(f"{API}/dashboard/upcoming", headers=auth).json()  # 7 days
    assert len(up["interviews"]) == 1
    titles = [r["title"] for r in up["reminders"]]
    # the manual reminder plus the auto-created "upcoming interview" reminder (24h before)
    assert "soon" in titles and "far" not in titles
    assert any(t.startswith("Upcoming interview") for t in titles)
    assert len(titles) == 2

    up = client.get(f"{API}/dashboard/upcoming", params={"days": 90}, headers=auth).json()
    assert len(up["interviews"]) == 2
    assert {"soon", "far"} <= {r["title"] for r in up["reminders"]}
    assert client.get(f"{API}/dashboard/upcoming", params={"days": 0}, headers=auth).status_code == 422


def test_dashboard_is_isolated_per_user(client, auth, other_auth):
    seed(client, auth)
    s = client.get(f"{API}/dashboard/summary", headers=other_auth).json()
    assert s["total_applications"] == 0
    assert client.get(f"{API}/dashboard/sources", headers=other_auth).json() == []
    assert client.get(f"{API}/dashboard/statistics", headers=other_auth).json()["funnel"][0]["count"] == 0
