"""Import every model so Base.metadata knows about all tables."""
from app.models import (  # noqa: F401
    application,
    interview,
    notification,
    reminder,
    status_history,
    user,
    worker_heartbeat,
)
