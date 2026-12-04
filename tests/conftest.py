import os

# Must be set before the app is imported. Tests run on in-memory SQLite by default;
# set TEST_DATABASE_URL to run the very same suite against a real PostgreSQL database
# (WARNING: all tables in that database are dropped between tests - use a throwaway DB).
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite://")
os.environ["ENVIRONMENT"] = "testing"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production-0123456789"
os.environ["ENABLE_SCHEDULER"] = "false"
os.environ["BCRYPT_ROUNDS"] = "4"  # fast hashing in tests
os.environ["RATE_LIMIT_ENABLED"] = "false"  # rate-limit tests switch it on explicitly
os.environ["INTERVIEW_REMINDER_HOURS_BEFORE"] = "24"

from datetime import datetime, timedelta, timezone  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import models_registry  # noqa: E402,F401
from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402

API = "/api/v1"


@pytest.fixture(autouse=True)
def _clean_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def register_and_login(client: TestClient, email: str, password: str = "Password123", name: str = "Test User"):
    r = client.post(f"{API}/auth/register", json={"email": email, "full_name": name, "password": password})
    assert r.status_code == 201, r.text
    r = client.post(f"{API}/auth/login", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def auth(client):
    return register_and_login(client, "alice@example.com", name="Alice")


@pytest.fixture
def other_auth(client):
    return register_and_login(client, "bob@example.com", name="Bob")


def make_application(client, headers, **overrides):
    payload = {"company_name": "Acme Corp", "job_title": "Backend Engineer"}
    payload.update(overrides)
    r = client.post(f"{API}/applications", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def future(**delta) -> str:
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


def past(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


@pytest.fixture
def app_factory(client, auth):
    def _make(**overrides):
        return make_application(client, auth, **overrides)

    return _make


# ---------------------------------------------------------------------------------------------
# PostgreSQL fixtures (concurrency + migration tests). Uses TEST_DATABASE_URL when it points at
# PostgreSQL, otherwise a throw-away server from the optional `pgserver` package; skips if neither.
# ---------------------------------------------------------------------------------------------
import uuid  # noqa: E402

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402


@pytest.fixture(scope="session")
def pg_admin_url(tmp_path_factory):
    configured = os.environ.get("TEST_DATABASE_URL", "")
    if configured.startswith("postgresql"):
        yield configured
        return
    try:
        import pgserver
    except ImportError:
        pytest.skip("PostgreSQL not available (set TEST_DATABASE_URL or pip install pgserver)")
    server = pgserver.get_server(tmp_path_factory.mktemp("pg"))
    host = server.get_uri().split("host=")[1]
    yield f"postgresql+psycopg2://postgres@/postgres?host={host}"
    server.cleanup()


@pytest.fixture
def pg_url(pg_admin_url):
    """A brand-new empty PostgreSQL database, dropped afterwards."""
    name = f"t_{uuid.uuid4().hex[:12]}"
    admin = create_engine(pg_admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(pg_admin_url).set(database=name).render_as_string(hide_password=False)
    yield url
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture
def pg_sessionmaker(pg_url):
    """Sessionmaker on a fresh PostgreSQL database with the current models created."""
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(pg_url, pool_size=20, max_overflow=20)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    engine.dispose()
