from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import DateTime, Enum as SAEnum, TypeDecorator


class UTCDateTime(TypeDecorator):
    """Stores UTC as naive timestamps and always returns timezone-aware UTC datetimes.

    Behaves identically on PostgreSQL and SQLite (used by the test-suite).
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc)


def enum_column(enum_cls: type[Enum], length: int = 30) -> SAEnum:
    """Portable enum stored as VARCHAR (no native PG enum => painless migrations)."""
    return SAEnum(
        enum_cls,
        native_enum=False,
        length=length,
        values_callable=lambda e: [m.value for m in e],
        validate_strings=True,
    )
