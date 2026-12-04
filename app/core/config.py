import logging
from enum import Enum
from functools import lru_cache
from typing import Annotated

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

logger = logging.getLogger("job_tracker.config")

MIN_SECRET_KEY_LENGTH = 32
MIN_PROD_BCRYPT_ROUNDS = 10

# Values that must never be accepted as a production secret / credential
_INSECURE_SECRETS = {
    "change-me",
    "changeme",
    "secret",
    "secret-key",
    "dev-only-insecure-secret-change-me",
    "dev-only-change-me-before-deploying",
    "change-me-to-a-long-random-string",
    "test-secret-key",
}
_DEV_SECRET_KEY = "dev-only-insecure-secret-not-for-production-use-0000"
_DEV_DATABASE_URL = "postgresql+psycopg2://postgres:postgres@localhost:5432/job_tracker"


class Environment(str, Enum):
    DEVELOPMENT = "development"
    TESTING = "testing"
    PRODUCTION = "production"


class ConfigurationError(ValueError):
    """Raised at startup when the configuration is unsafe or incomplete."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ENVIRONMENT: Environment = Environment.DEVELOPMENT

    PROJECT_NAME: str = "Job Application Tracker API"
    VERSION: str = "1.2.0"
    API_V1_PREFIX: str = "/api/v1"
    LOG_LEVEL: str = "INFO"

    # No insecure fallbacks: empty means "not configured". Development fills in a local default,
    # production refuses to start.
    DATABASE_URL: str = ""
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    BCRYPT_ROUNDS: int = 12

    # Comma separated list or JSON list, e.g. "https://app.example.com,https://admin.example.com"
    CORS_ORIGINS: Annotated[list[str], NoDecode] = []

    # Embedded scheduler (runs inside the API process). Defaults: on in development, off in
    # production, where the dedicated worker (`python -m app.worker`) delivers reminders.
    ENABLE_SCHEDULER: bool | None = None
    SCHEDULER_INTERVAL_SECONDS: int = 60
    INTERVIEW_REMINDER_HOURS_BEFORE: int = 24

    # Create tables with create_all() on startup. Only for development/testing; production uses Alembic.
    AUTO_CREATE_TABLES: bool | None = None

    # ---- rate limiting (shared store => safe with many API replicas) ----------------------------
    RATE_LIMIT_ENABLED: bool = True
    # Redis URL, e.g. redis://:password@redis:6379/0 . Required in production; in development the
    # limiter falls back to a per-process memory store (NOT distributed).
    REDIS_URL: str = ""
    RATE_LIMIT_LOGIN_PER_IP: int = 20  # per minute
    RATE_LIMIT_LOGIN_PER_ACCOUNT: int = 10  # per 15 minutes (credential stuffing / brute force)
    RATE_LIMIT_REGISTER_PER_IP: int = 20  # per hour
    RATE_LIMIT_API_PER_USER: int = 600  # per minute, authenticated requests
    # Number of reverse proxies in front of the API whose X-Forwarded-For entry is trusted.
    # 0 (default) ignores the header, so clients cannot spoof their address.
    TRUSTED_PROXY_COUNT: int = 0

    # Requests with a larger body are rejected with 413 before they are parsed.
    MAX_REQUEST_BYTES: int = 1_048_576

    # Reminder delivery retries. After this many failed attempts a reminder is dead-lettered
    # (failed_at is set, it is no longer retried automatically and shows up in /health/worker).
    REMINDER_MAX_ATTEMPTS: int = 5
    REMINDER_RETRY_BASE_SECONDS: float = 30.0
    WORKER_HEARTBEAT_FILE: str = "/tmp/worker-heartbeat"

    DB_CONNECT_RETRIES: int = 30
    DB_CONNECT_RETRY_DELAY_SECONDS: float = 2.0

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _split_origins(cls, v):
        if v is None or v == "":
            return []
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("["):
                import json

                return json.loads(v)
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @field_validator("CORS_ORIGINS")
    @classmethod
    def _normalise_origins(cls, v: list[str]) -> list[str]:
        return [o.strip().rstrip("/") for o in v]

    @model_validator(mode="after")
    def _apply_defaults_and_validate(self):
        prod = self.ENVIRONMENT == Environment.PRODUCTION
        problems: list[str] = []

        if self.ENABLE_SCHEDULER is None:
            self.ENABLE_SCHEDULER = not prod
        if self.AUTO_CREATE_TABLES is None:
            self.AUTO_CREATE_TABLES = not prod

        if prod:
            secret = self.SECRET_KEY
            if not secret:
                problems.append("SECRET_KEY is required in production")
            elif len(secret) < MIN_SECRET_KEY_LENGTH:
                problems.append(f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters")
            elif secret.lower() in _INSECURE_SECRETS or len(set(secret)) < 8:
                problems.append("SECRET_KEY is a known/weak value; generate a random one")

            if not self.DATABASE_URL:
                problems.append("DATABASE_URL is required in production")
            elif "postgres:postgres@" in self.DATABASE_URL:
                problems.append("DATABASE_URL uses the default postgres:postgres credentials")

            if not self.CORS_ORIGINS:
                problems.append("CORS_ORIGINS must list the allowed origins explicitly in production")
            elif any(o == "*" for o in self.CORS_ORIGINS):
                problems.append("Wildcard CORS ('*') is not allowed in production")

            if self.BCRYPT_ROUNDS < MIN_PROD_BCRYPT_ROUNDS:
                problems.append(f"BCRYPT_ROUNDS must be >= {MIN_PROD_BCRYPT_ROUNDS} in production")
            if self.AUTO_CREATE_TABLES:
                problems.append("AUTO_CREATE_TABLES must be false in production; use Alembic migrations")
            if not self.RATE_LIMIT_ENABLED:
                problems.append("RATE_LIMIT_ENABLED must be true in production")
            elif not self.REDIS_URL:
                problems.append("REDIS_URL is required in production (distributed rate limiting)")
            elif not self.REDIS_URL.startswith(("redis://", "rediss://", "unix://")):
                problems.append("REDIS_URL must start with redis://, rediss:// or unix://")
        else:
            if not self.SECRET_KEY:
                self.SECRET_KEY = _DEV_SECRET_KEY
            if not self.DATABASE_URL:
                self.DATABASE_URL = _DEV_DATABASE_URL

        if self.ACCESS_TOKEN_EXPIRE_MINUTES <= 0:
            problems.append("ACCESS_TOKEN_EXPIRE_MINUTES must be positive")
        if self.SCHEDULER_INTERVAL_SECONDS <= 0:
            problems.append("SCHEDULER_INTERVAL_SECONDS must be positive")
        if self.REMINDER_MAX_ATTEMPTS < 1:
            problems.append("REMINDER_MAX_ATTEMPTS must be >= 1")
        if self.TRUSTED_PROXY_COUNT < 0:
            problems.append("TRUSTED_PROXY_COUNT must be >= 0")
        if self.MAX_REQUEST_BYTES < 1024:
            problems.append("MAX_REQUEST_BYTES must be >= 1024")
        for name in ("RATE_LIMIT_LOGIN_PER_IP", "RATE_LIMIT_LOGIN_PER_ACCOUNT", "RATE_LIMIT_REGISTER_PER_IP",
                     "RATE_LIMIT_API_PER_USER"):
            if getattr(self, name) < 1:
                problems.append(f"{name} must be >= 1")
        if not 4 <= self.BCRYPT_ROUNDS <= 20:
            problems.append("BCRYPT_ROUNDS must be between 4 and 20")

        if problems:
            raise ConfigurationError("Invalid configuration: " + "; ".join(problems))

        if prod and self.ENABLE_SCHEDULER:
            logger.warning(
                "Embedded scheduler is enabled in production. Run it in only ONE API process, "
                "or disable it and use the dedicated worker (python -m app.worker)."
            )
        return self

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == Environment.PRODUCTION


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
