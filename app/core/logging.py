import logging
import sys

_CONFIGURED = False


def configure_logging(level: str = "INFO") -> None:
    """Log to stdout (12-factor / Docker friendly). Idempotent. Never log request bodies, passwords or tokens."""
    global _CONFIGURED
    if _CONFIGURED:
        logging.getLogger().setLevel(level.upper())
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    _CONFIGURED = True


def mask_email(email: str) -> str:
    """a***@example.com - enough to correlate log lines without storing the full address."""
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}" if domain else "***"
