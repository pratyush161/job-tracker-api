"""0003 adds reminder retry columns + worker_heartbeats without touching existing rows (PostgreSQL)."""
from alembic import command
from sqlalchemy import create_engine, inspect, text

from app.db.migrate import alembic_config, current_revision, head_revision, upgrade_database


def test_0003_preserves_existing_reminders_and_sets_defaults(pg_url):
    cfg = alembic_config(pg_url)
    command.upgrade(cfg, "0002")
    engine = create_engine(pg_url)
    with engine.begin() as c:
        c.execute(text("INSERT INTO users(email, full_name, hashed_password, is_active, created_at) VALUES ('k@example.com','K','h',true,now())"))
        c.execute(text("INSERT INTO reminders(user_id, title, remind_at, is_completed, notified, created_at, updated_at) VALUES (1,'old',now(),false,false,now(),now())"))
    upgrade_database(pg_url)
    assert current_revision(pg_url) == head_revision()
    with engine.connect() as c:
        row = c.execute(text("SELECT title, attempts, next_attempt_at, failed_at, last_error FROM reminders")).one()
    assert tuple(row) == ("old", 0, None, None, None)
    assert "worker_heartbeats" in inspect(engine).get_table_names()


def test_0003_downgrade_removes_only_new_objects(pg_url):
    upgrade_database(pg_url)
    engine = create_engine(pg_url)
    command.downgrade(alembic_config(pg_url), "0002")
    cols = {c["name"] for c in inspect(engine).get_columns("reminders")}
    assert "attempts" not in cols and "title" in cols
    assert "worker_heartbeats" not in inspect(engine).get_table_names()
    upgrade_database(pg_url)  # and it can be re-applied
