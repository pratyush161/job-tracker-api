from tests.conftest import API


def test_oversized_body_rejected_with_413_before_parsing(client, auth):
    big = {"company_name": "x" * 2_000_000, "job_title": "y"}
    r = client.post(f"{API}/applications", json=big, headers=auth)
    assert r.status_code == 413 and r.json() == {"detail": "Request body too large"}


def test_security_headers_present(client):
    r = client.get("/health/live")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
