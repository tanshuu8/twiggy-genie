"""Read-only checks for the production services before the Render deployment."""

import asyncio
import os
from urllib.parse import urlsplit

import httpx
from dotenv import dotenv_values
from sqlalchemy import text

from app.agent.checkpoints import checkpoints
from app.core.event_loop import selector_loop
from app.main import create_app
from app.render import render_settings
from scripts.inspect_dataset import ROOT


def redis_uri(value: str) -> str:
    # A dashboard copy can include a second variable assignment and surrounding quotes.
    uri = value.strip().removeprefix("REDIS_URL=").strip().strip("'\"")
    parsed = urlsplit(uri)
    if (
        parsed.scheme != "rediss"
        or not parsed.hostname
        or not parsed.hostname.endswith(".upstash.io")
        or not parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Expected an Upstash TLS connection string.")
    return uri


async def check() -> None:
    values = dotenv_values(ROOT / ".env.production.local", interpolate=False)
    neon = values.get("NEON_DATABASE_URL")
    redis = values.get("REDIS_URL") or values.get("UPSTASH_REDIS_URL")
    groq = values.get("GROQ_API_KEY") or dotenv_values(ROOT / ".env").get("GROQ_API_KEY")
    if not neon or not redis or not groq:
        raise ValueError("Missing production configuration.")
    # Limit these overrides to the verification process. Never load local PostgreSQL settings.
    os.environ.update(
        NEON_DATABASE_URL=neon,
        REDIS_URL=redis_uri(redis),
        GROQ_API_KEY=groq,
        RENDER_EXTERNAL_URL="https://verification.onrender.com",
        PROBE_TIMEOUT_SECONDS="10",
        ORDER_SIMULATOR_ENABLED="false",
    )
    settings = render_settings()
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=settings.cors_origins[0]
        ) as client,
    ):
        ready = (await client.get("/api/ready")).raise_for_status().json()
        if ready["status"] != "ready" or ready["search"]["mode"] != "postgres":
            raise RuntimeError("Readiness or fallback search failed.")
        print("Ready. PostgreSQL and TLS Redis available. Search mode postgres.")
        async with app.state.session_factory() as db:
            result = await db.execute(
                text(
                    "SELECT (SELECT version_num FROM alembic_version), "
                    "(SELECT count(*) FROM restaurants), (SELECT count(*) FROM dishes), "
                    "(SELECT extversion FROM pg_extension WHERE extname='vector'), "
                    "vector_norm('[3,4]'::vector)"
                )
            )
            head, venues, dishes, version, norm = result.one()
            if (venues, dishes, norm) != (120, 3000, 5) or not version:
                raise RuntimeError("Unexpected catalogue counts or pgvector result.")
            print(f"Alembic {head}, {venues} restaurants, {dishes} dishes, pgvector {version}.")
            async with checkpoints(db) as saver:
                result = await saver.conn.execute(
                    "SELECT count(*) AS migrations FROM checkpoint_migrations"
                )
                row = await result.fetchone()
                if not saver.conn.pgconn.ssl_in_use or not row or not row["migrations"]:
                    raise RuntimeError("Checkpoint TLS or schema check failed.")
            print("Checkpoint connection verified over TLS.")
        venues_page = (
            (await client.get("/api/restaurants", params={"open_now": True}))
            .raise_for_status()
            .json()
        )
        match = next((v for v in venues_page["items"] if v["matching_dish"]), None)
        if match is None:
            raise RuntimeError("No open venue available for the search check.")
        search = (
            (
                await client.get(
                    "/api/search",
                    params={
                        "q": match["matching_dish"]["name"],
                        "city": match["city"],
                        "search_mode": "hybrid",
                    },
                )
            )
            .raise_for_status()
            .json()
        )
        if search["retrieval_mode"] != "postgres" or not search["items"]:
            raise RuntimeError("PostgreSQL search returned no eligible results.")
        if (await client.get("/mcp")).status_code != 401:
            raise RuntimeError("MCP authentication check failed.")
        print(
            f"PostgreSQL fallback returned {len(search['items'])} dishes. Anonymous MCP rejected."
        )


if __name__ == "__main__":
    try:
        with asyncio.Runner(loop_factory=selector_loop) as runner:
            runner.run(check())
    except Exception as exc:
        raise SystemExit(f"Production checks failed ({type(exc).__name__}).") from None
