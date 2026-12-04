from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentUser, DbSession, IdPath
from app.schemas.common import Message
from app.schemas.notification import NotificationOut, UnreadCount
from app.services import notification_service, reminder_service

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("", response_model=list[NotificationOut])
def list_notifications(
    db: DbSession,
    user: CurrentUser,
    unread_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
):
    # Make sure reminders that came due since the last scheduler tick are delivered
    reminder_service.process_due_reminders(db, user_id=user.id)
    return notification_service.list_notifications(db, user.id, unread_only, limit, offset)


@router.get("/unread-count", response_model=UnreadCount)
def unread_count(db: DbSession, user: CurrentUser):
    reminder_service.process_due_reminders(db, user_id=user.id)
    return UnreadCount(unread=notification_service.unread_count(db, user.id))


@router.post("/read-all", response_model=Message)
def mark_all_read(db: DbSession, user: CurrentUser):
    updated = notification_service.mark_all_read(db, user.id)
    return Message(detail=f"{updated} notification(s) marked as read")


@router.patch("/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: IdPath, db: DbSession, user: CurrentUser):
    return notification_service.mark_read(db, user.id, notification_id)


@router.delete("/{notification_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_notification(notification_id: IdPath, db: DbSession, user: CurrentUser):
    notification_service.delete_notification(db, user.id, notification_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
