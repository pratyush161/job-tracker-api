from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DbSession
from app.schemas.dashboard import (
    DashboardSummary,
    SourceCount,
    Statistics,
    TimelinePoint,
    UpcomingItems,
)
from app.services import dashboard_service

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("/summary", response_model=DashboardSummary)
def summary(db: DbSession, user: CurrentUser):
    """Headline numbers: totals, per-status counts, response/interview/offer rates."""
    return dashboard_service.get_summary(db, user.id)


@router.get("/statistics", response_model=Statistics)
def statistics(db: DbSession, user: CurrentUser):
    """Conversion funnel, average response time, interview and salary stats."""
    return dashboard_service.get_statistics(db, user.id)


@router.get("/timeline", response_model=list[TimelinePoint])
def timeline(db: DbSession, user: CurrentUser, months: Annotated[int, Query(ge=1, le=24)] = 6):
    """Applications submitted per month (zero-filled)."""
    return dashboard_service.get_timeline(db, user.id, months)


@router.get("/sources", response_model=list[SourceCount])
def sources(db: DbSession, user: CurrentUser):
    return dashboard_service.get_sources(db, user.id)


@router.get("/upcoming", response_model=UpcomingItems)
def upcoming(db: DbSession, user: CurrentUser, days: Annotated[int, Query(ge=1, le=90)] = 7):
    """Interviews and reminders happening within the next N days."""
    return dashboard_service.get_upcoming(db, user.id, days)
