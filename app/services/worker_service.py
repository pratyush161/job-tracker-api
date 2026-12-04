"""Worker heartbeats and monitoring queries."""
import logging
import os
import socket
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.utils import utcnow
from app.models.reminder import Reminder
from app.models.worker_heartbeat import WorkerHeartbeat

logger = logging.getLogger("job_tracker.worker")

WORKER_ID = f"{socket.gethostname()}-{os.getpid()}"[:100]


def stale_after_seconds(interval_seconds: float) -> float:
    """A worker counts as alive for three missed ticks (+ slack for a slow tick)."""
    return interval_seconds * 3 + 30


def touch_heartbeat_file(path: str | None = None) -> None:
    """Liveness marker for the container HEALTHCHECK (works even while the database is down)."""
    target = Path(path or settings.WORKER_HEARTBEAT_FILE)
    try:
        target.touch()
        os.utime(target, None)
    except OSError:
        logger.warning("Could not update heartbeat file %s", target)


def heartbeat_file_is_fresh(interval_seconds: float, path: str | None = None, now: float | None = None) -> bool:
    import time

    target = Path(path or settings.WORKER_HEARTBEAT_FILE)
    try:
        age = (now if now is not None else time.time()) - target.stat().st_mtime
    except OSError:
        return False
    return age <= stale_after_seconds(interval_seconds)


def record_heartbeat(db: Session, delivered: int = 0, error: str | None = None, worker_id: str = WORKER_ID) -> None:
    """Upsert this worker's heartbeat. Never raises: monitoring must not break delivery."""
    try:
        row = db.get(WorkerHeartbeat, worker_id)
        now = utcnow()
        if row is None:
            row = WorkerHeartbeat(worker_id=worker_id, started_at=now, last_beat_at=now, ticks=0, last_delivered=0)
            db.add(row)
        row.last_beat_at = now
        row.ticks = (row.ticks or 0) + 1
        row.last_delivered = delivered
        row.last_error = error[:500] if error else None
        db.commit()
    except Exception:
        db.rollback()
        logger.warning("Could not record worker heartbeat", exc_info=True)


def get_worker_status(db: Session, interval_seconds: float) -> dict:
    now = utcnow()
    cutoff = now - timedelta(seconds=stale_after_seconds(interval_seconds))
    alive = db.scalar(select(func.count()).select_from(WorkerHeartbeat).where(WorkerHeartbeat.last_beat_at >= cutoff)) or 0
    last_beat = db.scalar(select(func.max(WorkerHeartbeat.last_beat_at)))
    failed = db.scalar(select(func.count()).select_from(Reminder).where(Reminder.failed_at.is_not(None))) or 0
    overdue = db.scalar(
        select(func.count())
        .select_from(Reminder)
        .where(
            Reminder.notified.is_(False),
            Reminder.is_completed.is_(False),
            Reminder.failed_at.is_(None),
            Reminder.remind_at <= now - timedelta(seconds=stale_after_seconds(interval_seconds)),
        )
    ) or 0
    return {
        "status": "ok" if alive else "no_live_worker",
        "alive_workers": alive,
        "last_heartbeat": last_beat.isoformat() if last_beat else None,
        "failed_reminders": failed,
        "overdue_pending_reminders": overdue,
    }
