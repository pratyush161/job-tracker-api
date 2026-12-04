from datetime import datetime, timezone
from typing import Annotated, Generic, TypeVar

from pydantic import AfterValidator, BaseModel, BeforeValidator, StringConstraints

from app.core.urls import validate_http_url
from app.core.utils import ensure_utc

T = TypeVar("T")

MAX_INT = 2_147_483_647  # PostgreSQL INTEGER upper bound; larger values would cause a 500
MIN_YEAR, MAX_YEAR = 2000, 2100


def _strip_or_none(value):
    """Optional text: strip whitespace and turn blank strings into None."""
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _utc_in_range(value: datetime) -> datetime:
    value = ensure_utc(value)
    if not MIN_YEAR <= value.year <= MAX_YEAR:
        raise ValueError(f"datetime must be between years {MIN_YEAR} and {MAX_YEAR}")
    return value


# Required text: surrounding whitespace is stripped, blank values are rejected
NonBlankStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
# Optional text: blank / whitespace-only => None
OptionalText = Annotated[str | None, BeforeValidator(_strip_or_none)]
# Optional link: blank => None, otherwise an absolute http(s) URL (no javascript:/data: schemes)
OptionalHttpUrl = Annotated[str | None, BeforeValidator(_strip_or_none), AfterValidator(validate_http_url)]
# ISO-4217-shaped currency code: exactly three ASCII letters, stored upper-case
CurrencyCode = Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{3}$")]
# Timezone-aware UTC datetime (naive input is assumed UTC) within a sane range
UTCDatetime = Annotated[datetime, AfterValidator(_utc_in_range)]

__all__ = [
    "MAX_INT", "NonBlankStr", "OptionalText", "OptionalHttpUrl", "CurrencyCode", "UTCDatetime", "Page", "Message", "timezone",
]


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int
    pages: int


class Message(BaseModel):
    detail: str
