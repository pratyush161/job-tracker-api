import pytest
from pydantic import ValidationError

from app.core.config import ConfigurationError, Settings

GOOD_SECRET = "Kq8vN2xLm9Zp4RtYw7BcD1eFgH3jUaS6oXi5"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in ["ENVIRONMENT", "SECRET_KEY", "DATABASE_URL", "CORS_ORIGINS", "ENABLE_SCHEDULER",
                "AUTO_CREATE_TABLES", "BCRYPT_ROUNDS", "REDIS_URL", "RATE_LIMIT_ENABLED"]:
        monkeypatch.delenv(key, raising=False)


def prod(**overrides):
    values = dict(
        ENVIRONMENT="production",
        SECRET_KEY=GOOD_SECRET,
        DATABASE_URL="postgresql+psycopg2://app:Zx81qpLmN@db:5432/jobs",
        CORS_ORIGINS="https://app.example.com",
        BCRYPT_ROUNDS=12,
        REDIS_URL="redis://redis:6379/0",
    )
    values.update(overrides)
    return Settings(_env_file=None, **values)


def assert_rejected(match, **overrides):
    with pytest.raises(ValidationError) as exc:
        prod(**overrides)
    assert match in str(exc.value)


def test_valid_production_config_and_safe_defaults():
    s = prod()
    assert s.is_production
    assert s.ENABLE_SCHEDULER is False        # dedicated worker delivers reminders
    assert s.AUTO_CREATE_TABLES is False      # schema comes from Alembic
    assert s.CORS_ORIGINS == ["https://app.example.com"]


def test_production_requires_secret_key():
    assert_rejected("SECRET_KEY is required", SECRET_KEY="")


def test_production_rejects_short_secret():
    assert_rejected("at least 32", SECRET_KEY="short-secret")


@pytest.mark.parametrize("weak", ["change-me", "dev-only-insecure-secret-change-me", "a" * 40, "test-secret-key"])
def test_production_rejects_known_or_low_entropy_secrets(weak):
    with pytest.raises(ValidationError):
        prod(SECRET_KEY=weak)


def test_production_requires_database_url():
    assert_rejected("DATABASE_URL is required", DATABASE_URL="")


def test_production_rejects_default_postgres_credentials():
    assert_rejected("default postgres:postgres", DATABASE_URL="postgresql://postgres:postgres@db/x")


def test_production_rejects_wildcard_cors():
    assert_rejected("Wildcard CORS", CORS_ORIGINS="*")
    assert_rejected("Wildcard CORS", CORS_ORIGINS='["https://ok.example.com", "*"]')


def test_production_requires_explicit_cors_origins():
    assert_rejected("CORS_ORIGINS must list", CORS_ORIGINS="")


def test_production_rejects_weak_bcrypt_and_auto_create_tables():
    assert_rejected("BCRYPT_ROUNDS", BCRYPT_ROUNDS=4)
    assert_rejected("AUTO_CREATE_TABLES", AUTO_CREATE_TABLES=True)


def test_all_problems_are_reported_together():
    with pytest.raises(ValidationError) as exc:
        Settings(_env_file=None, ENVIRONMENT="production")
    text = str(exc.value)
    assert "SECRET_KEY" in text and "DATABASE_URL" in text and "CORS_ORIGINS" in text


def test_production_enabled_from_environment_variable_is_validated(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # nothing else configured => refuses to start


def test_development_gets_local_defaults_but_never_production():
    s = Settings(_env_file=None)
    assert not s.is_production
    assert s.SECRET_KEY and s.DATABASE_URL
    assert s.ENABLE_SCHEDULER is True and s.AUTO_CREATE_TABLES is True


def test_invalid_numeric_settings_rejected():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ACCESS_TOKEN_EXPIRE_MINUTES=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, SCHEDULER_INTERVAL_SECONDS=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, BCRYPT_ROUNDS=2)


def test_cors_origin_parsing_and_normalisation():
    s = Settings(_env_file=None, CORS_ORIGINS=" https://a.com/ , https://b.com ")
    assert s.CORS_ORIGINS == ["https://a.com", "https://b.com"]
    s = Settings(_env_file=None, CORS_ORIGINS='["https://c.com"]')
    assert s.CORS_ORIGINS == ["https://c.com"]
    assert Settings(_env_file=None, CORS_ORIGINS="").CORS_ORIGINS == []


def test_configuration_error_type_is_a_value_error():
    assert issubclass(ConfigurationError, ValueError)


def test_running_app_has_no_wildcard_cors(client):
    from app.main import app

    cors = next(m for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware")
    assert "*" not in cors.kwargs["allow_origins"]
    assert cors.kwargs["allow_credentials"] is False
    r = client.options(
        "/api/v1/applications",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in r.headers


def test_production_requires_redis_for_distributed_rate_limiting():
    assert_rejected("REDIS_URL is required", REDIS_URL="")
    assert_rejected("REDIS_URL must start with", REDIS_URL="http://nope")


def test_production_cannot_disable_rate_limiting():
    assert_rejected("RATE_LIMIT_ENABLED must be true", RATE_LIMIT_ENABLED=False)


def test_new_numeric_settings_validated():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, REMINDER_MAX_ATTEMPTS=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, TRUSTED_PROXY_COUNT=-1)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, RATE_LIMIT_LOGIN_PER_IP=0)
