import logging
from datetime import datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.retry import is_dead, retry_delay_seconds
from app.core.utils import utcnow
from app.models.enums import NotificationType
from app.models.reminder import Reminder
from app.schemas.reminder import ReminderCreate, ReminderUpdate
from app.services.application_service import get_application
from app.services.notification_service import add_notification

logger = logging.getLogger("job_tracker.reminders")


def get_reminder(db: Session, user_id: int, reminder_id: int) -> Reminder:
    obj = db.scalar(select(Reminder).where(Reminder.id == reminder_id, Reminder.user_id == user_id))
    if not obj:
        raise NotFoundError("Reminder not found")
    return obj


def create_reminder(db: Session, user_id: int, payload: ReminderCreate) -> Reminder:
    if payload.application_id is not None:
        get_application(db, user_id, payload.application_id)  # ownership check / 404
    reminder = Reminder(user_id=user_id, **payload.model_dump())
    db.add(reminder)
    db.commit()
    db.refresh(reminder)
    return reminder


def list_reminders(
    db: Session,
    user_id: int,
    is_completed: bool | None = None,
    application_id: int | None = None,
    upcoming_only: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> list[Reminder]:
    stmt = select(Reminder).where(Reminder.user_id == user_id)
    if is_completed is not None:
        stmt = stmt.where(Reminder.is_completed.is_(is_completed))
    if application_id is not None:
        stmt = stmt.where(Reminder.application_id == application_id)
    if upcoming_only:
        stmt = stmt.where(Reminder.remind_at >= utcnow(), Reminder.is_completed.is_(False))
    stmt = stmt.order_by(Reminder.remind_at, Reminder.id).limit(limit).offset(offset)
    return list(db.scalars(stmt))


def update_reminder(db: Session, reminder: Reminder, payload: ReminderUpdate) -> Reminder:
    data = payload.model_dump(exclude_unset=True)
    if "remind_at" in data and data["remind_at"] != reminder.remind_at:
        reminder.notified = False  # rescheduled => notify again at the new time
        reset_delivery_state(reminder)
    if data.get("is_completed") is False and reminder.is_completed:
        reset_delivery_state(reminder)  # re-opened: give it a fresh set of attempts
    for field, value in data.items():
        setattr(reminder, field, value)
    db.commit()
    db.refresh(reminder)
    return reminder


def reset_delivery_state(reminder: Reminder) -> None:
    """Forget previous failures (used when a reminder is rescheduled or re-opened)."""
    reminder.attempts = 0
    reminder.next_attempt_at = None
    reminder.last_error = None
    reminder.failed_at = None


def delete_reminder(db: Session, reminder: Reminder) -> None:
    db.delete(reminder)
    db.commit()


def _due_filters(now: datetime):
    return (
        Reminder.remind_at <= now,
        Reminder.notified.is_(False),
        Reminder.is_completed.is_(False),
        Reminder.failed_at.is_(None),  # dead-lettered reminders are not retried automatically
        or_(Reminder.next_attempt_at.is_(None), Reminder.next_attempt_at <= now),  # retry backoff
    )


def _record_failure(db: Session, reminder_id: int, now: datetime, exc: Exception) -> None:
    """Persist a failed delivery attempt in its own transaction (retry later, or dead-letter).

    Only the exception *class name* is stored: messages can contain user data or SQL parameters.
    If the database is still down this write fails too - then nothing changed and the reminder is
    simply picked up again on the next tick, so no reminder is ever lost.
    """
    try:
        reminder = db.scalar(
            select(Reminder)
            .where(Reminder.id == reminder_id, Reminder.notified.is_(False))
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if reminder is None:
            db.rollback()
            return
        reminder.attempts += 1
        reminder.last_error = type(exc).__name__[:500]
        if is_dead(reminder.attempts, settings.REMINDER_MAX_ATTEMPTS):
            reminder.failed_at = now
            reminder.next_attempt_at = None
            logger.error(
                "Reminder %s dead-lettered after %s failed attempts (last error: %s)",
                reminder_id, reminder.attempts, reminder.last_error,
            )
        else:
            delay = retry_delay_seconds(reminder.attempts, settings.REMINDER_RETRY_BASE_SECONDS)
            reminder.next_attempt_at = now + timedelta(seconds=delay)
            logger.warning(
                "Reminder %s delivery failed (attempt %s/%s); retrying in %.0fs",
                reminder_id, reminder.attempts, settings.REMINDER_MAX_ATTEMPTS, delay,
            )
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Could not record failed delivery of reminder %s (will be retried)", reminder_id)


def _deliver_one(db: Session, reminder_id: int, now: datetime) -> bool:
    """Claim and deliver a single reminder in its own transaction.

    On PostgreSQL the row is claimed with ``SELECT ... FOR UPDATE SKIP LOCKED``: if another worker or
    API replica already holds it, it is skipped. The notification and the ``notified`` flag are written
    in the same transaction, so a crash can never leave a reminder marked as delivered without its
    notification (or vice versa). A unique ``dedupe_key`` is the final backstop against duplicates.
    SQLite ignores the locking clause (single-writer), which is enough for tests/dev.
    """
    try:
        reminder = db.scalar(
            select(Reminder)
            .where(Reminder.id == reminder_id, *_due_filters(now))
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)  # never trust a stale identity-map copy
        )
        if reminder is None:  # delivered/completed/deleted meanwhile, or locked by another worker
            db.rollback()
            return False
        add_notification(
            db,
            user_id=reminder.user_id,
            title=reminder.title,
            message=reminder.message,
            type_=NotificationType.REMINDER,
            application_id=reminder.application_id,
            reminder_id=reminder.id,
            dedupe_key=f"reminder:{reminder.id}:{reminder.remind_at.isoformat()}",
        )
        reminder.notified = True
        db.commit()
        return True
    except IntegrityError:
        # A notification for this exact reminder time already exists (e.g. committed by a racing worker
        # between our claim attempts): heal the flag so it is not retried forever.
        db.rollback()
        db.execute(update(Reminder).where(Reminder.id == reminder_id).values(notified=True))
        db.commit()
        logger.warning("Reminder %s already had a notification; marked as delivered", reminder_id)
        return False
    except Exception as exc:
        db.rollback()
        logger.exception("Failed to deliver reminder %s", reminder_id)
        _record_failure(db, reminder_id, now, exc)
        return False


def process_due_reminders(
    db: Session, user_id: int | None = None, now: datetime | None = None, batch_size: int = 100
) -> int:
    """Turn every due, un-notified, un-completed reminder into exactly one notification.

    Safe to run concurrently from many workers/replicas and safe to repeat (idempotent).
    Returns the number of notifications created by *this* call.
    """
    now = now or utcnow()
    delivered = 0
    not_delivered: set[int] = set()  # locked by someone else, or failed: don't spin on them

    while True:
        stmt = select(Reminder.id).where(*_due_filters(now))
        if user_id is not None:
            stmt = stmt.where(Reminder.user_id == user_id)
        if not_delivered:
            stmt = stmt.where(Reminder.id.not_in(not_delivered))
        ids = list(db.scalars(stmt.order_by(Reminder.remind_at, Reminder.id).limit(batch_size)))
        db.rollback()  # end the read transaction; each delivery runs in its own
        if not ids:
            break
        for rid in ids:
            if _deliver_one(db, rid, now):
                delivered += 1
            else:
                not_delivered.add(rid)
        if len(ids) < batch_size:
            break

    if delivered:
        logger.info("Delivered %s reminder notification(s)", delivered)
    return delivered
