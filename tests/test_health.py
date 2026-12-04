from tests.conftest import API


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_root(client):
    assert client.get("/").json()["docs"] == "/docs"


def test_openapi_schema_builds(client):
    r = client.get("/openapi.json")
    assert r.status_code == 200
    paths = r.json()["paths"]
    assert f"{API}/auth/register" in paths
    assert f"{API}/applications/{{application_id}}/history" in paths
    assert f"{API}/dashboard/summary" in paths


def test_unknown_route_404(client):
    assert client.get("/nope").status_code == 404
