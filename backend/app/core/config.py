from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_ENV, env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    app_environment: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    probe_timeout_seconds: float = Field(default=2.0, gt=0, le=10)

    postgres_host: str = "127.0.0.1"
    postgres_port: int = Field(default=55432, ge=1, le=65535)
    postgres_db: str = "twiggy"
    postgres_user: str = "twiggy"
    postgres_password: SecretStr | None = None

    redis_url: SecretStr | None = None
    elasticsearch_url: SecretStr | None = None

    @field_validator("postgres_password", "redis_url", "elasticsearch_url", mode="before")
    @classmethod
    def blank_means_unconfigured(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("cors_origins")
    @classmethod
    def validate_origins(cls, origins: list[str]) -> list[str]:
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or "*" in origin
                or origin != f"{parsed.scheme}://{parsed.netloc}"
            ):
                raise ValueError("CORS origins must be explicit HTTP(S) origins without paths")
            _ = parsed.port
        return origins

    @field_validator("redis_url", "elasticsearch_url")
    @classmethod
    def validate_service_urls(
        cls, value: SecretStr | None, info: ValidationInfo
    ) -> SecretStr | None:
        if value is None:
            return value
        schemes = {"redis", "rediss"} if info.field_name == "redis_url" else {"http", "https"}
        try:
            parsed = urlsplit(value.get_secret_value())
            if parsed.scheme in schemes and parsed.hostname and parsed.port != 0:
                return value
        except ValueError:
            pass
        raise ValueError("Invalid infrastructure URL")

    @property
    def database_url(self) -> URL | None:
        if self.postgres_password is None:
            return None
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )
