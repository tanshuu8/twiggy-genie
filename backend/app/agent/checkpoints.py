from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import certifi
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import AsyncConnection, sql
from psycopg.rows import dict_row
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@asynccontextmanager
async def checkpoints(db: AsyncSession) -> AsyncIterator[AsyncPostgresSaver]:
    url = db.get_bind().url
    schema = await db.scalar(text("SELECT current_schema()"))
    tls = (
        {"sslmode": "verify-full", "sslrootcert": certifi.where()}
        if url.query.get("ssl") == "verify-full"
        else {}
    )
    async with await AsyncConnection.connect(
        dbname=url.database,
        user=url.username,
        password=url.password,
        host=url.host,
        port=url.port,
        connect_timeout=15 if tls else 5,
        autocommit=True,
        prepare_threshold=None,
        row_factory=dict_row,
        **tls,
    ) as connection:
        await connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        yield AsyncPostgresSaver(connection, serde=JsonPlusSerializer(allowed_msgpack_modules=[]))
