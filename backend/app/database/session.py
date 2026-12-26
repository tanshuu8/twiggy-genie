from collections.abc import AsyncIterator
from ssl import create_default_context

from fastapi import Request
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool
from starlette.exceptions import HTTPException


def create_engine(url: URL, timeout: float, *, migrations: bool = False) -> AsyncEngine:
    connect_args = {"timeout": timeout}
    pool = {}
    if url.query.get("ssl") == "verify-full":
        # asyncpg otherwise looks for a separate PostgreSQL root.crt on Windows.
        connect_args["ssl"] = create_default_context()
        pool = {"pool_size": 4, "max_overflow": 4, "pool_recycle": 240, "pool_timeout": timeout}
    if migrations:
        pool = {"poolclass": NullPool}
    return create_async_engine(
        url, pool_pre_ping=True, hide_parameters=True, connect_args=connect_args, **pool
    )


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    session_factory: async_sessionmaker[AsyncSession] | None = request.app.state.session_factory
    if session_factory is None:
        raise HTTPException(status_code=503)
    async with session_factory() as session:
        yield session
