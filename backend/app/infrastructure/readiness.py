import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

import httpx
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.logging import logger
from app.schemas.health import Dependencies, DependencyStatus, ReadinessResponse


@dataclass(slots=True)
class Readiness:
    timeout: float
    engine: AsyncEngine | None
    redis: Redis | None
    elasticsearch: httpx.AsyncClient | None
    postgres_only: bool = False

    async def check(self) -> ReadinessResponse:
        postgres, redis, elasticsearch = await asyncio.gather(
            self._check("postgresql", self.engine, self._postgres),
            self._check("redis", self.redis, self._redis),
            self._check("elasticsearch", self.elasticsearch, self._elasticsearch),
        )
        dependencies = Dependencies(postgresql=postgres, redis=redis, elasticsearch=elasticsearch)
        if postgres != "available":
            return ReadinessResponse(status="not_ready", dependencies=dependencies)
        if redis == "available" and (elasticsearch == "available" or self.postgres_only):
            return ReadinessResponse(status="ready", dependencies=dependencies)
        return ReadinessResponse(status="degraded", dependencies=dependencies)

    async def _check[Client](
        self,
        name: str,
        client: Client | None,
        probe: Callable[[Client], Awaitable[bool]],
    ) -> DependencyStatus:
        if client is None:
            return "not_configured"
        try:
            async with asyncio.timeout(self.timeout):
                if await probe(client):
                    return "available"
        except Exception as exc:
            logger.warning(
                "dependency_probe_failed",
                extra={"dependency": name, "error_type": type(exc).__name__},
            )
        return "unavailable"

    @staticmethod
    async def _postgres(engine: AsyncEngine) -> bool:
        async with engine.connect() as connection:
            return await connection.scalar(text("SELECT 1")) == 1

    @staticmethod
    async def _redis(client: Redis) -> bool:
        return await client.ping() is True

    @staticmethod
    async def _elasticsearch(client: httpx.AsyncClient) -> bool:
        response = await client.get("/_cluster/health")
        response.raise_for_status()
        return response.json().get("status") in {"green", "yellow"}


@asynccontextmanager
async def readiness_clients(
    settings: Settings, engine: AsyncEngine | None
) -> AsyncIterator[Readiness]:
    async with AsyncExitStack() as stack:
        redis = None
        elasticsearch = None
        if settings.redis_url is not None:
            url = settings.redis_url.get_secret_value()
            tls = (
                {"ssl_cert_reqs": "required", "ssl_check_hostname": True}
                if url.startswith("rediss://")
                else {}
            )
            redis = Redis.from_url(
                url,
                socket_connect_timeout=settings.probe_timeout_seconds,
                socket_timeout=settings.probe_timeout_seconds,
                max_connections=8,
                **tls,
            )
            stack.push_async_callback(redis.aclose)
        if settings.elasticsearch_url is not None:
            elasticsearch = await stack.enter_async_context(
                httpx.AsyncClient(
                    base_url=settings.elasticsearch_url.get_secret_value(),
                    timeout=settings.probe_timeout_seconds,
                )
            )
        yield Readiness(
            settings.probe_timeout_seconds,
            engine,
            redis,
            elasticsearch,
            postgres_only=settings.app_environment == "production"
            and elasticsearch is None
            and not settings.search_embeddings_enabled,
        )
