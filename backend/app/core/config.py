from functools import lru_cache
from typing import Literal

from pydantic import computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Application
    ENVIRONMENT: Literal["development", "staging", "production"] = "development"
    DEBUG: bool = False
    # Development aid ONLY: echo password-reset tokens in the API response instead of
    # relying on email delivery. Refused at startup unless ENVIRONMENT=development.
    EXPOSE_DEBUG_TOKENS: bool = False
    PASSWORD_RESET_TOKEN_MINUTES: int = 30
    INVITE_TOKEN_HOURS: int = 72
    MAX_FAILED_LOGINS: int = 5
    LOCKOUT_MINUTES: int = 15
    APP_NAME: str = "PharmaTrace Enterprise"
    API_V1_STR: str = "/api/v1"

    # CORS: explicit allow-list (comma-separated in env). Never "*" with credentials.
    CORS_ALLOWED_ORIGINS: str = "http://localhost:5173,http://localhost:3001"

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ALLOWED_ORIGINS.split(",") if o.strip()]

    # Database
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_HOST: str
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str
    DATABASE_POOL_SIZE: int = 20
    DATABASE_MAX_OVERFLOW: int = 10
    DATABASE_ECHO: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    # Redis
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0
    REDIS_LOCK_TIMEOUT_SECONDS: int = 10

    @computed_field  # type: ignore[prop-decorator]
    @property
    def REDIS_URL(self) -> str:
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"

    # RabbitMQ / Celery
    RABBITMQ_USER: str = "pharma_rabbit"
    RABBITMQ_PASS: str = "pharma_rabbit_secure"
    RABBITMQ_HOST: str = "rabbitmq"
    RABBITMQ_PORT: int = 5672
    RABBITMQ_VHOST: str = "/"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def CELERY_BROKER_URL(self) -> str:
        return (
            f"amqp://{self.RABBITMQ_USER}:{self.RABBITMQ_PASS}"
            f"@{self.RABBITMQ_HOST}:{self.RABBITMQ_PORT}{self.RABBITMQ_VHOST}"
        )

    # Object Storage
    MINIO_ENDPOINT: str = "minio:9000"
    MINIO_ROOT_USER: str = "minioadmin"
    MINIO_ROOT_PASSWORD: str = "minioadmin_secure"
    MINIO_BUCKET_COA: str = "pharmatrace-certificates"
    MINIO_BUCKET_REPORTS: str = "pharmatrace-reports"
    MINIO_USE_SSL: bool = False

    # Security & 21 CFR Part 11
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    SIGNATURE_EXPIRY_SECONDS: int = 300

    # Certificates of Analysis (WORM retention, e.g. EU GMP: >= 1 year after expiry; default 7y)
    COA_RETENTION_DAYS: int = 2555
    COA_OBJECT_LOCK: bool = True

    # Notifications
    FRONTEND_URL: str = "http://localhost:3001"
    EMAIL_BACKEND: Literal["smtp", "console"] = "console"
    EMAIL_FROM: str = "PharmaTrace <no-reply@pharmatrace.local>"
    SMTP_HOST: str = "localhost"
    SMTP_PORT: int = 1025
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_USE_TLS: bool = False
    SMS_BACKEND: Literal["twilio", "console"] = "console"
    TWILIO_ACCOUNT_SID: str | None = None
    TWILIO_AUTH_TOKEN: str | None = None
    TWILIO_FROM_NUMBER: str | None = None
    NOTIFICATION_MAX_ATTEMPTS: int = 5

    # Monitoring thresholds
    EXPIRY_WARNING_DAYS: str = "90,60,30,7"
    DEVICE_OFFLINE_MINUTES: int = 30
    APPROVAL_REMINDER_HOURS: int = 24
    IDEMPOTENCY_RETENTION_HOURS: int = 24

    # Rate limiting (requests per window, per client key)
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_DEFAULT: str = "300/60"  # authenticated API: 300 requests / 60 s per user
    RATE_LIMIT_AUTH: str = "10/60"  # login / forgot-password: 10 / 60 s per IP
    RATE_LIMIT_INGEST: str = "120/60"  # sensor ingestion: 120 / 60 s per device

    # Observability
    LOG_LEVEL: str = "INFO"
    LOG_JSON: bool = True
    WORKER_METRICS_PORT: int = 9808

    @property
    def expiry_warning_days(self) -> list[int]:
        return sorted(
            {int(d) for d in self.EXPIRY_WARNING_DAYS.split(",") if d.strip()}, reverse=True
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


settings = get_settings()
