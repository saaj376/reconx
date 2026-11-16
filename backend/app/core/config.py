"""Validated settings. Environment values override the root .env file."""

from functools import lru_cache
from uuid import UUID
from pathlib import Path
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        extra="ignore",
        env_ignore_empty=True,
    )
    app_name: str = "ReconX"
    app_version: str = "0.1.0"
    environment: str = "development"
    log_level: str = "INFO"
    cors_origins: list[str] = ["http://localhost:5173"]
    postgres_host: str = "localhost"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_db: str = "reconx"
    postgres_user: str = "reconx"
    postgres_password: SecretStr
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=5, ge=0)

    ingestion_max_upload_bytes: int = Field(default=20 * 1024 * 1024, ge=1, le=100 * 1024 * 1024)
    ingestion_chunk_rows: int = Field(default=100, ge=1, le=1000)
    ingestion_max_batch_rows: int = Field(default=100000, ge=1)
    ingestion_max_pending: int = Field(default=100000, ge=1)
    ingestion_max_attempts: int = Field(default=5, ge=1, le=20)
    ingestion_lease_seconds: int = Field(default=120, ge=5)
    ingestion_retry_base_seconds: int = Field(default=2, ge=1)
    ingestion_retry_cap_seconds: int = Field(default=300, ge=1)
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")
    # Provider UUID -> server-controlled verification/identity policy; secret values live in environment references.
    webhook_policies: dict[str, dict] = {}

    normalization_max_pending: int = Field(default=100000, ge=1)
    normalization_max_attempts: int = Field(default=5, ge=1, le=20)

    reconciliation_max_pending: int = Field(default=10000, ge=1)
    reconciliation_poll_batch: int = Field(default=100, ge=1, le=1000)
    reconciliation_max_attempts: int = Field(default=5, ge=1, le=20)

    financial_verification_max_pending: int = Field(default=10000, ge=1)
    financial_verification_poll_batch: int = Field(default=100, ge=1, le=1000)
    financial_verification_max_attempts: int = Field(default=5, ge=1, le=20)

    assessment_max_snapshot_bytes: int = Field(default=52428800,ge=1024,le=268435456)
    assessment_max_records: int = Field(default=10000,ge=1,le=200000)
    assessment_max_results: int = Field(default=100000,ge=100,le=2000000)
    assessment_max_buckets: int = Field(default=100000,ge=100,le=1000000)
    assessment_max_pending: int = Field(default=10000,ge=1)
    assessment_poll_batch: int = Field(default=100,ge=1,le=1000)
    assessment_max_attempts: int = Field(default=5,ge=1,le=20)
    assessment_model_timeout_seconds: int = Field(default=60,ge=1,le=600)

    # One server-managed Sandbox credential slot; references, never secrets, are stored in DB.
    paypal_client_id: SecretStr | None = None
    paypal_client_secret: SecretStr | None = None
    paypal_base_url: str = "https://api-m.sandbox.paypal.com"
    paypal_webhook_id: SecretStr | None = None
    paypal_webhook_connection_id: UUID | None = None
    provider_sync_max_pending: int = Field(default=100, ge=1, le=10000)

    http_requests_per_minute: int = Field(default=120,ge=10,le=10000)
    auth_mode: str = 'development'
    oidc_issuer: str = ''
    oidc_audience: str = ''
    oidc_public_keys: dict[str, str] = {}
    oidc_subject_bindings: dict[str, dict[str, str]] = {}

    dev_api_enabled: bool = False
    dev_api_token: SecretStr | None = None
    dev_tenant_id: UUID | None = None

    @model_validator(mode="after")
    def validate_development_access(self):
        if self.auth_mode not in ('development', 'oidc'):
            raise ValueError('Unsupported identity mode')
        if self.auth_mode == 'oidc' and (not self.oidc_issuer.startswith('https://') or not self.oidc_audience or not self.oidc_public_keys):
            raise ValueError('OIDC requires HTTPS issuer, audience and trusted public keys')
        if self.dev_api_enabled and self.auth_mode != 'development':
            raise ValueError('Development access cannot be combined with OIDC')
        if self.dev_api_enabled:
            if self.environment not in ("development", "test"):
                raise ValueError(
                    "Development entity API is prohibited outside development/test"
                )
            if (
                self.dev_tenant_id is None
                or self.dev_api_token is None
                or len(self.dev_api_token.get_secret_value()) < 32
            ):
                raise ValueError(
                    "Development entity API requires a tenant and token of at least 32 characters"
                )
        return self

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
