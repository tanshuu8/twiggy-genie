"""Launch only against a dedicated loopback evaluation database."""

import argparse
import asyncio
from datetime import datetime

import uvicorn

from app.api.routes.commerce import commerce_clock
from app.core.config import Settings
from app.core.event_loop import selector_loop
from app.main import create_app
from app.models.identity import utc_now


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8002)
    parser.add_argument("--clock", required=True, type=datetime.fromisoformat)
    parser.add_argument("--live", action="store_true")
    arguments = parser.parse_args()
    if arguments.clock.utcoffset() is None:
        parser.error("--clock requires a timezone offset")
    settings = Settings(
        llm_provider="groq" if arguments.live else "disabled",
        agent_max_retries=0,
        agent_max_model_calls=1,
        auth_eval_rate_limit=1000,
        mcp_server_url=f"http://127.0.0.1:{arguments.port}/mcp",
        order_simulator_enabled=False,
        search_embeddings_enabled=False,
        elasticsearch_url=None,
        redis_url=None,
    )
    if settings.postgres_host not in {
        "127.0.0.1",
        "localhost",
    } or not settings.postgres_db.startswith("twiggy_test"):
        parser.error("Use a dedicated loopback twiggy_test database")
    if arguments.live and not settings.groq_api_key:
        parser.error("Live mode requires the authorized Groq key")
    app = create_app(settings)
    app.dependency_overrides[utc_now] = lambda: arguments.clock
    app.dependency_overrides[commerce_clock] = lambda: lambda: arguments.clock
    app.state.mcp_clock = lambda: arguments.clock

    @app.get("/_evaluation/config", include_in_schema=False)
    async def evaluation_config() -> dict[str, str | int]:
        return {
            "provider": settings.llm_provider,
            "model_call_cap": settings.agent_max_model_calls,
            "retries": settings.agent_max_retries,
            "clock": arguments.clock.isoformat(),
        }

    config = uvicorn.Config(app, host="127.0.0.1", port=arguments.port, access_log=False)
    with asyncio.Runner(loop_factory=selector_loop) as runner:
        runner.run(uvicorn.Server(config).serve())


if __name__ == "__main__":
    main()
