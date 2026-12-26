from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, make_url
from sqlalchemy.exc import ArgumentError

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
    neon_database_url: SecretStr | None = None

    redis_url: SecretStr | None = None
    elasticsearch_url: SecretStr | None = None
    search_candidate_limit: int = Field(default=250, ge=20, le=3000)
    search_rrf_k: int = Field(default=60, ge=1, le=1000)
    search_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    search_cache_ttl_seconds: int = Field(default=120, ge=1, le=3600)
    search_index_prefix: str = Field(default="twiggy-catalogue", pattern=r"^[a-z][a-z0-9-]{0,40}$")
    search_embeddings_enabled: bool = False
    embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_revision: str = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    embedding_cache_dir: Path = ROOT_ENV.parent / ".runtime" / "embedding-models"
    embedding_batch_size: int = Field(default=16, ge=1, le=128)
    embedding_cpu_threads: int = Field(default=2, ge=1, le=16)
    embedding_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    embedding_min_similarity: float = Field(default=0.75, ge=0, le=1)
    recommendation_history_limit: int = Field(default=100, ge=1, le=500)
    recommendation_min_support: int = Field(default=3, ge=2, le=100)
    recommendation_min_customers: int = Field(default=3, ge=2, le=100)
    recommendation_cuisine_weight: float = Field(default=0.20, ge=0, le=1)
    recommendation_history_weight: float = Field(default=0.15, ge=0, le=1)
    recommendation_time_weight: float = Field(default=0.20, ge=0, le=1)
    recommendation_period_starts: list[int] = [6, 11, 16, 19, 23]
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
    groq_api_key: SecretStr | None = None
    llm_provider: Literal["groq", "disabled"] = "groq"
    llm_model: str = "openai/gpt-oss-120b"
    llm_temperature: float = Field(default=0.2, ge=0, le=2)
    llm_input_usd_per_million: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    llm_output_usd_per_million: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    llm_cached_input_usd_per_million: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    agent_max_tool_calls: int = Field(default=10, ge=3, le=24)
    agent_max_model_calls: int = Field(default=5, ge=1, le=10)
    agent_max_retries: int = Field(default=1, ge=0, le=2)
    agent_timeout_seconds: float = Field(default=45, ge=5, le=120)
    agent_tool_timeout_seconds: float = Field(default=8, gt=0, le=30)
    mcp_server_url: str = "http://127.0.0.1:8000/mcp"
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

    @field_validator("recommendation_period_starts")
    @classmethod
    def validate_periods(cls, starts: list[int]) -> list[int]:
        if (
            len(starts) != 5
            or starts != sorted(set(starts))
            or not all(0 <= hour <= 23 for hour in starts)
        ):
            raise ValueError("Provide five strictly increasing local hour boundaries")
        return starts

    @property
    def secure_auth_cookie(self) -> bool:
        return self.app_environment == "production" or self.auth_cookie_secure

    @model_validator(mode="after")
    def validate_cookie(self) -> "Settings":
        if self.auth_cookie_samesite == "none" and not self.secure_auth_cookie:
            raise ValueError("SameSite=None requires secure authentication cookies")
        return self

    @field_validator(
        "postgres_password",
        "neon_database_url",
        "redis_url",
        "elasticsearch_url",
        "groq_api_key",
        "llm_input_usd_per_million",
        "llm_output_usd_per_million",
        "llm_cached_input_usd_per_million",
        mode="before",
    )
    @classmethod
    def blank_means_unconfigured(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("mcp_server_url")
    @classmethod
    def validate_mcp_url(cls, value: str) -> str:
        url = urlsplit(value)
        if (
            url.path != "/mcp"
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or (
                url.scheme != "https"
                and not (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"})
            )
        ):
            raise ValueError("MCP URL must use HTTPS or loopback HTTP and the exact /mcp path")
        return value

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

    @field_validator("neon_database_url")
    @classmethod
    def validate_neon(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        try:
            url = make_url(value.get_secret_value())
            if (
                url.drivername in {"postgres", "postgresql", "postgresql+asyncpg"}
                and url.host
                and url.host.endswith(".neon.tech")
                and "-pooler" not in url.host
                and url.port in {None, 5432}
                and url.database
                and url.username
                and url.password
                and url.query.keys() <= {"sslmode", "channel_binding"}
                and url.query.get("sslmode", "require") in {"require", "verify-full"}
            ):
                return value
        except (ValueError, ArgumentError):
            pass
        raise ValueError("Use a direct Neon PostgreSQL connection string with TLS.")

    @property
    def database_url(self) -> URL | None:
        if self.neon_database_url:
            # Translate libpq options for asyncpg and require certificate and hostname checks.
            return make_url(self.neon_database_url.get_secret_value()).set(
                drivername="postgresql+asyncpg", port=5432, query={"ssl": "verify-full"}
            )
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
