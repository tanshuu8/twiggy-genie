"""Migrate and seed a dedicated Neon database from the private local release."""

import asyncio
import sys
from getpass import getpass

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.database.session import create_engine
from scripts.inspect_dataset import RAW
from scripts.seed_catalog import official_batch, seed


def migrate(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


async def prepare(settings: Settings) -> None:
    url = settings.database_url
    if not settings.neon_database_url or url is None:
        raise ValueError("A direct Neon connection is required.")
    batch = official_batch(RAW / "twiggy_genie_v1.zip")
    engine = create_engine(url, 25)
    try:
        async with engine.connect() as connection:
            target = await connection.scalar(text("SELECT current_database()"))
            print(f"TLS verified. Target {url.host} / {target}")
            if input("Type the target database name to migrate and seed it: ") != target:
                raise SystemExit("Cancelled.")
            await connection.rollback()
            await connection.run_sync(migrate)
            await connection.commit()
        async with async_sessionmaker(engine)() as db:
            print(await seed(db, batch))
        async with engine.connect() as connection:
            result = await connection.execute(
                text(
                    "SELECT (SELECT count(*) FROM restaurants), (SELECT count(*) FROM dishes), "
                    "(SELECT extversion FROM pg_extension WHERE extname='vector'), "
                    "pg_database_size(current_database())"
                )
            )
            venues, dishes, version, size = result.one()
            print(
                f"Verified {venues} restaurants, {dishes} dishes, pgvector {version}, {size} bytes"
            )
            if (venues, dishes) != (120, 3000) or not version:
                raise ValueError("Unexpected release counts or missing vector extension.")
    finally:
        await engine.dispose()


def main() -> None:
    if not sys.stdin.isatty():
        raise SystemExit("Run this command in an interactive local terminal.")
    try:
        settings = Settings(
            _env_file=None, neon_database_url=getpass("Direct Neon connection string: ").strip()
        )
        asyncio.run(prepare(settings))
    except Exception as exc:
        raise SystemExit(
            f"Preparation failed ({type(exc).__name__}). Check the target and TLS."
        ) from None


if __name__ == "__main__":
    main()
