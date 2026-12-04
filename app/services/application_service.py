import math


from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError, NotFoundError
from app.core.utils import utcnow
from app.models.application import JobApplication
from app.models.enums import ApplicationStatus, NotificationType
from app.models.status_history import StatusHistory
from app.schemas.application import (
    ApplicationCreate,
    ApplicationFilters,
    ApplicationUpdate,
)
from app.services.notification_service import add_notification

SORT_COLUMNS = {
    "created_at": JobApplication.created_at,
    "updated_at": JobApplication.updated_at,
    "applied_date": JobApplication.applied_date,
    "company_name": func.lower(JobApplication.company_name),
    "job_title": func.lower(JobApplication.job_title),
}


def get_application(db: Session, user_id: int, application_id: int) -> JobApplication:
    obj = db.scalar(
        select(JobApplication).where(
            JobApplication.id == application_id, JobApplication.user_id == user_id
        )
    )
    if not obj:
        raise NotFoundError("Application not found")
    return obj


def create_application(db: Session, user_id: int, payload: ApplicationCreate) -> JobApplication:
    data = payload.model_dump()
    status = data.pop("status")
    if status != ApplicationStatus.WISHLIST and data.get("applied_date") is None:
        data["applied_date"] = utcnow().date()

    application = JobApplication(user_id=user_id, status=status, **data)
    db.add(application)
    db.flush()
    db.add(
        StatusHistory(
            application_id=application.id,
            old_status=None,
            new_status=status,
            note="Application created",
        )
    )
    db.commit()
    db.refresh(application)
    return application


def list_applications(
    db: Session,
    user_id: int,
    filters: ApplicationFilters,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[JobApplication], int, int]:
    stmt = select(JobApplication).where(JobApplication.user_id == user_id)

    if filters.status:
        stmt = stmt.where(JobApplication.status == filters.status)
    if filters.job_type:
        stmt = stmt.where(JobApplication.job_type == filters.job_type)
    if filters.source:
        stmt = stmt.where(func.lower(JobApplication.source) == filters.source.lower())
    if filters.applied_from:
        stmt = stmt.where(JobApplication.applied_date >= filters.applied_from)
    if filters.applied_to:
        stmt = stmt.where(JobApplication.applied_date <= filters.applied_to)
    if filters.q:
        term = filters.q.strip().lower()
        stmt = stmt.where(
            func.lower(JobApplication.company_name).contains(term, autoescape=True)
            | func.lower(JobApplication.job_title).contains(term, autoescape=True)
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    sort_col = SORT_COLUMNS[filters.sort_by]
    primary = sort_col.asc() if filters.order == "asc" else sort_col.desc()
    stmt = stmt.order_by(primary.nulls_last(), JobApplication.id.desc())
    stmt = stmt.limit(page_size).offset((page - 1) * page_size)

    items = list(db.scalars(stmt))
    pages = math.ceil(total / page_size) if total else 0
    return items, total, pages


def _record_status_change(
    db: Session, application: JobApplication, new_status: ApplicationStatus, note: str | None
) -> None:
    """Apply a status transition + history row + notification. Caller commits."""
    old_status = application.status
    application.status = new_status
    if old_status == ApplicationStatus.WISHLIST and application.applied_date is None:
        application.applied_date = utcnow().date()
    db.add(
        StatusHistory(
            application_id=application.id, old_status=old_status, new_status=new_status, note=note
        )
    )
    add_notification(
        db,
        user_id=application.user_id,
        title=f"{application.company_name}: status changed to {new_status.value}",
        message=f"{application.job_title} moved from {old_status.value} to {new_status.value}.",
        type_=NotificationType.STATUS_CHANGE,
        application_id=application.id,
    )


def change_status(
    db: Session, application: JobApplication, new_status: ApplicationStatus, note: str | None = None
) -> JobApplication:
    if application.status == new_status:
        raise BadRequestError(f"Application is already in status '{new_status.value}'")
    _record_status_change(db, application, new_status, note)
    db.commit()
    db.refresh(application)
    return application


def update_application(
    db: Session, application: JobApplication, payload: ApplicationUpdate
) -> JobApplication:
    data = payload.model_dump(exclude_unset=True)
    new_status = data.pop("status", None)
    status_note = data.pop("status_note", None)

    # ---- validate everything BEFORE touching the instance, so a rejected update changes nothing
    if new_status is not None and new_status == application.status:
        # same contract as POST /applications/{id}/status
        raise BadRequestError(f"Application is already in status '{new_status.value}'")

    salary_min = data.get("salary_min", application.salary_min)
    salary_max = data.get("salary_max", application.salary_max)
    if salary_min is not None and salary_max is not None and salary_min > salary_max:
        raise BadRequestError("salary_min must be <= salary_max")

    # ---- apply atomically (one commit: field changes + history + notification)
    for field, value in data.items():
        setattr(application, field, value)
    if new_status is not None:
        _record_status_change(db, application, new_status, status_note)

    db.commit()
    db.refresh(application)
    return application


def delete_application(db: Session, application: JobApplication) -> None:
    db.delete(application)
    db.commit()


def get_history(db: Session, application: JobApplication) -> list[StatusHistory]:
    return list(
        db.scalars(
            select(StatusHistory)
            .where(StatusHistory.application_id == application.id)
            .order_by(StatusHistory.changed_at, StatusHistory.id)
        )
    )
