import asyncio
import json
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.models.commerce import Order
from app.services.order_simulator import advance_order
from tests.integration.test_commerce import add, identity, place, preview
from tests.integration.test_commerce import commerce_app as commerce_app
from tests.integration.test_mcp import mcp_http as mcp_http

pytestmark = pytest.mark.asyncio


async def test_stream_authentication_isolation_and_replay(
    mcp_http: tuple, identity_db: AsyncEngine
):
    api, clock = mcp_http
    owner = await identity(api)
    other = await identity(api)
    await add(api, owner)
    order = (await place(api, owner, await preview(api, owner))).json()
    path = f"/api/orders/{order['id']}/events"
    assert (await api.get(path)).status_code == 401
    assert (await api.get(path, headers=other)).status_code == 404
    async with asyncio.timeout(12), api.stream("GET", path, headers=owner) as response:
        assert response.status_code == 200
        lines = response.aiter_lines()
        initial = next_event = None
        async for line in lines:
            if not line.startswith("data: "):
                continue
            snapshot = json.loads(line[6:])
            if initial is None:
                initial = snapshot
                assert initial["status"] == "PLACED"
                clock.advance(1000)
                async with async_sessionmaker(identity_db)() as db:
                    # The shared test schema may contain other orders due for transitions.
                    current = await db.get(Order, UUID(order["id"]), with_for_update=True)
                    assert current is not None
                    assert advance_order(db, current, clock.now()) == 4
                    await db.commit()
            else:
                next_event = snapshot
                break
        assert initial and next_event and next_event["status"] == "ACCEPTED"
    headers = owner | {"Last-Event-ID": str(next_event["events"][-1]["id"])}
    replay = await api.get(path, headers=headers)
    snapshots = [
        json.loads(line[6:]) for line in replay.text.splitlines() if line.startswith("data: ")
    ]
    assert [item["status"] for item in snapshots] == ["PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    ids = [item["events"][-1]["id"] for item in snapshots]
    assert ids == sorted(set(ids))
    assert snapshots[-1] == (await api.get(path.replace("/events", "/track"), headers=owner)).json()


async def test_cancelled_snapshot_is_terminal(mcp_http: tuple):
    api, _ = mcp_http
    owner = await identity(api)
    await add(api, owner)
    order = (await place(api, owner, await preview(api, owner))).json()
    assert (await api.post(f"/api/orders/{order['id']}/cancel", headers=owner)).status_code == 200
    response = await api.get(f"/api/orders/{order['id']}/events", headers=owner)
    payloads = [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    assert len(payloads) == 1
    assert [event["status"] for event in payloads[0]["events"]] == ["PLACED", "CANCELLED"]
