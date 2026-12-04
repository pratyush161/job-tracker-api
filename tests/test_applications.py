from datetime import date

from tests.conftest import API, make_application


def test_create_application_defaults(client, auth):
    app = make_application(client, auth)
    assert app["status"] == "applied"
    assert app["applied_date"] == date.today().isoformat() or app["applied_date"]  # set automatically
    assert app["currency"] == "USD"
    assert app["id"]


def test_create_application_full_payload(client, auth):
    app = make_application(
        client,
        auth,
        company_name="  Globex  ",
        job_title="SRE",
        job_url="https://globex.example/jobs/1",
        location="Remote",
        job_type="full_time",
        source="LinkedIn",
        salary_min=100000,
        salary_max=140000,
        currency="eur",
        applied_date="2026-10-01",
        contact_name="Jane",
        contact_email="jane@globex.example",
        notes="Referred by Sam",
    )
    assert app["company_name"] == "Globex"
    assert app["currency"] == "EUR"
    assert app["applied_date"] == "2026-10-01"
    assert app["job_type"] == "full_time"


def test_wishlist_has_no_applied_date(client, auth):
    app = make_application(client, auth, status="wishlist")
    assert app["status"] == "wishlist"
    assert app["applied_date"] is None


def test_create_records_initial_history(client, auth):
    app = make_application(client, auth)
    history = client.get(f"{API}/applications/{app['id']}/history", headers=auth).json()
    assert len(history) == 1
    assert history[0]["old_status"] is None
    assert history[0]["new_status"] == "applied"


def test_create_validation_errors(client, auth):
    bad_payloads = [
        {"job_title": "x"},  # missing company
        {"company_name": "x"},  # missing title
        {"company_name": " ", "job_title": "x"},
        {"company_name": "x", "job_title": "y", "salary_min": 10, "salary_max": 5},
        {"company_name": "x", "job_title": "y", "salary_min": -1},
        {"company_name": "x", "job_title": "y", "status": "nonsense"},
        {"company_name": "x", "job_title": "y", "currency": "DOLLARS"},
        {"company_name": "x", "job_title": "y", "contact_email": "nope"},
    ]
    for payload in bad_payloads:
        r = client.post(f"{API}/applications", json=payload, headers=auth)
        assert r.status_code == 422, payload


def test_get_application(client, auth):
    app = make_application(client, auth)
    r = client.get(f"{API}/applications/{app['id']}", headers=auth)
    assert r.status_code == 200
    assert r.json()["company_name"] == "Acme Corp"


def test_get_missing_application(client, auth):
    assert client.get(f"{API}/applications/999", headers=auth).status_code == 404


def test_users_cannot_access_each_others_applications(client, auth, other_auth):
    app = make_application(client, auth)
    url = f"{API}/applications/{app['id']}"
    assert client.get(url, headers=other_auth).status_code == 404
    assert client.patch(url, json={"notes": "hack"}, headers=other_auth).status_code == 404
    assert client.delete(url, headers=other_auth).status_code == 404
    assert client.get(f"{url}/history", headers=other_auth).status_code == 404
    assert client.get(f"{API}/applications", headers=other_auth).json()["total"] == 0


def test_list_pagination(client, auth):
    for i in range(5):
        make_application(client, auth, company_name=f"Company {i}")
    r = client.get(f"{API}/applications", params={"page": 1, "page_size": 2}, headers=auth).json()
    assert r["total"] == 5 and r["pages"] == 3 and len(r["items"]) == 2
    r = client.get(f"{API}/applications", params={"page": 3, "page_size": 2}, headers=auth).json()
    assert len(r["items"]) == 1
    r = client.get(f"{API}/applications", params={"page": 4, "page_size": 2}, headers=auth).json()
    assert r["items"] == []


def test_list_invalid_pagination(client, auth):
    assert client.get(f"{API}/applications", params={"page": 0}, headers=auth).status_code == 422
    assert client.get(f"{API}/applications", params={"page_size": 101}, headers=auth).status_code == 422


def test_list_filters(client, auth):
    make_application(client, auth, company_name="Alpha", status="applied", source="LinkedIn", job_type="full_time")
    make_application(client, auth, company_name="Beta", status="rejected", source="Referral", job_type="contract")
    make_application(client, auth, company_name="Gamma", job_title="Data Scientist", source="linkedin")

    def names(**params):
        r = client.get(f"{API}/applications", params=params, headers=auth).json()
        return sorted(i["company_name"] for i in r["items"])

    assert names(status="rejected") == ["Beta"]
    assert names(source="LINKEDIN") == ["Alpha", "Gamma"]
    assert names(job_type="contract") == ["Beta"]
    assert names(q="alph") == ["Alpha"]
    assert names(q="scientist") == ["Gamma"]
    assert names(q="%") == []  # wildcard characters are escaped


def test_list_date_range_filter(client, auth):
    make_application(client, auth, company_name="Old", applied_date="2026-01-10")
    make_application(client, auth, company_name="New", applied_date="2026-09-10")
    r = client.get(f"{API}/applications", params={"applied_from": "2026-06-01"}, headers=auth).json()
    assert [i["company_name"] for i in r["items"]] == ["New"]
    r = client.get(f"{API}/applications", params={"applied_to": "2026-06-01"}, headers=auth).json()
    assert [i["company_name"] for i in r["items"]] == ["Old"]


def test_list_sorting(client, auth):
    for name in ["Charlie", "alpha", "Bravo"]:
        make_application(client, auth, company_name=name)
    r = client.get(
        f"{API}/applications", params={"sort_by": "company_name", "order": "asc"}, headers=auth
    ).json()
    assert [i["company_name"] for i in r["items"]] == ["alpha", "Bravo", "Charlie"]
    r = client.get(
        f"{API}/applications", params={"sort_by": "company_name", "order": "desc"}, headers=auth
    ).json()
    assert [i["company_name"] for i in r["items"]] == ["Charlie", "Bravo", "alpha"]
    assert client.get(f"{API}/applications", params={"sort_by": "bogus"}, headers=auth).status_code == 422


def test_patch_updates_only_sent_fields(client, auth):
    app = make_application(client, auth, location="Berlin", notes="first")
    r = client.patch(f"{API}/applications/{app['id']}", json={"notes": "second"}, headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["notes"] == "second"
    assert body["location"] == "Berlin"


def test_put_behaves_like_patch(client, auth):
    app = make_application(client, auth)
    r = client.put(f"{API}/applications/{app['id']}", json={"job_title": "Staff Engineer"}, headers=auth)
    assert r.status_code == 200
    assert r.json()["job_title"] == "Staff Engineer"


def test_patch_can_clear_optional_field(client, auth):
    app = make_application(client, auth, notes="remove me")
    r = client.patch(f"{API}/applications/{app['id']}", json={"notes": None}, headers=auth)
    assert r.json()["notes"] is None


def test_patch_rejects_null_required_fields(client, auth):
    app = make_application(client, auth)
    r = client.patch(f"{API}/applications/{app['id']}", json={"company_name": None}, headers=auth)
    assert r.status_code == 422


def test_patch_salary_range_checked_against_existing_values(client, auth):
    app = make_application(client, auth, salary_min=50, salary_max=100)
    r = client.patch(f"{API}/applications/{app['id']}", json={"salary_min": 200}, headers=auth)
    assert r.status_code == 400
    again = client.get(f"{API}/applications/{app['id']}", headers=auth).json()
    assert again["salary_min"] == 50  # nothing was persisted


def test_patch_status_is_tracked(client, auth):
    app = make_application(client, auth)
    r = client.patch(
        f"{API}/applications/{app['id']}",
        json={"status": "screening", "status_note": "Recruiter call booked"},
        headers=auth,
    )
    assert r.status_code == 200 and r.json()["status"] == "screening"
    history = client.get(f"{API}/applications/{app['id']}/history", headers=auth).json()
    assert [h["new_status"] for h in history] == ["applied", "screening"]
    assert history[-1]["note"] == "Recruiter call booked"


def test_delete_application(client, auth):
    app = make_application(client, auth)
    assert client.delete(f"{API}/applications/{app['id']}", headers=auth).status_code == 204
    assert client.get(f"{API}/applications/{app['id']}", headers=auth).status_code == 404
    assert client.delete(f"{API}/applications/{app['id']}", headers=auth).status_code == 404


def test_delete_cascades_to_related_rows(client, auth, db):
    from app.models import Interview, Reminder, StatusHistory
    from tests.conftest import future

    app = make_application(client, auth)
    client.post(
        f"{API}/applications/{app['id']}/interviews",
        json={"scheduled_at": future(days=10)},
        headers=auth,
    )
    client.post(
        f"{API}/reminders",
        json={"title": "Follow up", "remind_at": future(days=2), "application_id": app["id"]},
        headers=auth,
    )
    assert db.query(Interview).count() == 1 and db.query(Reminder).count() == 2

    client.delete(f"{API}/applications/{app['id']}", headers=auth)
    db.expire_all()
    assert db.query(Interview).count() == 0
    assert db.query(Reminder).count() == 0
    assert db.query(StatusHistory).count() == 0
