import asyncio

import pytest

from app.infrastructure.readiness import Readiness


@pytest.mark.asyncio
async def test_probe_timeout_marks_dependency_unavailable() -> None:
    async def stalled(_: object) -> bool:
        await asyncio.Event().wait()
        return True

    readiness = Readiness(timeout=0.01, engine=None, redis=None, elasticsearch=None)
    result = await readiness._check("redis", object(), stalled)

    assert result == "unavailable"
