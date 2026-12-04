"""Seed realistic data:   python -m app.db.seed --count 1000

Safety rules
  * refuses to run when ENVIRONMENT=production;
  * is additive: it only inserts rows, all seed users use the e-mail prefix ``seed-<seed>-`` and the
    reserved domain example.test, so real accounts are never touched;
  * running the same seed twice is refused unless --replace is given, which deletes ONLY the users
    carrying that seed prefix (their data cascades);
  * --reset-database wipes every table, and only works when the database *name* ends with ``_test``
    or ``_dev`` AND you repeat that name in --confirm-database.
The schema must already exist (python -m app.db.migrate); the seeder never creates tables.
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.db import seed_data
from app.models.application import JobApplication
from app.models.enums import ApplicationStatus, InterviewStatus, InterviewType, JobType, NotificationType
from app.models.interview import Interview
from app.models.notification import Notification
from app.models.reminder import Reminder
from app.models.status_history import StatusHistory
from app.models.user import User

logger = logging.getLogger("job_tracker.seed")
DEFAULT_PASSWORD = "SeedPass123!"  # development only; printed in the log so testers can sign in
CHUNK = 150  # applications per commit


class SeedError(RuntimeError):
    pass


@dataclass
class SeedReport:
    counts: dict[str, int]
    total: int
    seconds: float


def database_name(url: str | None = None) -> str:
    return make_url(url or settings.DATABASE_URL).database or ""


def check_environment(*, reset_database: bool, confirm_database: str | None, url: str | None = None) -> None:
    if settings.is_production:
        raise SeedError("Refusing to seed: ENVIRONMENT=production")
    if reset_database:
        name = database_name(url)
        if not (name.endswith("_test") or name.endswith("_dev")):
            raise SeedError(f"--reset-database only works on databases named *_test or *_dev (got '{name}')")
        if confirm_database != name:
            raise SeedError("--reset-database requires --confirm-database <exact database name>")


def reset_all_tables(db: Session) -> None:
    from app.db.base import Base
    from app.db import models_registry  # noqa: F401

    for table in reversed(Base.metadata.sorted_tables):
        if table.name != "alembic_version":
            db.execute(delete(table))
    db.commit()


def delete_seed_users(db: Session, seed: int) -> int:
    ids = list(db.scalars(select(User.id).where(User.email.like(seed_data.seed_email_prefix(seed) + "%@example.test"))))
    if ids:  # children are removed by ON DELETE CASCADE; ORM-level delete keeps SQLite and PG identical
        for user in db.scalars(select(User).where(User.id.in_(ids))):
            db.delete(user)
        db.commit()
    return len(ids)


def run_seed(db: Session, count: int, seed: int = 42, password: str = DEFAULT_PASSWORD,
             now: datetime | None = None) -> SeedReport:
    started = time.perf_counter()
    now = now or datetime.now(timezone.utc)
    data = seed_data.generate(count, seed, now)

    existing = db.scalar(select(func.count()).select_from(User).where(
        User.email.like(seed_data.seed_email_prefix(seed) + "%@example.test")))
    if existing:
        raise SeedError(f"Seed data for --seed {seed} already exists ({existing} users). Use --replace or a new --seed.")

    pw_hash = hash_password(password)  # one bcrypt hash reused for every seed user (fast, dev only)
    users = [User(email=u.email, full_name=u.full_name, hashed_password=pw_hash, is_active=True, created_at=now)
             for u in data.users]
    db.add_all(users)
    db.flush()
    logger.info("created %s users", len(users))

    for start in range(0, len(data.applications), CHUNK):
        pending_notifications: list[tuple[Reminder, Notification]] = []
        for spec in data.applications[start:start + CHUNK]:
            user = users[spec.user_index]
            app = JobApplication(
                user_id=user.id, company_name=spec.company_name, job_title=spec.job_title, job_url=spec.job_url,
                location=spec.location, job_type=JobType(spec.job_type), source=spec.source,
                salary_min=spec.salary_min, salary_max=spec.salary_max, currency=spec.currency,
                status=ApplicationStatus(spec.status), applied_date=spec.applied_date,
                contact_name=spec.contact_name, contact_email=spec.contact_email, notes=spec.notes,
                created_at=spec.created_at, updated_at=spec.history[-1].changed_at,
            )
            db.add(app)
            db.flush()
            for h in spec.history:
                db.add(StatusHistory(
                    application_id=app.id,
                    old_status=ApplicationStatus(h.old_status) if h.old_status else None,
                    new_status=ApplicationStatus(h.new_status), note=h.note, changed_at=h.changed_at))
            interviews: list[Interview] = []
            for iv in spec.interviews:
                row = Interview(
                    user_id=user.id, application_id=app.id, interview_type=InterviewType(iv.interview_type),
                    status=InterviewStatus(iv.status), scheduled_at=iv.scheduled_at,
                    duration_minutes=iv.duration_minutes, location=iv.location, meeting_link=iv.meeting_link,
                    interviewer_name=iv.interviewer_name, feedback=iv.feedback,
                    created_at=spec.created_at, updated_at=iv.scheduled_at if iv.status != "scheduled" else spec.created_at)
                interviews.append(row)
                db.add(row)
            db.flush()
            reminders: list[Reminder] = []
            for r in spec.reminders:
                row = Reminder(
                    user_id=user.id, application_id=app.id,
                    interview_id=interviews[r.interview_index].id if r.interview_index is not None else None,
                    title=r.title, message=r.message, remind_at=r.remind_at, is_completed=r.is_completed,
                    notified=r.notified, created_at=spec.created_at)
                reminders.append(row)
                db.add(row)
            db.flush()
            for n in spec.notifications:
                reminder = reminders[n.reminder_index] if n.reminder_index is not None else None
                note = Notification(
                    user_id=user.id, application_id=app.id, reminder_id=reminder.id if reminder else None,
                    type=NotificationType(n.type), title=n.title, message=n.message, is_read=n.is_read,
                    created_at=n.created_at,
                    dedupe_key=f"reminder:{reminder.id}:{reminder.remind_at.isoformat()}" if reminder else None)
                db.add(note)
        db.commit()
        logger.info("inserted applications %s-%s of %s", start + 1, min(start + CHUNK, len(data.applications)),
                    len(data.applications))
    return SeedReport(data.counts(), data.total_records, time.perf_counter() - started)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed realistic job-tracker data (development/testing only)")
    parser.add_argument("--count", type=int, default=1000, help="minimum total rows to create (default 1000)")
    parser.add_argument("--seed", type=int, default=42, help="random seed; the same seed gives the same data")
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help="password of every seed user")
    parser.add_argument("--replace", action="store_true", help="delete existing data of THIS seed first")
    parser.add_argument("--reset-database", action="store_true", help="wipe ALL tables (*_test / *_dev databases only)")
    parser.add_argument("--confirm-database", help="exact database name, required with --reset-database")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.count < 1:
            raise SeedError("--count must be >= 1")
        check_environment(reset_database=args.reset_database, confirm_database=args.confirm_database)
        from app.db.session import SessionLocal, wait_for_db

        wait_for_db()
        with SessionLocal() as db:
            if args.reset_database:
                logger.warning("Resetting ALL tables of database '%s'", database_name())
                reset_all_tables(db)
            elif args.replace:
                logger.info("removed %s existing seed users", delete_seed_users(db, args.seed))
            report = run_seed(db, args.count, args.seed, args.password)
    except SeedError as exc:
        logger.error("%s", exc)
        return 2
    logger.info("done: %s rows in %.1fs  %s", report.total, report.seconds, report.counts)
    logger.info("sign in as seed-%s-0001@example.test with the seed password (development only)", args.seed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
