from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import NotificationType


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: NotificationType
    title: str
    message: str | None
    application_id: int | None
    reminder_id: int | None
    is_read: bool
    created_at: datetime


class UnreadCount(BaseModel):
    unread: int
