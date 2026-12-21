from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationInfo, field_validator, model_validator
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
    auth_cookie_secure: bool = False
    auth_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    auth_session_ttl_seconds: int = Field(default=43200, ge=60, le=2592000)
    auth_rate_window_seconds: int = Field(default=60, ge=1, le=3600)
    auth_signup_rate_limit: int = Field(default=8, ge=1, le=10000)
    auth_login_rate_limit: int = Field(default=20, ge=1, le=10000)
    auth_login_email_rate_limit: int = Field(default=10, ge=1, le=10000)
    auth_eval_rate_limit: int = Field(default=120, ge=1, le=10000)
    mcp_token_ttl_seconds: int = Field(default=2592000, ge=1, le=7776000)
    mcp_allowed_hosts: list[str] = [
        "localhost",
        "localhost:*",
        "127.0.0.1",
        "127.0.0.1:*",
        "[::1]",
        "[::1]:*",
    ]
    mcp_allowed_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:6274",
        "http://127.0.0.1:6274",
    ]
    eval_token_ttl_seconds: int = Field(default=86400, ge=1, le=604800)
    delivery_speed_kmph: float = Field(default=20.0, gt=0, le=100, allow_inf_nan=False)
    order_confirmation_ttl_seconds: int = Field(default=300, ge=1, le=3600)
    order_simulator_enabled: bool = True
    order_simulator_poll_seconds: float = Field(default=1.0, gt=0, le=60, allow_inf_nan=False)
    order_accepted_seconds: int = Field(default=15, gt=0, le=86400)
    order_preparing_seconds: int = Field(default=45, gt=0, le=86400)
    order_out_for_delivery_seconds: int = Field(default=90, gt=0, le=86400)
    order_delivered_seconds: int = Field(default=150, gt=0, le=86400)

    @property
    def order_simulation_offsets(self) -> tuple[int, int, int, int]:
        return (
            self.order_accepted_seconds,
            self.order_preparing_seconds,
            self.order_out_for_delivery_seconds,
            self.order_delivered_seconds,
        )

    @model_validator(mode="after")
    def validate_order_simulation(self) -> "Settings":
        offsets = self.order_simulation_offsets
        if offsets != tuple(sorted(set(offsets))):
            raise ValueError("Order simulator offsets must be strictly increasing")
        return self

    @property
    def secure_auth_cookie(self) -> bool:
        return self.app_environment == "production" or self.auth_cookie_secure

    @model_validator(mode="after")
    def validate_cookie(self) -> "Settings":
        if self.auth_cookie_samesite == "none" and not self.secure_auth_cookie:
            raise ValueError("SameSite=None requires secure authentication cookies")
        return self

    @field_validator("postgres_password", "redis_url", "elasticsearch_url", mode="before")
    @classmethod
    def blank_means_unconfigured(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("cors_origins", "mcp_allowed_origins")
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

    @field_validator("mcp_allowed_hosts")
    @classmethod
    def validate_mcp_hosts(cls, hosts: list[str]) -> list[str]:
        if not hosts or any(
            not host
            or any(char in host for char in "/@?#\t\r\n ")
            or "*" in host.removesuffix(":*")
            or not host.removesuffix(":*")
            for host in hosts
        ):
            raise ValueError("MCP hosts must be explicit hosts with optional ports")
        return hosts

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
