from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_loads_dotenv_and_prioritizes_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        'POSTGRES_HOST=from-file\nPOSTGRES_PASSWORD="local@example:/value"\n'
        'REDIS_URL=\nCORS_ORIGINS=["http://localhost:1234"]\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("POSTGRES_HOST", "from-environment")
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    settings = Settings(_env_file=env_file)
    url = settings.database_url
    assert url is not None
    assert url.host == "from-environment"
    assert url.password == "local@example:/value"
    assert "local@example:/value" not in repr(settings)
    assert "local@example:/value" not in str(url)
    assert settings.redis_url is None
    assert settings.cors_origins == ["http://localhost:1234"]


def test_rejects_wildcard_origins() -> None:
    with pytest.raises(ValidationError, match="explicit HTTP"):
        Settings(_env_file=None, cors_origins=["*"])


def test_invalid_infrastructure_url_does_not_disclose_credentials() -> None:
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None, redis_url="https://username:secret@example.test")
    assert "secret" not in str(caught.value)
