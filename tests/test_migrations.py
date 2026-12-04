"""Alembic migration tests (PostgreSQL for the full matrix, SQLite for the portable path)."""
import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

from app.db import models_registry  # noqa: F401
from app.db.base import Base
from app.db.migrate import (
    BASELINE_REVISION,
    alembic_config,
    current_revision,
    head_revision,
    is_up_to_date,
    upgrade_database,
)

EXPECTED_TABLES = {"users", "job_applications", "status_history", "interviews", "reminders", "notifications"}


def insert_legacy_rows(engine):
    with engine.begin() as c:
        c.execute(text("INSERT INTO users(email, full_name, hashed_password, is_active, created_at) VALUES ('keep@example.com','Keep','hash',true,now())"))
        c.execute(text("INSERT INTO job_applications(user_id, company_name, job_title, currency, status, salary_min, salary_max, created_at, updated_at) VALUES (1,'Acme','Engineer','USD','applied',10,20,now(),now())"))
        c.execute(text("INSERT INTO status_history(application_id, new_status, changed_at) VALUES (1,'applied',now())"))
        c.execute(text("INSERT INTO interviews(user_id, application_id, interview_type, status, scheduled_at, duration_minutes, created_at, updated_at) VALUES (1,1,'phone','scheduled', now() + interval '3 day', 60, now(), now())"))
        c.execute(text("INSERT INTO reminders(user_id, application_id, interview_id, title, remind_at, is_completed, notified, created_at, updated_at) VALUES (1,1,1,'old reminder', now(), false, true, now(), now())"))
        c.execute(text("INSERT INTO notifications(user_id, type, title, is_read, created_at) VALUES (1,'system','hello',false,now())"))


def row_counts(engine):
    with engine.connect() as c:
        return {t: c.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in sorted(EXPECTED_TABLES)}


def test_single_linear_history():
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(alembic_config())
    assert len(script.get_heads()) == 1
    revs = [r.revision for r in script.walk_revisions()]
    assert revs[-1] == BASELINE_REVISION and revs[0] == head_revision()


def test_upgrade_from_empty_database_matches_models(pg_url):
    upgrade_database(pg_url)
    engine = create_engine(pg_url)
    assert is_up_to_date(pg_url)
    assert EXPECTED_TABLES <= set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diffs == []  # migrations and SQLAlchemy models describe the same schema


def test_upgrade_creates_expected_constraints_and_indexes(pg_url):
    upgrade_database(pg_url)
    insp = inspect(create_engine(pg_url))
    assert "dedupe_key" in {c["name"] for c in insp.get_columns("notifications")}
    assert {u["name"] for u in insp.get_unique_constraints("reminders")} >= {"uq_reminders_interview_id"}
    assert "ix_reminders_due_scan" in {i["name"] for i in insp.get_indexes("reminders")}
    assert "ix_interviews_user_id_scheduled_at" in {i["name"] for i in insp.get_indexes("interviews")}
    checks = {c["name"] for c in insp.get_check_constraints("job_applications")}
    assert {"ck_job_applications_salary_range", "ck_job_applications_currency"} <= checks
    assert "ix_users_email" in {i["name"] for i in insp.get_indexes("users")}


def test_upgrade_is_idempotent(pg_url):
    upgrade_database(pg_url)
    upgrade_database(pg_url)
    assert current_revision(pg_url) == head_revision()


def test_existing_unversioned_database_is_baselined_and_data_preserved(pg_url):
    """The scenario of every user upgrading from the create_all() release."""
    command.upgrade(alembic_config(pg_url), BASELINE_REVISION)  # == schema created by the first release
    engine = create_engine(pg_url)
    insert_legacy_rows(engine)
    with engine.begin() as c:
        c.execute(text("DROP TABLE alembic_version"))  # first release never had one
    before = row_counts(engine)
    assert current_revision(pg_url) is None

    upgrade_database(pg_url)  # detects the legacy schema, stamps the baseline, upgrades

    assert current_revision(pg_url) == head_revision()
    assert row_counts(engine) == before  # nothing lost
    with engine.connect() as c:
        assert c.execute(text("SELECT email FROM users")).scalar() == "keep@example.com"
        assert c.execute(text("SELECT title FROM reminders")).scalar() == "old reminder"
        assert c.execute(text("SELECT dedupe_key FROM notifications")).scalar() is None  # new column, old row intact
    assert "dedupe_key" in {c["name"] for c in inspect(engine).get_columns("notifications")}


def test_legacy_duplicate_interview_reminders_are_detached_not_deleted(pg_url):
    command.upgrade(alembic_config(pg_url), BASELINE_REVISION)
    engine = create_engine(pg_url)
    insert_legacy_rows(engine)
    with engine.begin() as c:
        c.execute(text("INSERT INTO reminders(user_id, application_id, interview_id, title, remind_at, is_completed, notified, created_at, updated_at) VALUES (1,1,1,'duplicate', now(), false, false, now(), now())"))
    upgrade_database(pg_url)
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM reminders")).scalar() == 2
        assert c.execute(text("SELECT count(*) FROM reminders WHERE interview_id = 1")).scalar() == 1


def test_database_created_by_create_all_at_head_is_stamped_head(pg_url):
    engine = create_engine(pg_url)
    Base.metadata.create_all(engine)  # e.g. a development database made with AUTO_CREATE_TABLES
    upgrade_database(pg_url)
    assert current_revision(pg_url) == head_revision()


def test_partial_unknown_schema_is_refused(pg_url):
    engine = create_engine(pg_url)
    with engine.begin() as c:
        c.execute(text("CREATE TABLE users (id integer primary key)"))
    with pytest.raises(RuntimeError, match="partial/unknown schema"):
        upgrade_database(pg_url)
    with engine.connect() as c:  # and it did not touch anything
        assert c.execute(text("SELECT count(*) FROM information_schema.tables WHERE table_name='alembic_version'")).scalar() == 0


def test_downgrade_then_upgrade_preserves_data(pg_url):
    upgrade_database(pg_url)
    engine = create_engine(pg_url)
    insert_legacy_rows(engine)
    before = row_counts(engine)
    cfg = alembic_config(pg_url)
    command.downgrade(cfg, BASELINE_REVISION)
    assert current_revision(pg_url) == BASELINE_REVISION
    assert "dedupe_key" not in {c["name"] for c in inspect(engine).get_columns("notifications")}
    assert row_counts(engine) == before
    command.upgrade(cfg, "head")
    assert row_counts(engine) == before


def test_check_reports_outdated_database(pg_url):
    command.upgrade(alembic_config(pg_url), BASELINE_REVISION)
    assert is_up_to_date(pg_url) is False
    upgrade_database(pg_url)
    assert is_up_to_date(pg_url) is True


def test_sqlite_upgrade_works(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    upgrade_database(url)
    assert is_up_to_date(url)
    assert EXPECTED_TABLES <= set(inspect(create_engine(url)).get_table_names())
    upgrade_database(url)  # idempotent


def test_migration_module_cli_check(pg_url, monkeypatch):
    import app.db.migrate as migrate
    from app.db import session

    monkeypatch.setattr(migrate.settings, "DATABASE_URL", pg_url)
    monkeypatch.setattr(session, "wait_for_db", lambda *a, **k: None)
    assert migrate.main(["--check"]) == 1  # empty DB is not at head
    assert migrate.main([]) == 0
    assert migrate.main(["--check"]) == 0
