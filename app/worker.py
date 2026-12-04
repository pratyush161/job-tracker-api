"""Dedicated reminder worker:  python -m app.worker

Run it as its own container/process instead of enabling the scheduler inside every API replica.
Several workers may run concurrently without producing duplicate notifications.
"""
import argparse
import asyncio
import logging
import signal
import sys

from app.core.config import settings
from app.core.logging import configure_logging
from app.db.migrate import is_up_to_date
from app.db.session import wait_for_db
from app.scheduler import scheduler_loop

logger = logging.getLogger("job_tracker.worker")


async def _run() -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # e.g. Windows
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
    await scheduler_loop(settings.SCHEDULER_INTERVAL_SECONDS, stop)


def healthcheck() -> int:
    """Container HEALTHCHECK: exit 0 only if a healthy tick happened recently."""
    from app.services.worker_service import heartbeat_file_is_fresh

    return 0 if heartbeat_file_is_fresh(settings.SCHEDULER_INTERVAL_SECONDS) else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Reminder worker")
    parser.add_argument("--healthcheck", action="store_true", help="exit 0 if the worker ticked recently")
    if parser.parse_args().healthcheck:
        sys.exit(healthcheck())
    configure_logging(settings.LOG_LEVEL)
    logger.info("Starting reminder worker (environment=%s)", settings.ENVIRONMENT.value)
    wait_for_db()
    if not settings.AUTO_CREATE_TABLES and not is_up_to_date():
        raise SystemExit("Database schema is not at the latest migration. Run: python -m app.db.migrate")
    asyncio.run(_run())
    logger.info("Worker shut down cleanly")


if __name__ == "__main__":
    main()
