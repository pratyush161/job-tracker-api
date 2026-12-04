"""Reminder delivery loop, shared by the dedicated worker (python -m app.worker) and the optional
embedded scheduler. Safe to run in several processes at once: delivery claims rows with
SELECT ... FOR UPDATE SKIP LOCKED and writes idempotent notifications (see reminder_service)."""
import asyncio
import logging

from app.db.session import SessionLocal
from app.services import worker_service
from app.services.reminder_service import process_due_reminders

logger = logging.getLogger("job_tracker.scheduler")


def run_once() -> int:
    """One scheduler tick: deliver due reminders, then record a heartbeat (file + database)."""
    delivered, error = 0, None
    with SessionLocal() as db:
        try:
            delivered = process_due_reminders(db)
        except Exception as exc:
            error = type(exc).__name__
            logger.exception("Reminder processing failed")
            db.rollback()
        worker_service.record_heartbeat(db, delivered=delivered, error=error)
    if error is None:
        worker_service.touch_heartbeat_file()  # only a *healthy* tick keeps the container healthy
        logger.info("tick ok delivered=%s worker=%s", delivered, worker_service.WORKER_ID)
    return delivered


async def scheduler_loop(interval_seconds: float, stop: asyncio.Event) -> None:
    """Run until ``stop`` is set. The current tick always finishes first (graceful shutdown)."""
    logger.info("Reminder scheduler started (interval=%ss)", interval_seconds)
    while not stop.is_set():
        try:
            await asyncio.to_thread(run_once)
        except Exception:  # a failing tick must never kill the loop
            logger.exception("Scheduler tick failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            pass
    logger.info("Reminder scheduler stopped")
