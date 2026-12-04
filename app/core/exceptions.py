"""Domain exceptions raised by the service layer and mapped to HTTP responses in main.py."""


class AppError(Exception):
    status_code = 400
    default_detail = "Bad request"

    def __init__(self, detail: str | None = None, headers: dict[str, str] | None = None):
        self.detail = detail or self.default_detail
        self.headers = headers
        super().__init__(self.detail)


class NotFoundError(AppError):
    status_code = 404
    default_detail = "Resource not found"


class ConflictError(AppError):
    status_code = 409
    default_detail = "Conflict"


class BadRequestError(AppError):
    status_code = 400


class AuthenticationError(AppError):
    status_code = 401
    default_detail = "Incorrect email or password"


class PermissionDeniedError(AppError):
    status_code = 403
    default_detail = "Not allowed"


class RateLimitError(AppError):
    status_code = 429
    default_detail = "Too many requests. Please try again later."

    def __init__(self, retry_after: int, detail: str | None = None):
        super().__init__(detail, headers={"Retry-After": str(max(int(retry_after), 1))})
        self.retry_after = retry_after


class ServiceUnavailableError(AppError):
    status_code = 503
    default_detail = "Service temporarily unavailable"
