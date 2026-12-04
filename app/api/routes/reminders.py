from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentUser, DbSession, IdPath
from app.schemas.common import Message
from app.schemas.reminder import ReminderCreate, ReminderOut, ReminderUpdate
from app.services import reminder_service

router = APIRouter(prefix="/reminders", tags=["Reminders"])


@router.post("", response_model=ReminderOut, status_code=status.HTTP_201_CREATED)
def create_reminder(payload: ReminderCreate, db: DbSession, user: CurrentUser):
    return reminder_service.create_reminder(db, user.id, payload)


@router.get("", response_model=list[ReminderOut])
def list_reminders(
    db: DbSession,
    user: CurrentUser,
    is_completed: bool | None = None,
    application_id: Annotated[int | None, Query(ge=1, le=2_147_483_647)] = None,
    upcoming_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
):
    return reminder_service.list_reminders(
        db, user.id, is_completed, application_id, upcoming_only, limit, offset
    )


@router.post("/check-due", response_model=Message)
def check_due_reminders(db: DbSession, user: CurrentUser):
    """Convert any due reminders into notifications right now (also done automatically)."""
    created = reminder_service.process_due_reminders(db, user_id=user.id)
    return Message(detail=f"{created} notification(s) created")


@router.get("/{reminder_id}", response_model=ReminderOut)
def get_reminder(reminder_id: IdPath, db: DbSession, user: CurrentUser):
    return reminder_service.get_reminder(db, user.id, reminder_id)


@router.put("/{reminder_id}", response_model=ReminderOut)
@router.patch("/{reminder_id}", response_model=ReminderOut)
def update_reminder(reminder_id: IdPath, payload: ReminderUpdate, db: DbSession, user: CurrentUser):
    reminder = reminder_service.get_reminder(db, user.id, reminder_id)
    return reminder_service.update_reminder(db, reminder, payload)


@router.delete("/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reminder(reminder_id: IdPath, db: DbSession, user: CurrentUser):
    reminder = reminder_service.get_reminder(db, user.id, reminder_id)
    reminder_service.delete_reminder(db, reminder)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
