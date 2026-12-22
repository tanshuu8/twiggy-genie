import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from app.core.config import Settings
from app.infrastructure.readiness import Readiness
from app.main import create_app

pytestmark = pytest.mark.asyncio


@asynccontextmanager
async def api_client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client


@pytest_asyncio.fixture
async def client(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[httpx.AsyncClient]:
    for variable in ("POSTGRES_PASSWORD", "REDIS_URL", "ELASTICSEARCH_URL"):
        monkeypatch.delenv(variable, raising=False)
    async with api_client(
        create_app(Settings(_env_file=None, app_environment="test"))
    ) as test_client:
        yield test_client


async def test_liveness_and_correlation_id(client: httpx.AsyncClient) -> None:
    request_id = str(uuid4())
    response = await client.get("/api/health", headers={"X-Request-ID": request_id})
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["x-request-id"] == request_id
    assert response.headers["cache-control"] == "no-store"


async def test_missing_infrastructure(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/ready")
    assert response.status_code == 503
    body = response.json()
    assert body.pop("search")["mode"] == "postgres"
    assert body == {
        "status": "not_ready",
        "dependencies": {
            "postgresql": "not_configured",
            "redis": "not_configured",
            "elasticsearch": "not_configured",
        },
    }
    assert (await client.get("/api/health")).status_code == 200


async def test_unreachable_infrastructure() -> None:
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        host_port = port.getsockname()[1]
        settings = Settings(
            _env_file=None,
            app_environment="test",
            probe_timeout_seconds=0.25,
            postgres_host="127.0.0.1",
            postgres_port=host_port,
            postgres_password="test-secret",
            redis_url=f"redis://127.0.0.1:{host_port}",
            elasticsearch_url=f"http://127.0.0.1:{host_port}",
        )
        async with api_client(create_app(settings)) as test_client:
            response = await test_client.get("/api/ready")

    assert response.status_code == 503
    assert response.json()["dependencies"] == dict.fromkeys(
        ("postgresql", "redis", "elasticsearch"), "unavailable"
    )
    assert "test-secret" not in response.text


@pytest.mark.parametrize(("redis_ok", "expected_status"), [(False, "degraded"), (True, "ready")])
async def test_postgres_ready_with_independent_optional_checks(
    monkeypatch: pytest.MonkeyPatch, redis_ok: bool, expected_status: str
) -> None:
    monkeypatch.setattr(Readiness, "_postgres", AsyncMock(return_value=True))
    monkeypatch.setattr(Readiness, "_redis", AsyncMock(return_value=redis_ok))
    monkeypatch.setattr(Readiness, "_elasticsearch", AsyncMock(return_value=True))
    settings = Settings(
        _env_file=None,
        app_environment="test",
        postgres_password="test-secret",
        redis_url="redis://localhost",
        elasticsearch_url="http://localhost:9200",
    )
    async with api_client(create_app(settings)) as test_client:
        response = await test_client.get("/api/ready")

    assert response.status_code == 200
    body = response.json()
    assert body.pop("search")["semantic"] == "disabled"
    assert body == {
        "status": expected_status,
        "dependencies": {
            "postgresql": "available",
            "redis": "available" if redis_ok else "unavailable",
            "elasticsearch": "available",
        },
    }


async def test_error_envelope(client: httpx.AsyncClient) -> None:
    response = await client.get("/missing", headers={"X-Request-ID": "unsafe-test-input"})
    request_id = response.headers["x-request-id"]
    assert str(UUID(request_id)) == request_id
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Not Found", "request_id": request_id}
    }


async def test_internal_error_and_cors() -> None:
    app = create_app(Settings(_env_file=None, app_environment="test"))

    @app.get("/test-failure")
    async def fail() -> None:
        raise RuntimeError("test-secret")

    async with api_client(app) as client:
        response = await client.get("/test-failure", headers={"Origin": "http://localhost:5173"})
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.json() == {
        "error": {
            "code": "internal_error",
            "message": "Internal server error",
            "request_id": response.headers["x-request-id"],
        }
    }
    assert "test-secret" not in response.text


async def test_production_disables_docs() -> None:
    app = create_app(Settings(_env_file=None, app_environment="production"))
    async with api_client(app) as test_client:
        assert (await test_client.get("/docs")).status_code == 404
        assert (await test_client.get("/openapi.json")).status_code == 404
