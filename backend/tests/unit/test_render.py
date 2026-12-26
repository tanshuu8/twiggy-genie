from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from app.core.config import Settings
from app.render import render_settings, serve_frontend
from scripts.verify_production import redis_uri


def test_upstash_uri_accepts_nested_assignment_and_rejects_insecure_tls() -> None:
    uri = "rediss://default:synthetic@example.upstash.io:6379"
    assert redis_uri(f'REDIS_URL="{uri}"') == uri
    assert redis_uri(uri) == uri
    with pytest.raises(ValueError):
        redis_uri(uri.replace("rediss://", "redis://"))
    with pytest.raises(ValueError):
        redis_uri(uri + "?ssl_cert_reqs=none")


def test_direct_neon_and_render_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://example.onrender.com")
    monkeypatch.setenv("PORT", "12345")
    monkeypatch.setenv("GROQ_API_KEY", "synthetic")
    monkeypatch.setenv("REDIS_URL", "rediss://localhost:6379")
    monkeypatch.setenv(
        "NEON_DATABASE_URL",
        "postgresql://tester:local%40only@sample.neon.tech/neondb?sslmode=require&channel_binding=require",
    )
    settings = render_settings()
    assert settings.secure_auth_cookie
    assert settings.cors_origins == settings.mcp_allowed_origins == ["https://example.onrender.com"]
    assert settings.mcp_allowed_hosts == ["example.onrender.com", "127.0.0.1:12345"]
    assert settings.mcp_server_url == "http://127.0.0.1:12345/mcp"
    assert settings.database_url is not None
    assert settings.database_url.password == "local@only"
    assert settings.database_url.query == {"ssl": "verify-full"}
    assert "local@only" not in str(settings.database_url)


@pytest.mark.parametrize("host", ["local.test", "sample-pooler.neon.tech", "sample.neon.tech"])
def test_reject_wrong_target_or_plaintext(host: str) -> None:
    mode = "disable" if host == "sample.neon.tech" else "require"
    with pytest.raises(ValidationError) as error:
        Settings(
            _env_file=None, neon_database_url=f"postgresql://u:private@{host}/db?sslmode={mode}"
        )
    assert "private" not in str(error.value)


@pytest.mark.asyncio
async def test_spa_does_not_mask_api_errors(tmp_path: Path) -> None:
    for folder in ("assets", "food", "fonts"):
        (tmp_path / folder).mkdir()
    (tmp_path / "index.html").write_text("shell")
    (tmp_path / "assets" / "main.js").write_text("bundle")
    app = FastAPI()
    serve_frontend(app, tmp_path)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://example.onrender.com"
    ) as client:
        assert (await client.get("/chat/123")).text == "shell"
        assert (await client.get("/assets/main.js")).text == "bundle"
        for path in ("/api/missing", "/mcp/missing", "/assets/missing.js", "/.env"):
            assert (await client.get(path)).status_code == 404
