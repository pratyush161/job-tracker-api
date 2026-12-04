from pydantic import BaseModel

from app.schemas.interview import InterviewOut
from app.schemas.reminder import ReminderOut


class DashboardSummary(BaseModel):
    total_applications: int
    active_applications: int
    by_status: dict[str, int]
    upcoming_interviews: int
    pending_reminders: int
    unread_notifications: int
    response_rate: float  # % of submitted applications that received any response
    interview_rate: float  # % of submitted applications that reached the interview stage
    offer_rate: float  # % of submitted applications that reached an offer


class FunnelStage(BaseModel):
    stage: str
    count: int


class SalaryStat(BaseModel):
    """Salary figures for ONE currency. Currencies are never mixed or converted."""

    currency: str
    applications: int  # applications that state at least one salary bound in this currency
    average_min: float | None
    average_max: float | None


class Statistics(BaseModel):
    funnel: list[FunnelStage]
    average_days_to_first_response: float | None
    total_interviews: int
    completed_interviews: int
    interviews_by_type: dict[str, int]
    salary_by_currency: list[SalaryStat]


class TimelinePoint(BaseModel):
    month: str  # YYYY-MM
    applications: int


class SourceCount(BaseModel):
    source: str
    count: int


class UpcomingItems(BaseModel):
    interviews: list[InterviewOut]
    reminders: list[ReminderOut]
