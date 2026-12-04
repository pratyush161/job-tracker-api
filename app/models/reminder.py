from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.utils import utcnow
from app.db.base import Base
from app.db.types import UTCDateTime


class Reminder(Base):
    __tablename__ = "reminders"
    __table_args__ = (
        # at most one auto-generated reminder per interview (NULLs are not considered equal)
        UniqueConstraint("interview_id", name="uq_reminders_interview_id"),
        # supports the scheduler's "due and not yet delivered" scan
        Index("ix_reminders_due_scan", "notified", "is_completed", "remind_at"),
        CheckConstraint("attempts >= 0", name="ck_reminders_attempts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_applications.id", ondelete="CASCADE"), index=True
    )
    interview_id: Mapped[int | None] = mapped_column(
        ForeignKey("interviews.id", ondelete="CASCADE"), index=True
    )

    title: Mapped[str] = mapped_column(String(255))
    message: Mapped[str | None] = mapped_column(Text)
    remind_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    is_completed: Mapped[bool] = mapped_column(default=False)
    notified: Mapped[bool] = mapped_column(default=False, index=True)

    # Delivery bookkeeping (retry with backoff, then dead-letter). A reminder is only ever marked
    # ``notified`` in the same transaction that creates its notification.
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_error: Mapped[str | None] = mapped_column(String(500))  # exception class name only
    failed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)  # set => dead-lettered

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    application = relationship("JobApplication", back_populates="reminders")
    interview = relationship("Interview", back_populates="reminders")
