from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.core.utils import utcnow
from app.models.enums import ApplicationStatus, JobType
from app.schemas.common import MAX_INT, CurrencyCode, NonBlankStr, OptionalHttpUrl, OptionalText


def _check_applied_date(value: date | None) -> date | None:
    # one day of slack covers clients that are ahead of UTC
    if value is not None and value > utcnow().date() + timedelta(days=1):
        raise ValueError("applied_date cannot be in the future")
    return value


class ApplicationBase(BaseModel):
    company_name: NonBlankStr = Field(max_length=255)
    job_title: NonBlankStr = Field(max_length=255)
    job_url: OptionalHttpUrl = Field(default=None, max_length=1000)
    location: OptionalText = Field(default=None, max_length=255)
    job_type: JobType | None = None
    source: OptionalText = Field(default=None, max_length=100)
    salary_min: int | None = Field(default=None, ge=0, le=MAX_INT)
    salary_max: int | None = Field(default=None, ge=0, le=MAX_INT)
    currency: CurrencyCode = "USD"
    applied_date: date | None = None
    contact_name: OptionalText = Field(default=None, max_length=255)
    contact_email: EmailStr | None = None
    notes: OptionalText = None

    _validate_applied_date = field_validator("applied_date")(_check_applied_date)


class ApplicationCreate(ApplicationBase):
    status: ApplicationStatus = ApplicationStatus.APPLIED

    @model_validator(mode="after")
    def check_salary(self):
        if self.salary_min is not None and self.salary_max is not None and self.salary_min > self.salary_max:
            raise ValueError("salary_min must be <= salary_max")
        return self


class ApplicationUpdate(BaseModel):
    """Partial update: only the fields that are sent are changed."""

    company_name: NonBlankStr | None = Field(default=None, max_length=255)
    job_title: NonBlankStr | None = Field(default=None, max_length=255)
    job_url: OptionalHttpUrl = Field(default=None, max_length=1000)
    location: OptionalText = Field(default=None, max_length=255)
    job_type: JobType | None = None
    source: OptionalText = Field(default=None, max_length=100)
    salary_min: int | None = Field(default=None, ge=0, le=MAX_INT)
    salary_max: int | None = Field(default=None, ge=0, le=MAX_INT)
    currency: CurrencyCode | None = None
    applied_date: date | None = None
    contact_name: OptionalText = Field(default=None, max_length=255)
    contact_email: EmailStr | None = None
    notes: OptionalText = None
    status: ApplicationStatus | None = None
    status_note: OptionalText = Field(default=None, max_length=500)

    _validate_applied_date = field_validator("applied_date")(_check_applied_date)

    @model_validator(mode="after")
    def check(self):
        for name in ("company_name", "job_title", "currency", "status"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        if self.salary_min is not None and self.salary_max is not None and self.salary_min > self.salary_max:
            raise ValueError("salary_min must be <= salary_max")
        return self


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_name: str
    job_title: str
    job_url: str | None
    location: str | None
    job_type: JobType | None
    source: str | None
    salary_min: int | None
    salary_max: int | None
    currency: str
    status: ApplicationStatus
    applied_date: date | None
    contact_name: str | None
    contact_email: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class StatusChange(BaseModel):
    status: ApplicationStatus
    note: OptionalText = Field(default=None, max_length=500)


class StatusHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: int
    old_status: ApplicationStatus | None
    new_status: ApplicationStatus
    note: str | None
    changed_at: datetime


class ApplicationFilters(BaseModel):
    status: ApplicationStatus | None = None
    q: str | None = None
    source: str | None = None
    job_type: JobType | None = None
    applied_from: date | None = None
    applied_to: date | None = None
    sort_by: Literal["created_at", "updated_at", "applied_date", "company_name", "job_title"] = "created_at"
    order: Literal["asc", "desc"] = "desc"
