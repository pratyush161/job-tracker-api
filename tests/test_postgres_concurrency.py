"""Real concurrency tests: N threads, each with its own session/connection, released together by a
barrier. They run on PostgreSQL only (SQLite has a single writer) and are skipped if none is available."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.core.exceptions import ConflictError
from app.models import Interview, JobApplication, Notification, Reminder, StatusHistory, User
from app.schemas.application import ApplicationCreate
from app.schemas.interview import InterviewCreate
from app.schemas.user import UserCreate
from app.services import application_service, auth_service, interview_service, reminder_service

THREADS = 8


def run_parallel(fn, n=THREADS):
    barrier = threading.Barrier(n)

    def wrapped(i):
        barrier.wait(timeout=20)
        return fn(i)

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(wrapped, range(n)))


def seed_user_and_application(sm):
    with sm() as db:
        user = auth_service.register_user(db, UserCreate(email="owner@example.com", full_name="O", password="Password123"))
        app_ = application_service.create_application(db, user.id, ApplicationCreate(company_name="Acme", job_title="Eng"))
        return user.id, app_.id


def test_concurrent_registration_with_same_email_creates_one_user(pg_sessionmaker):
    def attempt(_):
        with pg_sessionmaker() as db:
            try:
                auth_service.register_user(db, UserCreate(email="race@example.com", full_name="R", password="Password123"))
                return "created"
            except ConflictError:
                return "conflict"

    results = run_parallel(attempt)
    assert results.count("created") == 1
    assert results.count("conflict") == THREADS - 1
    with pg_sessionmaker() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1


def test_concurrent_overlapping_interviews_only_one_wins(pg_sessionmaker):
    user_id, app_id = seed_user_and_application(pg_sessionmaker)
    base = datetime.now(timezone.utc) + timedelta(days=5)

    def attempt(i):
        # staggered starts (0..35 min) with 60 min duration: every slot overlaps every other
        payload = InterviewCreate(scheduled_at=base + timedelta(minutes=5 * i), duration_minutes=60)
        with pg_sessionmaker() as db:
            application = application_service.get_application(db, user_id, app_id)
            try:
                interview_service.schedule_interview(db, user_id, application, payload)
                return "created"
            except ConflictError:
                return "conflict"

    results = run_parallel(attempt)
    assert results.count("created") == 1 and results.count("conflict") == THREADS - 1
    with pg_sessionmaker() as db:
        assert db.scalar(select(func.count()).select_from(Interview)) == 1
        assert db.scalar(select(func.count()).select_from(Reminder)) == 1
        # the status transition is recorded once, not once per attempt
        moved = db.scalar(select(func.count()).select_from(StatusHistory).where(StatusHistory.note == "Interview scheduled"))
        assert moved == 1


def test_concurrent_non_overlapping_interviews_all_succeed(pg_sessionmaker):
    user_id, app_id = seed_user_and_application(pg_sessionmaker)
    base = datetime.now(timezone.utc) + timedelta(days=5)

    def attempt(i):
        payload = InterviewCreate(scheduled_at=base + timedelta(hours=2 * i), duration_minutes=60)
        with pg_sessionmaker() as db:
            application = application_service.get_application(db, user_id, app_id)
            interview_service.schedule_interview(db, user_id, application, payload)
            return "created"

    assert run_parallel(attempt) == ["created"] * THREADS  # the lock serialises but never blocks valid work


def test_concurrent_reschedules_cannot_create_overlap(pg_sessionmaker):
    user_id, app_id = seed_user_and_application(pg_sessionmaker)
    base = datetime.now(timezone.utc) + timedelta(days=5)
    ids = []
    with pg_sessionmaker() as db:
        application = application_service.get_application(db, user_id, app_id)
        for i in range(4):  # four separate, valid slots
            ids.append(interview_service.schedule_interview(
                db, user_id, application,
                InterviewCreate(scheduled_at=base + timedelta(hours=3 * i), duration_minutes=60)).id)
    from app.schemas.interview import InterviewUpdate

    target = base + timedelta(days=2)  # everyone tries to move into the same new slot

    def attempt(i):
        with pg_sessionmaker() as db:
            interview = interview_service.get_interview(db, user_id, ids[i])
            try:
                interview_service.update_interview(db, interview, InterviewUpdate(scheduled_at=target))
                return "moved"
            except ConflictError:
                return "conflict"

    results = run_parallel(attempt, n=4)
    assert results.count("moved") == 1 and results.count("conflict") == 3


def make_due_reminders(sm, user_id, n):
    with sm() as db:
        now = datetime.now(timezone.utc)
        db.add_all([Reminder(user_id=user_id, title=f"r{i}", remind_at=now - timedelta(minutes=1 + i)) for i in range(n)])
        db.commit()


def test_concurrent_workers_never_duplicate_notifications(pg_sessionmaker):
    user_id, _ = seed_user_and_application(pg_sessionmaker)
    make_due_reminders(pg_sessionmaker, user_id, 40)

    def worker(_):
        with pg_sessionmaker() as db:
            return reminder_service.process_due_reminders(db, batch_size=7)

    delivered = run_parallel(worker, n=6)
    assert sum(delivered) == 40  # every reminder delivered exactly once across all workers
    with pg_sessionmaker() as db:
        keys = db.scalars(select(Notification.dedupe_key).where(Notification.dedupe_key.is_not(None))).all()
        assert len(keys) == 40 and len(set(keys)) == 40
        assert db.scalar(select(func.count()).select_from(Reminder).where(Reminder.notified.is_(False))) == 0
        assert reminder_service.process_due_reminders(db) == 0  # nothing left over, repeat run is a no-op


def test_skip_locked_skips_rows_held_by_another_transaction(pg_sessionmaker):
    user_id, _ = seed_user_and_application(pg_sessionmaker)
    make_due_reminders(pg_sessionmaker, user_id, 3)

    holder = pg_sessionmaker()
    locked = holder.scalars(select(Reminder).where(Reminder.notified.is_(False)).order_by(Reminder.id).limit(1).with_for_update()).all()
    assert len(locked) == 1
    try:
        with pg_sessionmaker() as other:
            assert reminder_service.process_due_reminders(other) == 2  # the locked one is skipped, not waited for
    finally:
        holder.rollback()
        holder.close()
    with pg_sessionmaker() as db:
        assert reminder_service.process_due_reminders(db) == 1  # picked up once the lock is gone


def test_crash_after_claim_leaves_reminder_deliverable(pg_sessionmaker, monkeypatch):
    """If the transaction dies before commit, neither the flag nor the notification may persist."""
    user_id, _ = seed_user_and_application(pg_sessionmaker)
    make_due_reminders(pg_sessionmaker, user_id, 1)

    def explode(*a, **k):
        raise RuntimeError("crash between claim and commit")

    monkeypatch.setattr(reminder_service, "add_notification", explode)
    with pg_sessionmaker() as db:
        assert reminder_service.process_due_reminders(db) == 0
    monkeypatch.undo()
    with pg_sessionmaker() as db:
        assert db.scalar(select(func.count()).select_from(Notification)) == 0
        assert db.scalar(select(Reminder.notified)) is False
        assert reminder_service.process_due_reminders(db) == 1


def test_pg_rejects_duplicate_dedupe_key_and_duplicate_interview_reminder(pg_sessionmaker):
    import pytest
    from sqlalchemy.exc import IntegrityError

    user_id, app_id = seed_user_and_application(pg_sessionmaker)
    with pg_sessionmaker() as db:
        db.add(Notification(user_id=user_id, title="a", dedupe_key="k1"))
        db.commit()
        db.add(Notification(user_id=user_id, title="b", dedupe_key="k1"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        application = application_service.get_application(db, user_id, app_id)
        iv = interview_service.schedule_interview(
            db, user_id, application, InterviewCreate(scheduled_at=datetime.now(timezone.utc) + timedelta(days=5)))
        db.add(Reminder(user_id=user_id, interview_id=iv.id, title="dup", remind_at=datetime.now(timezone.utc)))
        with pytest.raises(IntegrityError):
            db.commit()


def test_postgres_check_constraints_block_bad_rows(pg_sessionmaker):
    import pytest
    from sqlalchemy.exc import IntegrityError

    user_id, _ = seed_user_and_application(pg_sessionmaker)
    bad_rows = [
        JobApplication(user_id=user_id, company_name="x", job_title="y", currency="USD", salary_min=10, salary_max=5),
        JobApplication(user_id=user_id, company_name="x", job_title="y", currency="US"),
        JobApplication(user_id=user_id, company_name="x", job_title="y", currency="USD", salary_min=-1),
    ]
    for row in bad_rows:
        with pg_sessionmaker() as db:
            db.add(row)
            with pytest.raises(IntegrityError):
                db.commit()
