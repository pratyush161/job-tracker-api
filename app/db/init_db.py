from app.db import models_registry  # noqa: F401  (registers all models on Base.metadata)
from app.db.base import Base
from app.db.session import engine


def init_db() -> None:
    """Create tables directly from the models.

    DEVELOPMENT/TESTING ONLY (guarded by AUTO_CREATE_TABLES). Production schemas are managed
    exclusively by Alembic migrations - see app/db/migrate.py.
    """
    with engine.begin() as conn:
        Base.metadata.create_all(bind=conn)
