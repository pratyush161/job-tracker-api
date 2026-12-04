import logging
from datetime import datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError
from app.core.utils import utcnow
from app.models.application import JobApplication
from app.models.enums import ApplicationStatus, InterviewStatus, NotificationType
from app.models.interview import Interview
from app.models.reminder import Reminder
from app.schemas.interview import InterviewCreate, InterviewUpdate
from app.services.application_service import _record_status_change
from app.services.notification_service import add_notification
from app.services.reminder_service import reset_delivery_state

MAX_DURATION = timedelta(minutes=1440)
_SCHEDULE_LOCK_NAMESPACE = 41_001  # first key of the two-int advisory lock

logger = logging.getLogger("job_tracker.interviews")


def _lock_user_schedule(db: Session, user_id: int) -> None:
    """Serialise schedule changes per user on PostgreSQL.

    Takes a transaction-scoped advisory lock (released automatically on commit/rollback), so two
    concurrent requests for the same user cannot both pass the overlap check and then both insert.
    Under READ COMMITTED the second request re-reads after acquiring the lock and sees the first's row.
    No-op on SQLite (single writer).
    """
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:ns, :uid)"), {"ns": _SCHEDULE_LOCK_NAMESPACE, "uid": user_id})


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        logger.exception("Integrity error while saving interview")
        raise ConflictError("The interview conflicts with existing data")


def get_interview(db: Session, user_id: int, interview_id: int) -> Interview:
    obj = db.scalar(select(Interview).where(Interview.id == interview_id, Interview.user_id == user_id))
    if not obj:
        raise NotFoundError("Interview not found")
    return obj


def _ensure_no_conflict(
    db: Session, user_id: int, start: datetime, end: datetime, exclude_id: int | None = None
) -> None:
    """Reject the slot if it overlaps another *scheduled* interview of the same user."""
    stmt = select(Interview).where(
        Interview.user_id == user_id,
        Interview.status == InterviewStatus.SCHEDULED,
        Interview.scheduled_at < end,
        Interview.scheduled_at > start - MAX_DURATION,
    )
    if exclude_id is not None:
        stmt = stmt.where(Interview.id != exclude_id)
    for other in db.scalars(stmt):
        if start < other.end_time and end > other.scheduled_at:
            raise ConflictError(
                f"Time slot overlaps with interview #{other.id} "
                f"({other.scheduled_at.isoformat()} - {other.end_time.isoformat()})"
            )


def _linked_reminder(db: Session, interview_id: int) -> Reminder | None:
    return db.scalar(select(Reminder).where(Reminder.interview_id == interview_id))


def _sync_reminder(db: Session, interview: Interview, application: JobApplication) -> None:
    """Keep the auto-created 'upcoming interview' reminder aligned with the interview."""
    reminder = _linked_reminder(db, interview.id)

    if interview.status != InterviewStatus.SCHEDULED:
        if reminder:
            db.delete(reminder)
        return

    remind_at = interview.scheduled_at - timedelta(hours=settings.INTERVIEW_REMINDER_HOURS_BEFORE)
    title = f"Upcoming interview: {application.company_name} - {application.job_title}"
    message = f"{interview.interview_type.value.title()} interview on {interview.scheduled_at:%Y-%m-%d %H:%M} UTC"

    unchanged_time = reminder is not None and reminder.remind_at == remind_at
    if remind_at <= utcnow() and not unchanged_time:
        # new/changed time is already too close for a heads-up reminder
        if reminder:
            db.delete(reminder)
        return

    if reminder is None:
        db.add(
            Reminder(
                user_id=interview.user_id,
                application_id=application.id,
                interview_id=interview.id,
                title=title,
                message=message,
                remind_at=remind_at,
            )
        )
        return

    reminder.title = title
    reminder.message = message
    if reminder.remind_at != remind_at:
        # Only a genuine reschedule re-arms the reminder. Editing notes/location must NOT
        # undo a reminder the user already completed or that was already delivered.
        reminder.remind_at = remind_at
        reminder.notified = False
        reminder.is_completed = False
        reset_delivery_state(reminder)


def schedule_interview(
    db: Session, user_id: int, application: JobApplication, payload: InterviewCreate
) -> Interview:
    start = payload.scheduled_at
    end = start + timedelta(minutes=payload.duration_minutes)
    _lock_user_schedule(db, user_id)
    _ensure_no_conflict(db, user_id, start, end)

    interview = Interview(user_id=user_id, application_id=application.id, **payload.model_dump())
    db.add(interview)
    db.flush()

    # Scheduling an interview means the application has progressed
    if application.status in (ApplicationStatus.APPLIED, ApplicationStatus.SCREENING):
        _record_status_change(db, application, ApplicationStatus.INTERVIEWING, "Interview scheduled")

    _sync_reminder(db, interview, application)
    add_notification(
        db,
        user_id=user_id,
        title=f"Interview scheduled with {application.company_name}",
        message=f"{interview.interview_type.value.title()} interview on {start:%Y-%m-%d %H:%M} UTC.",
        type_=NotificationType.INTERVIEW,
        application_id=application.id,
    )
    _commit(db)
    db.refresh(interview)
    return interview


def list_interviews(
    db: Session,
    user_id: int,
    application_id: int | None = None,
    status: InterviewStatus | None = None,
    upcoming_only: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Interview]:
    stmt = select(Interview).where(Interview.user_id == user_id)
    if application_id is not None:
        stmt = stmt.where(Interview.application_id == application_id)
    if status is not None:
        stmt = stmt.where(Interview.status == status)
    if upcoming_only:
        stmt = stmt.where(
            Interview.scheduled_at >= utcnow(), Interview.status == InterviewStatus.SCHEDULED
        )
    if date_from is not None:
        stmt = stmt.where(Interview.scheduled_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(Interview.scheduled_at <= date_to)
    stmt = stmt.order_by(Interview.scheduled_at, Interview.id).limit(limit).offset(offset)
    return list(db.scalars(stmt))


def update_interview(db: Session, interview: Interview, payload: InterviewUpdate) -> Interview:
    data = payload.model_dump(exclude_unset=True)
    old_status = interview.status
    for field, value in data.items():
        setattr(interview, field, value)

    if interview.status == InterviewStatus.SCHEDULED:
        _lock_user_schedule(db, interview.user_id)
        _ensure_no_conflict(
            db, interview.user_id, interview.scheduled_at, interview.end_time, exclude_id=interview.id
        )

    application = interview.application
    _sync_reminder(db, interview, application)

    if interview.status == InterviewStatus.CANCELLED and old_status != InterviewStatus.CANCELLED:
        add_notification(
            db,
            user_id=interview.user_id,
            title=f"Interview with {application.company_name} cancelled",
            message=f"The interview planned for {interview.scheduled_at:%Y-%m-%d %H:%M} UTC was cancelled.",
            type_=NotificationType.INTERVIEW,
            application_id=application.id,
        )

    _commit(db)
    db.refresh(interview)
    return interview


def delete_interview(db: Session, interview: Interview) -> None:
    db.delete(interview)
    db.commit()
