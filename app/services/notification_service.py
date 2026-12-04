from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.enums import NotificationType
from app.models.notification import Notification


def add_notification(
    db: Session,
    user_id: int,
    title: str,
    message: str | None = None,
    type_: NotificationType = NotificationType.SYSTEM,
    application_id: int | None = None,
    reminder_id: int | None = None,
    dedupe_key: str | None = None,
) -> Notification:
    """Stage a notification on the session (caller commits)."""
    notification = Notification(
        user_id=user_id,
        title=title,
        message=message,
        type=type_,
        application_id=application_id,
        reminder_id=reminder_id,
        dedupe_key=dedupe_key,
    )
    db.add(notification)
    return notification


def list_notifications(
    db: Session, user_id: int, unread_only: bool = False, limit: int = 50, offset: int = 0
) -> list[Notification]:
    stmt = select(Notification).where(Notification.user_id == user_id)
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    stmt = stmt.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).offset(offset)
    return list(db.scalars(stmt))


def unread_count(db: Session, user_id: int) -> int:
    return db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user_id, Notification.is_read.is_(False))
    ) or 0


def get_notification(db: Session, user_id: int, notification_id: int) -> Notification:
    obj = db.scalar(
        select(Notification).where(Notification.id == notification_id, Notification.user_id == user_id)
    )
    if not obj:
        raise NotFoundError("Notification not found")
    return obj


def mark_read(db: Session, user_id: int, notification_id: int) -> Notification:
    obj = get_notification(db, user_id, notification_id)
    obj.is_read = True
    db.commit()
    db.refresh(obj)
    return obj


def mark_all_read(db: Session, user_id: int) -> int:
    result = db.execute(
        update(Notification)
        .where(Notification.user_id == user_id, Notification.is_read.is_(False))
        .values(is_read=True)
    )
    db.commit()
    return result.rowcount or 0


def delete_notification(db: Session, user_id: int, notification_id: int) -> None:
    obj = get_notification(db, user_id, notification_id)
    db.delete(obj)
    db.commit()
