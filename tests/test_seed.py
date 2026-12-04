from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select

from app.db import integrity, seed
from app.models import Interview, JobApplication, Notification, Reminder, StatusHistory, User
from tests.conftest import API

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)


def test_seed_1000_rows_is_consistent_and_usable_through_the_api(client, db):
    report = seed.run_seed(db, 1000, seed=42, now=NOW)
    assert report.total >= 1000
    total = sum(db.scalar(select(func.count()).select_from(m)) for m in (User, JobApplication, StatusHistory, Interview, Reminder, Notification))
    assert total == report.total
    assert all(v == 0 for v in integrity.audit(db).values())  # no cross-user rows, status == latest history

    r = client.post(f"{API}/auth/login/json", json={"email": "seed-42-0001@example.test", "password": seed.DEFAULT_PASSWORD})
    assert r.status_code == 200
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get(f"{API}/applications?limit=5", headers=headers).status_code == 200
    assert client.get(f"{API}/dashboard/summary", headers=headers).status_code == 200


def test_seeding_twice_is_refused_and_replace_only_removes_that_seeds_users(db):
    real = User(email="real@example.com", full_name="Real", hashed_password="x")
    db.add(real)
    db.commit()
    seed.run_seed(db, 200, seed=1, now=NOW)
    with pytest.raises(seed.SeedError, match="already exists"):
        seed.run_seed(db, 200, seed=1, now=NOW)
    seed.run_seed(db, 200, seed=2, now=NOW)
    removed = seed.delete_seed_users(db, 1)
    assert removed > 0
    emails = set(db.scalars(select(User.email)))
    assert "real@example.com" in emails and any(e.startswith("seed-2-") for e in emails)
    assert not any(e.startswith("seed-1-") for e in emails)
    assert db.scalar(select(func.count()).select_from(JobApplication)) > 0  # seed 2's data survived


def test_seed_refuses_production(monkeypatch):
    monkeypatch.setattr(type(seed.settings), "is_production", property(lambda self: True))
    with pytest.raises(seed.SeedError, match="production"):
        seed.check_environment(reset_database=False, confirm_database=None)


def test_reset_requires_test_database_name_and_confirmation():
    url = "postgresql://u:p@h/job_tracker"
    with pytest.raises(seed.SeedError, match="_test or \\*_dev"):
        seed.check_environment(reset_database=True, confirm_database="job_tracker", url=url)
    url = "postgresql://u:p@h/job_tracker_test"
    with pytest.raises(seed.SeedError, match="--confirm-database"):
        seed.check_environment(reset_database=True, confirm_database=None, url=url)
    seed.check_environment(reset_database=True, confirm_database="job_tracker_test", url=url)


def test_delivered_reminders_have_exactly_one_matching_notification(db):
    seed.run_seed(db, 1000, seed=3, now=NOW)
    delivered = list(db.scalars(select(Reminder).where(Reminder.notified.is_(True))))
    assert delivered
    for rem in delivered:
        key = f"reminder:{rem.id}:{rem.remind_at.isoformat()}"
        assert db.scalar(select(func.count()).select_from(Notification).where(Notification.dedupe_key == key)) == 1


def test_integrity_audit_detects_cross_user_rows(client, auth, other_auth, db):
    from tests.conftest import make_application

    app = make_application(client, auth)
    other_id = client.get(f"{API}/auth/me", headers=other_auth).json()["id"]
    db.add(Interview(user_id=other_id, application_id=app["id"], scheduled_at=NOW, duration_minutes=30,
                     interview_type="phone", status="scheduled"))
    db.commit()
    results = integrity.audit(db)
    assert results["interviews whose user differs from their application's user"] == 1
