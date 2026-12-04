from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import MAX_INT, NonBlankStr, OptionalText, UTCDatetime


class ReminderCreate(BaseModel):
    title: NonBlankStr = Field(max_length=255)
    message: OptionalText = None
    remind_at: UTCDatetime
    application_id: int | None = Field(default=None, ge=1, le=MAX_INT)


class ReminderUpdate(BaseModel):
    title: NonBlankStr | None = Field(default=None, max_length=255)
    message: OptionalText = None
    remind_at: UTCDatetime | None = None
    is_completed: bool | None = None

    @model_validator(mode="after")
    def no_null_required(self):
        for name in ("title", "remind_at", "is_completed"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class ReminderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: int | None
    interview_id: int | None
    title: str
    message: str | None
    remind_at: datetime
    is_completed: bool
    notified: bool
    attempts: int
    failed_at: datetime | None
    created_at: datetime
    updated_at: datetime
