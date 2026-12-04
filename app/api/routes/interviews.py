from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentUser, DbSession, IdPath
from app.core.utils import ensure_utc
from app.models.enums import InterviewStatus
from app.schemas.interview import InterviewOut, InterviewUpdate
from app.services import interview_service

router = APIRouter(prefix="/interviews", tags=["Interviews"])


@router.get("", response_model=list[InterviewOut])
def list_interviews(
    db: DbSession,
    user: CurrentUser,
    status_: Annotated[InterviewStatus | None, Query(alias="status")] = None,
    upcoming_only: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
):
    return interview_service.list_interviews(
        db,
        user.id,
        status=status_,
        upcoming_only=upcoming_only,
        date_from=ensure_utc(date_from) if date_from else None,
        date_to=ensure_utc(date_to) if date_to else None,
        limit=limit,
        offset=offset,
    )


@router.get("/{interview_id}", response_model=InterviewOut)
def get_interview(interview_id: IdPath, db: DbSession, user: CurrentUser):
    return interview_service.get_interview(db, user.id, interview_id)


@router.put("/{interview_id}", response_model=InterviewOut)
@router.patch("/{interview_id}", response_model=InterviewOut)
def update_interview(interview_id: IdPath, payload: InterviewUpdate, db: DbSession, user: CurrentUser):
    """Reschedule, cancel (status=cancelled), complete (status=completed) or add feedback."""
    interview = interview_service.get_interview(db, user.id, interview_id)
    return interview_service.update_interview(db, interview, payload)


@router.delete("/{interview_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_interview(interview_id: IdPath, db: DbSession, user: CurrentUser):
    interview = interview_service.get_interview(db, user.id, interview_id)
    interview_service.delete_interview(db, interview)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
