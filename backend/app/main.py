from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.exceptions import ExceptionMiddleware

from app.api.router import router
from app.core.config import Settings
from app.core.exceptions import http_error, unexpected_error, validation_error
from app.core.logging import RequestLoggingMiddleware, configure_logging
from app.database.session import create_engine
from app.infrastructure.readiness import readiness_clients
from app.services.accounts import PasswordService


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()
    configure_logging(config.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            app.state.passwords = PasswordService()
            await app.state.passwords.prepare()
            url = config.database_url
            engine = None
            if url is not None:
                engine = create_engine(url, config.probe_timeout_seconds)
                stack.push_async_callback(engine.dispose)
            app.state.session_factory = (
                async_sessionmaker(engine, expire_on_commit=False) if engine is not None else None
            )
            app.state.readiness = await stack.enter_async_context(readiness_clients(config, engine))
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
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_middleware(ExceptionMiddleware, handlers={Exception: unexpected_error})
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-Request-ID", "X-CSRF-Token", "Authorization"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestLoggingMiddleware)
    app.include_router(router)
    return app
