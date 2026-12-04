import logging
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AuthenticationError, ConflictError, PermissionDeniedError
from app.core.logging import mask_email
from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.user import UserCreate

logger = logging.getLogger("job_tracker.auth")


@lru_cache
def _dummy_hash() -> str:
    return hash_password("not-a-real-password-0")


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def register_user(db: Session, payload: UserCreate) -> User:
    email = payload.email.strip().lower()
    if get_user_by_email(db, email):
        raise ConflictError("A user with this email already exists")
    user = User(email=email, full_name=payload.full_name, hashed_password=hash_password(payload.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        # Two concurrent registrations passed the check above; the unique index decided the winner.
        db.rollback()
        raise ConflictError("A user with this email already exists")
    db.refresh(user)
    logger.info("User registered (id=%s)", user.id)
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    user = get_user_by_email(db, email)
    # Always run one bcrypt verification so response time does not reveal whether the email exists
    hashed = user.hashed_password if user else _dummy_hash()
    password_ok = verify_password(password, hashed)
    if not user or not password_ok:
        logger.warning("Failed login attempt for %s", mask_email(email))
        raise AuthenticationError()
    if not user.is_active:
        logger.warning("Login refused for disabled user id=%s", user.id)
        raise PermissionDeniedError("Account is disabled")
    return user
