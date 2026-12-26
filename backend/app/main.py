import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.exceptions import ExceptionMiddleware
from starlette.routing import Route

from app.agent.runtime import ChatRuntime
from app.api.router import router
from app.core.config import Settings
from app.core.exceptions import http_error, unexpected_error, validation_error
from app.core.logging import RequestLoggingMiddleware, configure_logging
from app.database.session import create_engine
from app.infrastructure.readiness import readiness_clients
from app.llm.provider import configured_model
from app.mcp_server.auth import MCPAuthentication
from app.mcp_server.server import create_mcp_server, mcp_lifespan
from app.models.identity import utc_now
from app.search.cache import SearchCache
from app.search.elasticsearch import elastic_client
from app.search.embeddings import LocalEmbeddingProvider
from app.search.hybrid_search import SearchRuntime
from app.services.accounts import PasswordService
from app.services.order_simulator import run_order_simulator


@asynccontextmanager
async def order_simulator(
    factory: async_sessionmaker[AsyncSession], poll_seconds: float, wake: asyncio.Event | None
) -> AsyncIterator[None]:
    task = asyncio.create_task(run_order_simulator(factory, poll_seconds, wake))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()
    configure_logging(config.log_level)
    mcp = create_mcp_server(config)
    mcp_http = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            hosted = config.app_environment == "production"
            app.state.passwords = PasswordService(concurrency=1 if hosted else 4)
            await app.state.passwords.prepare()
            url = config.database_url
            engine = None
            if url is not None:
                engine = create_engine(url, config.probe_timeout_seconds)
                stack.push_async_callback(engine.dispose)
            wake = asyncio.Event() if hosted and config.order_simulator_enabled else None
            app.state.session_factory = (
                async_sessionmaker(engine, expire_on_commit=False, info={"order_wake": wake})
                if engine is not None
                else None
            )
            app.state.chat = (
                ChatRuntime(config, app.state.session_factory, configured_model(config))
                if app.state.session_factory is not None
                else None
            )
            if app.state.chat is not None:
                stack.push_async_callback(app.state.chat.close)
            app.state.readiness = await stack.enter_async_context(readiness_clients(config, engine))
            elastic = elastic_client(config)
            if elastic is not None:
                stack.push_async_callback(elastic.close)
            app.state.search = SearchRuntime(
                config,
                elastic,
                SearchCache(
                    app.state.readiness.redis,
                    config.search_cache_ttl_seconds,
                    config.search_timeout_seconds,
                ),
                LocalEmbeddingProvider(config) if config.search_embeddings_enabled else None,
            )
            await stack.enter_async_context(mcp_lifespan(mcp))
            if config.order_simulator_enabled and app.state.session_factory is not None:
                await stack.enter_async_context(
                    order_simulator(
                        app.state.session_factory, config.order_simulator_poll_seconds, wake
                    )
                )
            yield

    local_docs = config.app_environment != "production"
    app = FastAPI(
        title="Twiggy Genie",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if local_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if local_docs else None,
    )
    app.state.settings = config
    app.state.mcp_clock = utc_now
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_middleware(ExceptionMiddleware, handlers={Exception: unexpected_error})
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=[
            "Content-Type",
            "X-Request-ID",
            "X-CSRF-Token",
            "Authorization",
            "MCP-Protocol-Version",
            "Mcp-Session-Id",
            "Last-Event-ID",
        ],
        expose_headers=["X-Request-ID", "Mcp-Session-Id", "MCP-Protocol-Version"],
    )
    app.add_middleware(RequestLoggingMiddleware)
    app.include_router(router)
    app.router.routes.append(
        Route(
            "/mcp",
            MCPAuthentication(
                mcp_http,
                lambda: app.state.session_factory,
                config,
                lambda: app.state.mcp_clock(),
                lambda: app.state.search,
            ),
            methods=["GET", "POST", "DELETE"],
        )
    )
    return app
