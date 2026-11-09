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

    dev_api_enabled: bool = False
    dev_api_token: SecretStr | None = None
    dev_tenant_id: UUID | None = None

    @model_validator(mode="after")
    def validate_development_access(self):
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
