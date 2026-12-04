from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import InterviewStatus, InterviewType
from app.schemas.common import OptionalHttpUrl, OptionalText, UTCDatetime


class InterviewCreate(BaseModel):
    interview_type: InterviewType = InterviewType.OTHER
    scheduled_at: UTCDatetime
    duration_minutes: int = Field(default=60, gt=0, le=1440)
    location: OptionalText = Field(default=None, max_length=255)
    meeting_link: OptionalHttpUrl = Field(default=None, max_length=1000)
    interviewer_name: OptionalText = Field(default=None, max_length=255)
    notes: OptionalText = None


class InterviewUpdate(BaseModel):
    interview_type: InterviewType | None = None
    scheduled_at: UTCDatetime | None = None
    duration_minutes: int | None = Field(default=None, gt=0, le=1440)
    location: OptionalText = Field(default=None, max_length=255)
    meeting_link: OptionalHttpUrl = Field(default=None, max_length=1000)
    interviewer_name: OptionalText = Field(default=None, max_length=255)
    notes: OptionalText = None
    feedback: OptionalText = None
    status: InterviewStatus | None = None

    @model_validator(mode="after")
    def no_null_required(self):
        for name in ("interview_type", "scheduled_at", "duration_minutes", "status"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class InterviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: int
    interview_type: InterviewType
    status: InterviewStatus
    scheduled_at: datetime
    end_time: datetime
    duration_minutes: int
    location: str | None
    meeting_link: str | None
    interviewer_name: str | None
    notes: str | None
    feedback: str | None
    created_at: datetime
    updated_at: datetime
