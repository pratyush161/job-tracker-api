from collections import Counter
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import Date, cast, distinct, func, select
from sqlalchemy.orm import Session

from app.core.utils import ensure_utc, utcnow
from app.models.application import JobApplication
from app.models.enums import (
    CLOSED_STATUSES,
    RESPONDED_STATUSES,
    ApplicationStatus,
    InterviewStatus,
)
from app.models.interview import Interview
from app.models.reminder import Reminder
from app.models.status_history import StatusHistory
from app.schemas.dashboard import (
    DashboardSummary,
    FunnelStage,
    SalaryStat,
    SourceCount,
    Statistics,
    TimelinePoint,
    UpcomingItems,
)
from app.services.notification_service import unread_count


def _pct(part: int, whole: int) -> float:
    return round(part * 100 / whole, 1) if whole else 0.0


def _history_counts(db: Session, user_id: int, statuses: set[ApplicationStatus]) -> int:
    """Number of DISTINCT applications that ever reached the given statuses (single SQL query)."""
    base = (
        select(func.count(distinct(StatusHistory.application_id)))
        .join(JobApplication, JobApplication.id == StatusHistory.application_id)
        .where(JobApplication.user_id == user_id)
    )
    return db.scalar(base.where(StatusHistory.new_status.in_(statuses))) or 0


def _ever_reached_by_status(db: Session, user_id: int) -> dict[ApplicationStatus, int]:
    rows = db.execute(
        select(StatusHistory.new_status, func.count(distinct(StatusHistory.application_id)))
        .join(JobApplication, JobApplication.id == StatusHistory.application_id)
        .where(JobApplication.user_id == user_id)
        .group_by(StatusHistory.new_status)
    ).all()
    return {status: n for status, n in rows}


def get_summary(db: Session, user_id: int) -> DashboardSummary:
    rows = db.execute(
        select(JobApplication.status, func.count())
        .where(JobApplication.user_id == user_id)
        .group_by(JobApplication.status)
    ).all()
    counts = {s: 0 for s in ApplicationStatus}
    for status, n in rows:
        counts[status] = n

    total = sum(counts.values())
    active = sum(n for s, n in counts.items() if s not in CLOSED_STATUSES)
    submitted = total - counts[ApplicationStatus.WISHLIST]

    ever = _ever_reached_by_status(db, user_id)
    responded = _history_counts(db, user_id, RESPONDED_STATUSES)
    offered = _history_counts(db, user_id, {ApplicationStatus.OFFER, ApplicationStatus.ACCEPTED})
    interviewed = ever.get(ApplicationStatus.INTERVIEWING, 0)

    now = utcnow()
    upcoming_interviews = db.scalar(
        select(func.count())
        .select_from(Interview)
        .where(
            Interview.user_id == user_id,
            Interview.status == InterviewStatus.SCHEDULED,
            Interview.scheduled_at >= now,
        )
    ) or 0
    pending_reminders = db.scalar(
        select(func.count())
        .select_from(Reminder)
        .where(Reminder.user_id == user_id, Reminder.is_completed.is_(False))
    ) or 0

    return DashboardSummary(
        total_applications=total,
        active_applications=active,
        by_status={s.value: n for s, n in counts.items()},
        upcoming_interviews=upcoming_interviews,
        pending_reminders=pending_reminders,
        unread_notifications=unread_count(db, user_id),
        response_rate=_pct(responded, submitted),
        interview_rate=_pct(interviewed, submitted),
        offer_rate=_pct(offered, submitted),
    )


def get_statistics(db: Session, user_id: int) -> Statistics:
    ever = _ever_reached_by_status(db, user_id)
    offer_or_accepted = _history_counts(db, user_id, {ApplicationStatus.OFFER, ApplicationStatus.ACCEPTED})
    funnel = [
        FunnelStage(stage="applied", count=ever.get(ApplicationStatus.APPLIED, 0)),
        FunnelStage(stage="screening", count=ever.get(ApplicationStatus.SCREENING, 0)),
        FunnelStage(stage="interviewing", count=ever.get(ApplicationStatus.INTERVIEWING, 0)),
        FunnelStage(stage="offer", count=offer_or_accepted),
        FunnelStage(stage="accepted", count=ever.get(ApplicationStatus.ACCEPTED, 0)),
    ]

    # Average days from application to the first employer response (aggregated in SQL per application)
    first_response = (
        select(
            StatusHistory.application_id.label("application_id"),
            func.min(StatusHistory.changed_at).label("first_at"),
        )
        .where(StatusHistory.new_status.in_(RESPONDED_STATUSES))
        .group_by(StatusHistory.application_id)
        .subquery()
    )
    rows = db.execute(
        select(first_response.c.first_at, JobApplication.applied_date, JobApplication.created_at)
        .join(JobApplication, JobApplication.id == first_response.c.application_id)
        .where(JobApplication.user_id == user_id)
    ).all()
    deltas = []
    for first_at, applied_date, created_at in rows:
        first_at = ensure_utc(first_at)
        start = (
            datetime.combine(applied_date, time.min, tzinfo=timezone.utc) if applied_date else ensure_utc(created_at)
        )
        deltas.append(max((first_at - start).total_seconds() / 86400, 0.0))
    avg_days = round(sum(deltas) / len(deltas), 1) if deltas else None

    type_rows = db.execute(
        select(Interview.interview_type, func.count())
        .where(Interview.user_id == user_id)
        .group_by(Interview.interview_type)
    ).all()
    by_type = {t.value: n for t, n in type_rows}
    completed = db.scalar(
        select(func.count())
        .select_from(Interview)
        .where(Interview.user_id == user_id, Interview.status == InterviewStatus.COMPLETED)
    ) or 0

    # Salaries are reported per currency: averaging EUR with INR would be meaningless
    salary_rows = db.execute(
        select(
            JobApplication.currency,
            func.count(),
            func.avg(JobApplication.salary_min),
            func.avg(JobApplication.salary_max),
        )
        .where(
            JobApplication.user_id == user_id,
            (JobApplication.salary_min.is_not(None)) | (JobApplication.salary_max.is_not(None)),
        )
        .group_by(JobApplication.currency)
        .order_by(JobApplication.currency)
    ).all()
    salaries = [
        SalaryStat(
            currency=cur,
            applications=n,
            average_min=round(float(a_min), 2) if a_min is not None else None,
            average_max=round(float(a_max), 2) if a_max is not None else None,
        )
        for cur, n, a_min, a_max in salary_rows
    ]

    return Statistics(
        funnel=funnel,
        average_days_to_first_response=avg_days,
        total_interviews=sum(by_type.values()),
        completed_interviews=completed,
        interviews_by_type=by_type,
        salary_by_currency=salaries,
    )


def get_timeline(db: Session, user_id: int, months: int = 6) -> list[TimelinePoint]:
    today = utcnow().date()
    y, m = today.year, today.month - (months - 1)
    while m <= 0:
        m += 12
        y -= 1
    start = date(y, m, 1)  # first day of the oldest month in the window

    # Filter in SQL so only rows inside the window are transferred
    effective_date = func.coalesce(JobApplication.applied_date, cast(JobApplication.created_at, Date))
    dates = db.scalars(
        select(effective_date).where(JobApplication.user_id == user_id, effective_date >= start)
    ).all()
    counter: Counter[str] = Counter()
    for d in dates:
        if isinstance(d, str):
            d = date.fromisoformat(d[:10])
        counter[f"{d.year:04d}-{d.month:02d}"] += 1

    points = []
    y, m = start.year, start.month
    for _ in range(months):
        key = f"{y:04d}-{m:02d}"
        points.append(TimelinePoint(month=key, applications=counter.get(key, 0)))
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return points


def get_sources(db: Session, user_id: int) -> list[SourceCount]:
    rows = db.execute(
        select(JobApplication.source, func.count())
        .where(JobApplication.user_id == user_id)
        .group_by(JobApplication.source)
    ).all()
    merged: Counter[str] = Counter()
    for source, n in rows:
        merged[(source or "Unknown").strip() or "Unknown"] += n
    ordered = sorted(merged.items(), key=lambda kv: (-kv[1], kv[0].lower()))  # deterministic on ties
    return [SourceCount(source=s, count=n) for s, n in ordered]


def get_upcoming(db: Session, user_id: int, days: int = 7) -> UpcomingItems:
    now = utcnow()
    horizon = now + timedelta(days=days)
    interviews = list(
        db.scalars(
            select(Interview)
            .where(
                Interview.user_id == user_id,
                Interview.status == InterviewStatus.SCHEDULED,
                Interview.scheduled_at >= now,
                Interview.scheduled_at <= horizon,
            )
            .order_by(Interview.scheduled_at)
        )
    )
    reminders = list(
        db.scalars(
            select(Reminder)
            .where(
                Reminder.user_id == user_id,
                Reminder.is_completed.is_(False),
                Reminder.remind_at >= now,
                Reminder.remind_at <= horizon,
            )
            .order_by(Reminder.remind_at)
        )
    )
    return UpcomingItems(interviews=interviews, reminders=reminders)
