"""Programmatic Alembic helpers + CLI.

    python -m app.db.migrate            # upgrade to head (baselines legacy databases automatically)
    python -m app.db.migrate --check    # exit 1 if the database is not at head

Baselining: databases created by the first release (``create_all``) have no ``alembic_version``
table. They are detected and *stamped* at the baseline revision (no DDL, no data touched) before
upgrading, so existing data and volumes are preserved.
"""
import argparse
import logging
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from app.core.config import settings
from app.core.logging import configure_logging

logger = logging.getLogger("job_tracker.migrate")

ROOT = Path(__file__).resolve().parents[2]
BASELINE_REVISION = "0001"
LEGACY_TABLES = {"users", "job_applications", "status_history", "interviews", "reminders", "notifications"}
_ADVISORY_LOCK_ID = 7_265_001  # serialises concurrent migration runs on PostgreSQL


def alembic_config(url: str | None = None) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    if url:
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def head_revision(url: str | None = None) -> str:
    return ScriptDirectory.from_config(alembic_config(url)).get_current_head()


def current_revision(url: str | None = None) -> str | None:
    engine = create_engine(url or settings.DATABASE_URL)
    try:
        with engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()


def is_up_to_date(url: str | None = None) -> bool:
    return current_revision(url) == head_revision(url)


def _detect_baseline(url: str) -> str | None:
    """Return the revision to stamp for an un-versioned database, or None if nothing to stamp."""
    engine = create_engine(url)
    try:
        insp = inspect(engine)
        tables = set(insp.get_table_names())
        if "alembic_version" in tables:
            return None
        present = tables & LEGACY_TABLES
        if not present:
            return None  # empty database: plain upgrade creates everything
        if present != LEGACY_TABLES:
            raise RuntimeError(
                "Database has a partial/unknown schema (found tables: "
                f"{sorted(present)}). Refusing to guess; inspect it manually and run "
                "'alembic stamp <revision>' once the schema matches a known revision."
            )
        notif_cols = {c["name"] for c in insp.get_columns("notifications")}
        reminder_cols = {c["name"] for c in insp.get_columns("reminders")}
        # A schema created by create_all() from the *current* models is already at head; older
        # create_all() schemas are matched to the newest revision whose columns they contain.
        if "attempts" in reminder_cols and "worker_heartbeats" in tables:
            return "head"
        if "dedupe_key" in notif_cols:
            return "0002"
        return BASELINE_REVISION
    finally:
        engine.dispose()


def upgrade_database(url: str | None = None) -> None:
    url = url or settings.DATABASE_URL
    cfg = alembic_config(url)
    engine = create_engine(url)
    lock_conn = None
    try:
        if engine.dialect.name == "postgresql":
            lock_conn = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
            lock_conn.execute(text("SELECT pg_advisory_lock(:id)"), {"id": _ADVISORY_LOCK_ID})
        stamp = _detect_baseline(url)
        if stamp:
            logger.warning("Existing un-versioned database detected; stamping it at '%s' (no data is modified)", stamp)
            command.stamp(cfg, stamp)
        command.upgrade(cfg, "head")
        logger.info("Database is at revision %s", current_revision(url))
    finally:
        if lock_conn is not None:
            lock_conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": _ADVISORY_LOCK_ID})
            lock_conn.close()
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply database migrations")
    parser.add_argument("--check", action="store_true", help="only verify the database is at head")
    args = parser.parse_args(argv)
    configure_logging(settings.LOG_LEVEL)
    from app.db.session import wait_for_db

    wait_for_db()
    if args.check:
        ok = is_up_to_date()
        logger.info("Database is %s", "up to date" if ok else "NOT up to date")
        return 0 if ok else 1
    upgrade_database()
    return 0


if __name__ == "__main__":
    sys.exit(main())
