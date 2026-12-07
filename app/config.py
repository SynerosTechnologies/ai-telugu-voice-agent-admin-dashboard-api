"""Configuration for the Telugu Voice Agent Dashboard backend."""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BASE_DIR = Path(__file__).resolve().parent.parent
_ENV_FILE = _BASE_DIR / ".env"
_DEV_FALLBACK_SECRET = secrets.token_hex(32)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE if _ENV_FILE.exists() else None,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    environment: str = Field(default="development", alias="ENVIRONMENT")
    backend_host: str = Field(default="127.0.0.1", alias="BACKEND_HOST")
    backend_port: int = Field(default=8010, alias="BACKEND_PORT")
    cors_origins_raw: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        alias="CORS_ORIGINS",
    )

    pg_host: str = Field(default="127.0.0.1", alias="PG_HOST")
    pg_port: int = Field(default=5432, alias="PG_PORT")
    pg_db: str = Field(default="temple_voice", alias="PG_DB")
    pg_user: str = Field(default="temple_readonly", alias="PG_USER")
    pg_password: str = Field(default="", alias="PG_PASSWORD")
    pg_migrator_user: str = Field(default="", alias="PG_MIGRATOR_USER")
    pg_migrator_password: str = Field(default="", alias="PG_MIGRATOR_PASSWORD")
    pg_schema: str = Field(default="temple", alias="PG_SCHEMA")
    db_auto_create_tables: bool = Field(default=False, alias="DB_AUTO_CREATE_TABLES")

    # Auth / RBAC
    auth_backend: str = Field(default="postgres", alias="AUTH_BACKEND")
    auth_session_secret: str = Field(default="", alias="AUTH_SESSION_SECRET")
    auth_cookie_name: str = Field(default="tva_session", alias="AUTH_COOKIE_NAME")
    auth_cookie_secure: bool = Field(default=False, alias="AUTH_COOKIE_SECURE")
    auth_session_ttl_minutes: int = Field(
        default=480, ge=5, le=10080, alias="AUTH_SESSION_TTL_MINUTES"
    )
    auth_db_path: str = Field(
        default=str(_BASE_DIR / "data" / "auth.db"), alias="AUTH_DB_PATH"
    )
    auth_bootstrap_super_admin_user: str = Field(
        default="", alias="AUTH_BOOTSTRAP_SUPER_ADMIN_USER"
    )
    auth_bootstrap_super_admin_password: str = Field(
        default="", alias="AUTH_BOOTSTRAP_SUPER_ADMIN_PASSWORD"
    )
    auth_bootstrap_users_json: str = Field(
        default="", alias="AUTH_BOOTSTRAP_USERS_JSON"
    )

    gateway_url: str = Field(default="http://127.0.0.1:8000", alias="GATEWAY_URL")
    qdrant_url: str = Field(default="http://127.0.0.1:6333", alias="QDRANT_URL")
    qdrant_api_key: str = Field(default="", alias="QDRANT_API_KEY")
    agent_metrics_url: str = Field(
        default="http://127.0.0.1:8090", alias="AGENT_METRICS_URL"
    )

    mask_pii_default: bool = Field(default=True, alias="MASK_PII_DEFAULT")

    @field_validator("auth_session_secret", "pg_password", "pg_migrator_password")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @property
    def effective_session_secret(self) -> str:
        if self.auth_session_secret:
            if self.is_production and len(self.auth_session_secret) < 32:
                raise RuntimeError(
                    "AUTH_SESSION_SECRET must be at least 32 characters in production"
                )
            return self.auth_session_secret
        if self.is_production:
            raise RuntimeError(
                "AUTH_SESSION_SECRET must be set in production"
            )
        return _DEV_FALLBACK_SECRET

    @property
    def resolved_auth_db_path(self) -> Path:
        p = Path(self.auth_db_path)
        return p if p.is_absolute() else (_BASE_DIR / p).resolve()

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins_raw.split(",") if o.strip()]

    @property
    def database_url(self) -> str:
        from urllib.parse import quote_plus

        user = quote_plus(self.pg_user)
        password = quote_plus(self.pg_password)
        return (
            f"postgresql+psycopg://{user}:{password}"
            f"@{self.pg_host}:{self.pg_port}/{self.pg_db}"
        )

    @property
    def migrator_database_url(self) -> str:
        """Return DDL-capable URL if PG_MIGRATOR_USER is set, else fallback to PG_USER."""
        from urllib.parse import quote_plus

        raw_user = self.pg_migrator_user.strip() or self.pg_user
        raw_pass = (
            self.pg_migrator_password
            if self.pg_migrator_user.strip()
            else self.pg_password
        )
        user = quote_plus(raw_user)
        password = quote_plus(raw_pass)
        return (
            f"postgresql+psycopg://{user}:{password}"
            f"@{self.pg_host}:{self.pg_port}/{self.pg_db}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
