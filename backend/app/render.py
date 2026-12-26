"""Single-origin entry point for the Render Free web service."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app.core.config import Settings
from app.main import create_app


def serve_frontend(app: FastAPI, dist: Path) -> None:
    for folder in ("assets", "food", "fonts"):
        app.mount(f"/{folder}", StaticFiles(directory=dist / folder), name=folder)

    @app.get("/genie.svg", include_in_schema=False)
    async def icon() -> FileResponse:
        return FileResponse(dist / "genie.svg")

    @app.get("/{path:path}", include_in_schema=False)
    async def shell(path: str) -> FileResponse:
        # Preserve JSON 404s for APIs and never serve HTML for a missing asset.
        if path.split("/", 1)[0] in {"api", "mcp", "docs", "openapi.json"} or "." in path:
            raise HTTPException(404)
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})


def render_settings() -> Settings:
    origin = os.environ["RENDER_EXTERNAL_URL"].rstrip("/")
    host = urlsplit(origin).hostname
    if not host or not host.endswith(".onrender.com") or origin != f"https://{host}":
        raise ValueError("Expected the HTTPS Render service origin.")
    settings = Settings(
        _env_file=None,
        app_environment="production",
        cors_origins=[origin],
        mcp_allowed_origins=[origin],
        mcp_allowed_hosts=[host, "127.0.0.1:" + os.environ.get("PORT", "10000")],
        mcp_server_url=f"http://127.0.0.1:{os.environ.get('PORT', '10000')}/mcp",
        search_embeddings_enabled=False,
        elasticsearch_url=None,
    )
    if not settings.neon_database_url or not settings.groq_api_key:
        raise ValueError("Configure NEON_DATABASE_URL and GROQ_API_KEY.")
    redis = urlsplit(settings.redis_url.get_secret_value()) if settings.redis_url else None
    if not redis or redis.scheme != "rediss" or redis.query or redis.fragment:
        raise ValueError("Configure the Upstash TLS Redis URL.")
    return settings


def create_render_app() -> FastAPI:
    settings = render_settings()
    app = create_app(settings)
    serve_frontend(app, Path("/srv/dist"))
    return app
