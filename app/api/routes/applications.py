from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentUser, DbSession, IdPath
from app.models.enums import ApplicationStatus, InterviewStatus, JobType
from app.schemas.application import (
    ApplicationCreate,
    ApplicationFilters,
    ApplicationOut,
    ApplicationUpdate,
    StatusChange,
    StatusHistoryOut,
)
from app.schemas.common import Page
from app.schemas.interview import InterviewCreate, InterviewOut
from app.services import application_service, interview_service

router = APIRouter(prefix="/applications", tags=["Applications"])


@router.post("", response_model=ApplicationOut, status_code=status.HTTP_201_CREATED)
def create_application(payload: ApplicationCreate, db: DbSession, user: CurrentUser):
    return application_service.create_application(db, user.id, payload)


@router.get("", response_model=Page[ApplicationOut])
def list_applications(
    db: DbSession,
    user: CurrentUser,
    status_: Annotated[ApplicationStatus | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(max_length=100, description="Search company name or job title")] = None,
    source: Annotated[str | None, Query(max_length=100)] = None,
    job_type: JobType | None = None,
    applied_from: date | None = None,
    applied_to: date | None = None,
    sort_by: Literal["created_at", "updated_at", "applied_date", "company_name", "job_title"] = "created_at",
    order: Literal["asc", "desc"] = "desc",
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    filters = ApplicationFilters(
        status=status_,
        q=q,
        source=source,
        job_type=job_type,
        applied_from=applied_from,
        applied_to=applied_to,
        sort_by=sort_by,
        order=order,
    )
    items, total, pages = application_service.list_applications(db, user.id, filters, page, page_size)
    return Page[ApplicationOut](
        items=items, total=total, page=page, page_size=page_size, pages=pages
    )


@router.get("/{application_id}", response_model=ApplicationOut)
def get_application(application_id: IdPath, db: DbSession, user: CurrentUser):
    return application_service.get_application(db, user.id, application_id)


@router.put("/{application_id}", response_model=ApplicationOut)
@router.patch("/{application_id}", response_model=ApplicationOut)
def update_application(
    application_id: IdPath, payload: ApplicationUpdate, db: DbSession, user: CurrentUser
):
    """Partial update (PUT and PATCH behave the same). Changing `status` is recorded in the history."""
    application = application_service.get_application(db, user.id, application_id)
    return application_service.update_application(db, application, payload)


@router.delete("/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application(application_id: IdPath, db: DbSession, user: CurrentUser):
    application = application_service.get_application(db, user.id, application_id)
    application_service.delete_application(db, application)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- status tracking ---------------------------------------------------------------------
@router.post("/{application_id}/status", response_model=ApplicationOut)
def change_status(application_id: IdPath, payload: StatusChange, db: DbSession, user: CurrentUser):
    application = application_service.get_application(db, user.id, application_id)
    return application_service.change_status(db, application, payload.status, payload.note)


@router.get("/{application_id}/history", response_model=list[StatusHistoryOut])
def status_history(application_id: IdPath, db: DbSession, user: CurrentUser):
    """Chronological list of every status transition."""
    application = application_service.get_application(db, user.id, application_id)
    return application_service.get_history(db, application)


# ---- interviews nested under an application ---------------------------------------------
@router.post(
    "/{application_id}/interviews", response_model=InterviewOut, status_code=status.HTTP_201_CREATED
)
def schedule_interview(
    application_id: IdPath, payload: InterviewCreate, db: DbSession, user: CurrentUser
):
    application = application_service.get_application(db, user.id, application_id)
    return interview_service.schedule_interview(db, user.id, application, payload)


@router.get("/{application_id}/interviews", response_model=list[InterviewOut])
def list_application_interviews(
    application_id: IdPath,
    db: DbSession,
    user: CurrentUser,
    status_: Annotated[InterviewStatus | None, Query(alias="status")] = None,
):
    application_service.get_application(db, user.id, application_id)
    return interview_service.list_interviews(
        db, user.id, application_id=application_id, status=status_
    )
