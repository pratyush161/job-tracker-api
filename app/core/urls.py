"""URL validation for user-supplied links (job posting, meeting link)."""
from urllib.parse import urlsplit

ALLOWED_SCHEMES = ("http", "https")


def validate_http_url(value: str | None) -> str | None:
    """Accept only absolute http(s) URLs. Rejects javascript:, data:, file:, vbscript: etc.

    Stored links end up as ``href`` in clients; allowing arbitrary schemes would be a stored-XSS
    vector. Whitespace/control characters (used for scheme-obfuscation like ``java\\tscript:``) are rejected.
    """
    if value is None:
        return None
    if any(ord(c) < 33 or ord(c) == 127 for c in value):
        raise ValueError("URL must not contain spaces or control characters")
    parts = urlsplit(value)
    if parts.scheme.lower() not in ALLOWED_SCHEMES or not parts.netloc or not parts.hostname:
        raise ValueError("URL must be an absolute http:// or https:// address")
    return value
