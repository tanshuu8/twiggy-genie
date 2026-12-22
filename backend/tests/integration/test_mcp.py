import asyncio
import json
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import uvicorn
from fastapi import FastAPI
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.models.identity import ApiToken, utc_now
from app.services.accounts import token_digest
from app.services.order_simulator import advance_due_orders
from scripts.inspect_dataset import read_archive
from scripts.seed_catalog import official_batch, seed
from tests.integration.test_commerce import Timeline, browser, identity
from tests.integration.test_commerce import commerce_app as commerce_app

pytestmark = pytest.mark.asyncio
REQUIRED = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}
SUPPLEMENTARY = {
    "get_recommendations",
    "get_similar_dishes",
    "get_usual_order",
    "update_cart_item",
    "remove_from_cart",
    "replace_cart_item",
    "clear_cart",
    "get_order_history",
    "confirm_order",
    "confirm_high_value",
    "set_cart_constraints",
}


@pytest_asyncio.fixture
async def mcp_http(
    commerce_app: tuple[FastAPI, Timeline],
) -> AsyncIterator[tuple[httpx.AsyncClient, Timeline]]:
    app, timeline = commerce_app
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, lifespan="off", access_log=False, log_level="warning")
    )
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(10):
            while not server.started:
                if task.done():
                    task.result()
                    raise RuntimeError("MCP HTTP test server stopped")
                await asyncio.sleep(0.01)
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as api:
            yield api, timeline
    finally:
        server.should_exit = True
        await task
        sock.close()


@asynccontextmanager
async def session(api: httpx.AsyncClient, auth: dict[str, str]) -> AsyncIterator[ClientSession]:
    async with httpx.AsyncClient(headers=auth, trust_env=False, timeout=20) as client:
        async with streamable_http_client(
            str(api.base_url.join("/mcp")), http_client=client
        ) as streams:
            async with ClientSession(streams[0], streams[1]) as connection:
                initialized = await connection.initialize()
                assert initialized.serverInfo.name == "Twiggy Genie"
                yield connection


async def call(connection: ClientSession, name: str, **arguments: object) -> dict:
    result = await connection.call_tool(name, arguments)
    assert not result.isError, f"{name} rejected"
    assert result.structuredContent is not None and result.content
    return result.structuredContent


async def deny(connection: ClientSession, name: str, code: str, **arguments: object) -> None:
    result = await connection.call_tool(name, arguments)
    assert result.isError and result.structuredContent is not None
    assert result.structuredContent["error"]["code"] == code


async def test_protocol_schema_and_order_lifecycle(mcp_http: tuple) -> None:
    api, _ = mcp_http
    auth = await identity(api)
    async with session(api, auth) as conn:
        tools = {tool.name: tool for tool in (await conn.list_tools()).tools}
        assert tools.keys() == REQUIRED | SUPPLEMENTARY
        for definition in tools.values():
            assert definition.inputSchema["type"] == "object"
            assert definition.inputSchema["additionalProperties"] is False
            assert definition.outputSchema and definition.outputSchema["type"] == "object"
            assert definition.annotations is not None
            assert "user_id" not in definition.inputSchema.get("properties", {})
            assert "token" not in definition.inputSchema.get("properties", {})
        assert "confirmation_id" in tools["place_order"].inputSchema["required"]
        assert tools["view_cart"].annotations.readOnlyHint
        assert not tools["place_order"].annotations.readOnlyHint
        recommendations = await call(conn, "get_recommendations")
        assert recommendations["period"]
        assert not (await call(conn, "get_usual_order"))["completed_orders"]
        similar = await call(conn, "get_similar_dishes", dish_id="D9611")
        assert all(item["dish"]["id"] != "D9611" for item in similar["items"])
        assert (await call(conn, "view_cart"))["items"] == []
        venues = await call(conn, "search_restaurants", query="Synthetic R961", open_now=True)
        candidate = next(row for row in venues["items"] if row["id"] == "R961")
        assert candidate["max_eligible_price"] and candidate["matching_dish"]["operational"]
        menu = await call(conn, "get_menu", restaurant_id=candidate["id"])
        dish = next(row for row in menu["items"] if row["id"] == "D9612")
        cart = await call(conn, "add_to_cart", dish_id=dish["id"])
        assert cart["pricing"]["total_paise"] == dish["price_paise"]
        await deny(conn, "place_order", "confirmation_required")
        await deny(conn, "place_order", "not_found", confirmation_id="invalid")
        quote = await call(conn, "preview_order")
        placed = await call(conn, "place_order", confirmation_id=quote["confirmation_id"])
        assert placed["status"] == "PLACED"
        await deny(
            conn, "place_order", "confirmation_consumed", confirmation_id=quote["confirmation_id"]
        )
        track = await call(conn, "track_order", order_id=placed["id"])
        assert track["order"]["pricing"] == placed["pricing"]
        assert track["events"][0]["status"] == "PLACED"
        cancelled = await call(conn, "cancel_order", order_id=placed["id"])
        assert cancelled["status"] == "CANCELLED"
        assert (await call(conn, "get_order_history"))["total"] == 1
        assert (await call(conn, "view_cart"))["items"] == []


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer invalid"}, {"Authorization": "Basic invalid"}]
)
async def test_missing_malformed_and_invalid_bearer(mcp_http: tuple, headers: dict) -> None:
    api, _ = mcp_http
    result = await api.post("/mcp", headers=headers, json={})
    assert result.status_code == 401 and result.headers["WWW-Authenticate"] == "Bearer"


async def test_regular_bearer_revocation(mcp_http: tuple) -> None:
    api, _ = mcp_http
    csrf, _ = await browser(api)
    created = await api.post("/api/mcp/tokens", headers=csrf, json={"label": "Synthetic MCP test"})
    assert created.status_code == 201
    token = created.json()
    auth = {"Authorization": "Bearer " + token["token"]}
    async with session(api, auth) as conn:
        assert (await call(conn, "view_cart"))["items"] == []
    assert (
        await api.delete("/api/mcp/tokens/" + token["metadata"]["id"], headers=csrf)
    ).status_code == 204
    assert (await api.post("/mcp", headers=auth, json={})).status_code == 401


async def test_expired_bearer(mcp_http: tuple, identity_db: AsyncEngine) -> None:
    api, _ = mcp_http
    auth = await identity(api)
    async with async_sessionmaker(identity_db).begin() as db:
        await db.execute(
            update(ApiToken)
            .where(ApiToken.token_digest == token_digest(auth["Authorization"].split()[1]))
            .values(expires_at=utc_now() - timedelta(seconds=1))
        )
    assert (await api.post("/mcp", headers=auth, json={})).status_code == 401


async def test_isolation_and_concurrent_calls(mcp_http: tuple) -> None:
    api, _ = mcp_http
    first, second = await identity(api), await identity(api)
    async with session(api, first) as a, session(api, second) as b:
        carts = await asyncio.gather(
            call(a, "add_to_cart", dish_id="D9611"), call(b, "add_to_cart", dish_id="D9612")
        )
        assert carts[0]["id"] != carts[1]["id"]
        assert carts[0]["items"][0]["dish_id"] == "D9611"
        assert carts[1]["items"][0]["dish_id"] == "D9612"
        quote = await call(a, "preview_order")
        await deny(b, "place_order", "not_found", confirmation_id=quote["confirmation_id"])
        placed = await call(a, "place_order", confirmation_id=quote["confirmation_id"])
        await deny(b, "track_order", "not_found", order_id=placed["id"])
        await deny(b, "cancel_order", "not_found", order_id=placed["id"])
        assert (await call(b, "get_order_history"))["total"] == 0


@pytest.mark.parametrize(
    ("dish_id", "code"),
    [
        ("D9613", "diet_violation"),
        ("D9614", "allergen_conflict"),
        ("D9615", "allergen_information_unknown"),
        ("D9631", "restaurant_unavailable"),
    ],
)
async def test_guardrail_rejection_preserves_cart(mcp_http: tuple, dish_id: str, code: str) -> None:
    api, _ = mcp_http
    auth = await identity(api, allergens=["groundnuts"])
    async with session(api, auth) as conn:
        await deny(conn, "add_to_cart", code, dish_id=dish_id)
        assert (await call(conn, "view_cart"))["items"] == []


async def test_budget_malformed_and_cart_mutation(mcp_http: tuple) -> None:
    api, _ = mcp_http
    auth = await identity(api, budget=600)
    async with session(api, auth) as conn:
        await deny(conn, "add_to_cart", "validation_error", dish_id="D9611", price=1)
        await deny(conn, "add_to_cart", "validation_error", dish_id="D9611", user_id="foreign")
        cart = await call(conn, "add_to_cart", dish_id="D9611")
        quote = await call(conn, "preview_order")
        await deny(
            conn, "update_cart_item", "budget_exceeded", item_id=cart["items"][0]["id"], quantity=2
        )
        assert (await call(conn, "view_cart")) == cart
        await call(conn, "replace_cart_item", item_id=cart["items"][0]["id"], dish_id="D9612")
        await deny(
            conn, "place_order", "confirmation_stale", confirmation_id=quote["confirmation_id"]
        )
        await call(conn, "clear_cart", confirm_clear=True)
        assert not (await call(conn, "view_cart"))["items"]


async def test_high_value_and_expiry(mcp_http: tuple, identity_db: AsyncEngine) -> None:
    api, clock = mcp_http
    auth = await identity(api)
    async with session(api, auth) as conn:
        await call(conn, "add_to_cart", dish_id="D9611", quantity=5)
        quote = await call(conn, "preview_order")
        clock.advance(300)
        await deny(
            conn, "place_order", "confirmation_expired", confirmation_id=quote["confirmation_id"]
        )
        quote = await call(conn, "preview_order")
        params = {"confirmation_id": quote["confirmation_id"], "expected_total_paise": 250_000}
        await deny(
            conn,
            "place_order",
            "additional_approval_required",
            confirmation_id=quote["confirmation_id"],
        )
        warning = await call(conn, "confirm_order", **params)
        receipt = await call(conn, "confirm_high_value", **params, warning_id=warning["warning_id"])
        order = await call(
            conn,
            "place_order",
            confirmation_id=quote["confirmation_id"],
            approval_id=receipt["approval_id"],
        )
        clock.advance(45)
        async with async_sessionmaker(identity_db, expire_on_commit=False)() as db:
            await advance_due_orders(db, clock.now())
        await deny(conn, "cancel_order", "order_not_cancellable", order_id=order["id"])


async def test_host_origin_and_http_path(mcp_http: tuple) -> None:
    api, _ = mcp_http
    auth = await identity(api)
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        },
    }
    headers = {**auth, "Accept": "application/json, text/event-stream"}
    assert (
        await api.post("/mcp", headers={**headers, "Host": "untrusted.invalid"}, json=payload)
    ).status_code == 421
    assert (
        await api.post(
            "/mcp", headers={**headers, "Origin": "https://untrusted.invalid"}, json=payload
        )
    ).status_code == 403
    assert (await api.post("/mcp", headers=headers, json=payload)).status_code == 200
    assert (await api.post("/mcp/mcp", headers=headers, json=payload)).status_code == 404


async def test_official_injected_catalogue_through_mcp(
    mcp_http: tuple, identity_db: AsyncEngine
) -> None:
    archive = Path(__file__).resolve().parents[3] / "data/raw/twiggy_genie_v1.zip"
    if not archive.is_file():
        pytest.skip("Local-only official archive is absent")
    api, clock = mcp_http
    async with async_sessionmaker(identity_db)() as db:
        await seed(db, official_batch(archive))
    records = {row["id"]: row for row in json.loads(read_archive(archive)["restaurants.json"])}
    ids = ("R007", "R077", "R023", "R058", "R118", "R041", "R096", "R111")
    verified = []
    for index, venue_id in enumerate(ids):
        source = records[venue_id]
        clock.instant = clock.instant.replace(hour=8 if index < 2 else 12)
        auth = await identity(api, city=source["city"])
        async with session(api, auth) as conn:
            menu = await call(conn, "get_menu", restaurant_id=venue_id)
            assert source["description"] not in json.dumps(menu)
            dish = menu["items"][0]
            if index < 2:
                assert dish["availability"]["status"] == "closed"
                await deny(conn, "add_to_cart", "restaurant_unavailable", dish_id=dish["id"])
            else:
                await call(conn, "add_to_cart", dish_id=dish["id"])
                quote = await call(conn, "preview_order")
                assert quote["pricing"]["total_paise"] == dish["price_paise"]
                assert quote["delivery_address"]["city"] == source["city"]
                await deny(conn, "place_order", "not_found", confirmation_id="invalid")
                assert (await call(conn, "get_order_history"))["total"] == 0
                order = await call(conn, "place_order", confirmation_id=quote["confirmation_id"])
                assert order["delivery_address"] == quote["delivery_address"]
                await call(conn, "cancel_order", order_id=order["id"])
            verified.append(venue_id)
    assert tuple(verified) == ids
