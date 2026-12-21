from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from starlette.exceptions import HTTPException


def create_engine(url: URL, timeout: float) -> AsyncEngine:
    return create_async_engine(
        url, pool_pre_ping=True, hide_parameters=True, connect_args={"timeout": timeout}
    )


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    session_factory: async_sessionmaker[AsyncSession] | None = request.app.state.session_factory
    if session_factory is None:
        raise HTTPException(status_code=503)
    async with session_factory() as session:
        yield session
