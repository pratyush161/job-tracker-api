"""integrity constraints, idempotent notifications, scheduler index

Adds (all non-destructive; existing rows are kept):
  * notifications.dedupe_key (nullable, unique)  - idempotent reminder delivery
  * reminders: unique(interview_id), composite index for the scheduler's due-scan
  * interviews: duration CHECK, (user_id, scheduled_at) index
  * job_applications: salary / currency CHECK constraints

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- reminders: at most one reminder per interview ---------------------------------------
    # Detach (never delete) any pre-existing duplicates so the unique constraint can be created.
    op.execute(
        """
        UPDATE reminders SET interview_id = NULL
        WHERE id IN (
            SELECT id FROM (
                SELECT id, ROW_NUMBER() OVER (PARTITION BY interview_id ORDER BY id) AS rn
                FROM reminders WHERE interview_id IS NOT NULL
            ) ranked WHERE ranked.rn > 1
        )
        """
    )
    with op.batch_alter_table("reminders") as batch:
        batch.create_unique_constraint("uq_reminders_interview_id", ["interview_id"])
        batch.create_index("ix_reminders_due_scan", ["notified", "is_completed", "remind_at"])

    # --- notifications: idempotency key -------------------------------------------------------
    with op.batch_alter_table("notifications") as batch:
        batch.add_column(sa.Column("dedupe_key", sa.String(length=255), nullable=True))
        batch.create_unique_constraint("uq_notifications_dedupe_key", ["dedupe_key"])

    # --- interviews -----------------------------------------------------------------------------
    with op.batch_alter_table("interviews") as batch:
        batch.create_check_constraint("ck_interviews_duration", "duration_minutes > 0 AND duration_minutes <= 1440")
        batch.create_index("ix_interviews_user_id_scheduled_at", ["user_id", "scheduled_at"])

    # --- job applications -----------------------------------------------------------------------
    with op.batch_alter_table("job_applications") as batch:
        batch.create_check_constraint("ck_job_applications_salary_min", "salary_min IS NULL OR salary_min >= 0")
        batch.create_check_constraint("ck_job_applications_salary_max", "salary_max IS NULL OR salary_max >= 0")
        batch.create_check_constraint(
            "ck_job_applications_salary_range",
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
        )
        batch.create_check_constraint("ck_job_applications_currency", "length(currency) = 3")


def downgrade() -> None:
    with op.batch_alter_table("job_applications") as batch:
        batch.drop_constraint("ck_job_applications_currency", type_="check")
        batch.drop_constraint("ck_job_applications_salary_range", type_="check")
        batch.drop_constraint("ck_job_applications_salary_max", type_="check")
        batch.drop_constraint("ck_job_applications_salary_min", type_="check")
    with op.batch_alter_table("interviews") as batch:
        batch.drop_index("ix_interviews_user_id_scheduled_at")
        batch.drop_constraint("ck_interviews_duration", type_="check")
    with op.batch_alter_table("notifications") as batch:
        batch.drop_constraint("uq_notifications_dedupe_key", type_="unique")
        batch.drop_column("dedupe_key")
    with op.batch_alter_table("reminders") as batch:
        batch.drop_index("ix_reminders_due_scan")
        batch.drop_constraint("uq_reminders_interview_id", type_="unique")
