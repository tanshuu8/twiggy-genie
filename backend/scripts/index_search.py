"""Build and verify versioned Elasticsearch catalogue aliases from PostgreSQL."""

import asyncio
import json
from time import perf_counter

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.database.session import create_engine
from app.search.elasticsearch import elastic_client
from app.search.indexing import rebuild_indexes


async def run() -> None:
    settings = Settings()
    client = elastic_client(settings)
    if settings.database_url is None or client is None:
        raise RuntimeError("PostgreSQL and Elasticsearch must be configured")
    engine = create_engine(settings.database_url, settings.probe_timeout_seconds)
    started = perf_counter()
    try:
        async with async_sessionmaker(engine)() as db:
            report = await rebuild_indexes(db, client.options(request_timeout=30), settings)
        print(json.dumps(report | {"duration_seconds": round(perf_counter() - started, 3)}))
    finally:
        await client.close()
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except Exception as exc:
        print(
            f"Catalogue indexing failed ({type(exc).__name__}); "
            "verify service and index configuration."
        )
        raise SystemExit(1) from None
