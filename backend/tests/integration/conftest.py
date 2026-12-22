import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, make_url
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateSchema, DropSchema

from app.core.event_loop import selector_loop

BACKEND = Path(__file__).resolve().parents[2]


def pytest_asyncio_loop_factories():
    return {"selector": selector_loop}


def alembic_config(connection: Connection) -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["connection"] = connection
    config.attributes["version_table_schema"] = connection.exec_driver_sql(
        "SELECT current_schema()"
    ).scalar_one()
    return config


@pytest.fixture(scope="session")
def isolated_identity_schema() -> Iterator[tuple[URL, str]]:
    raw = os.environ.get("TWIGGY_TEST_DATABASE_URL")
    if not raw:
        pytest.skip("Set TWIGGY_TEST_DATABASE_URL to run PostgreSQL identity integration tests")
    url = make_url(raw)
    if (
        url.drivername != "postgresql+asyncpg"
        or url.host not in {"localhost", "127.0.0.1", "::1"}
        or not (url.database or "").startswith("twiggy_test")
    ):
        pytest.fail("Identity tests require a dedicated loopback twiggy_test PostgreSQL database")
    schema = f"phase2_{uuid4().hex}"

    async def manage_schema(*, create: bool) -> None:
        admin = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
        try:
            async with admin.begin() as connection:
                await connection.execute(
                    CreateSchema(schema) if create else DropSchema(schema, cascade=True)
                )
        finally:
            await admin.dispose()

    async def migrate() -> None:
        engine = identity_engine(url, schema)
        try:
            async with engine.begin() as connection:
                await connection.run_sync(
                    lambda conn: command.upgrade(alembic_config(conn), "head")
                )
        finally:
            await engine.dispose()

    asyncio.run(manage_schema(create=True))
    try:
        asyncio.run(migrate())
        yield url, schema
    finally:
        asyncio.run(manage_schema(create=False))


def identity_engine(url: URL, schema: str) -> AsyncEngine:
    return create_async_engine(
        url,
        poolclass=NullPool,
        hide_parameters=True,
        connect_args={"server_settings": {"search_path": f"{schema},public"}},
    )


@pytest_asyncio.fixture
async def identity_db(isolated_identity_schema: tuple[URL, str]) -> AsyncIterator[AsyncEngine]:
    engine = identity_engine(*isolated_identity_schema)
    try:
        yield engine
    finally:
        await engine.dispose()
