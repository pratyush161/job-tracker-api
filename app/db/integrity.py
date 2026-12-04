"""Cross-user data integrity audit:  python -m app.db.integrity

The schema stores ``user_id`` on interviews, reminders and notifications as well as on their parent
application, so a bug (or manual SQL) could attach a child to another user's application. Services
always check ownership; this audit proves the stored data is consistent. Exit code 1 on violations.
"""
import logging
import sys

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger("job_tracker.integrity")

CHECKS: dict[str, str] = {
    "interviews whose user differs from their application's user": """
        SELECT count(*) FROM interviews i JOIN job_applications a ON a.id = i.application_id
        WHERE i.user_id <> a.user_id""",
    "reminders whose user differs from their application's user": """
        SELECT count(*) FROM reminders r JOIN job_applications a ON a.id = r.application_id
        WHERE r.user_id <> a.user_id""",
    "reminders whose user differs from their interview's user": """
        SELECT count(*) FROM reminders r JOIN interviews i ON i.id = r.interview_id
        WHERE r.user_id <> i.user_id""",
    "reminders whose interview belongs to another application": """
        SELECT count(*) FROM reminders r JOIN interviews i ON i.id = r.interview_id
        WHERE r.application_id IS NOT NULL AND r.application_id <> i.application_id""",
    "notifications whose user differs from their application's user": """
        SELECT count(*) FROM notifications n JOIN job_applications a ON a.id = n.application_id
        WHERE n.user_id <> a.user_id""",
    "notifications whose user differs from their reminder's user": """
        SELECT count(*) FROM notifications n JOIN reminders r ON r.id = n.reminder_id
        WHERE n.user_id <> r.user_id""",
    "applications whose current status differs from the latest history entry": """
        SELECT count(*) FROM job_applications a
        WHERE a.status <> (SELECT h.new_status FROM status_history h WHERE h.application_id = a.id
                           ORDER BY h.changed_at DESC, h.id DESC LIMIT 1)""",
}


def audit(db: Session) -> dict[str, int]:
    return {name: int(db.execute(text(sql)).scalar() or 0) for name, sql in CHECKS.items()}


def main() -> int:
    from app.db.session import SessionLocal

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    with SessionLocal() as db:
        results = audit(db)
    bad = {k: v for k, v in results.items() if v}
    for name, n in results.items():
        logger.info("%-75s %s", name, "OK" if n == 0 else f"VIOLATIONS: {n}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
