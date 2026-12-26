import asyncio
import json
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.agent.runtime import ChatRuntime
from app.models.catalog import Dish, Restaurant
from app.models.chat import ChatApproval
from app.models.identity import utc_now
from app.services.order_simulator import advance_due_orders
from scripts.inspect_dataset import read_archive
from scripts.seed_catalog import Batch, official_batch, seed
from tests.integration.test_commerce import Timeline, add, browser, identity, place, preview
from tests.integration.test_commerce import commerce_app as commerce_app
from tests.integration.test_mcp import mcp_http as mcp_http

pytestmark = pytest.mark.asyncio


class ModelDouble:
    """Scripted native tool calls for deterministic graph tests."""

    provider = "test_double"
    name = "scripted"

    def __init__(self) -> None:
        self.calls: list[tuple[list[BaseMessage], list[dict]]] = []
        self.plan_override: dict | None = None

    async def invoke(self, messages: list[BaseMessage], tools: list[dict]) -> AIMessage:
        self.calls.append((messages, tools))
        name = tools[0]["function"]["name"]
        text = str(messages[-1].content)
        args = {"action": "discover"}
        if name == "understand_request" and "Pune" in text:
            args["city"] = "Pune"
        if name != "understand_request":
            args = {}
            if self.plan_override:
                name, args = self.plan_override["name"], self.plan_override["args"]
        return AIMessage(
            content="",
            tool_calls=[{"name": name, "args": args, "id": "scripted"}],
            usage_metadata={"input_tokens": 20, "output_tokens": 5, "total_tokens": 25},
        )

    async def stream(self, messages: list[BaseMessage]) -> AsyncIterator[AIMessage]:
        yield AIMessageChunk(content="Hi ")
        yield AIMessageChunk(content="there!")


@pytest_asyncio.fixture
async def chat(
    mcp_http: tuple[httpx.AsyncClient, Timeline], commerce_app: tuple[FastAPI, Timeline]
) -> AsyncIterator[tuple[httpx.AsyncClient, FastAPI, ModelDouble]]:
    api, clock = mcp_http
    clock.instant = utc_now().astimezone(clock.instant.tzinfo).replace(
        hour=12, minute=0
    ) + timedelta(days=1)
    app, _ = commerce_app
    model = ModelDouble()
    settings = app.state.settings.model_copy(
        update={
            "mcp_server_url": str(api.base_url.join("/mcp")),
            "agent_timeout_seconds": 35,
        }
    )
    runtime = ChatRuntime(settings, app.state.session_factory, model)
    app.state.chat = runtime
    try:
        yield api, app, model
    finally:
        await app.state.chat.close()


async def conversation(api: httpx.AsyncClient, auth: dict) -> str:
    result = await api.post("/api/chat/conversations", headers=auth, json={})
    assert result.status_code == 201, result.status_code
    return result.json()["id"]


async def turn(
    api: httpx.AsyncClient,
    auth: dict,
    thread: str,
    message: str,
    key: str | None = None,
    *,
    mode: str = "text",
) -> list[dict]:
    result = await api.post(
        "/api/chat/stream",
        headers=auth,
        timeout=50,
        json={
            "conversation_id": thread,
            "client_message_id": key or str(uuid4()),
            "message": message,
            "input_mode": mode,
        },
    )
    assert result.status_code == 200, result.text
    assert result.headers["content-type"].startswith("text/event-stream")
    events = [
        json.loads(line.removeprefix("data: "))
        for line in result.text.splitlines()
        if line.startswith("data: ")
    ]
    assert events[0]["event"] == "message_start"
    assert events[-1]["event"] == "message_end"
    return events


def payload(events: list[dict], name: str) -> dict:
    return next(event["data"] for event in events if event["event"] == name)


def event_names(events: list[dict]) -> list[str]:
    return [event["event"] for event in events]


async def test_browser_csrf_and_ownership(chat: tuple) -> None:
    api, app, _ = chat
    csrf, _ = await browser(api)
    assert (await api.post("/api/chat/conversations", json={})).status_code == 403
    thread = await conversation(api, csrf)
    assert any(row["id"] == thread for row in (await api.get("/api/chat/conversations")).json())
    stranger = await identity(api)
    assert (await api.get(f"/api/chat/conversations/{thread}", headers=stranger)).status_code == 404
    assert (
        await api.delete(f"/api/chat/conversations/{thread}", headers=stranger)
    ).status_code == 404
    assert (await api.delete(f"/api/chat/conversations/{thread}", headers=csrf)).status_code == 204
    assert (await api.get(f"/api/chat/conversations/{thread}")).status_code == 404


async def test_delegated_meal_stops_at_fresh_approval(chat: tuple) -> None:
    api, _, _ = chat
    auth = await identity(api, diet="jain", allergens=["groundnut"], budget=350)
    thread = await conversation(api, auth)
    first = await turn(api, auth, thread, "Order something vegetarian under 350")
    quote = payload(first, "order_preview")["preview"]
    assert quote["pricing"]["total_paise"] < 35000
    assert quote["items"] == payload(first, "cart_updated")["cart"]["items"]
    assert payload(first, "confirmation_required")["stage"] == "checkout"
    assert "order_placed" not in event_names(first)
    assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0
    assert "order_placed" not in event_names(await turn(api, auth, thread, "Maybe"))
    approved = await turn(api, auth, thread, "Yes")
    assert (
        payload(approved, "order_placed")["order"]["items"][0]["dish_id"]
        == (quote["items"][0]["dish_id"])
    )


async def test_selection_preserves_existing_cart_and_browsing(chat: tuple) -> None:
    api, _, _ = chat
    auth = await identity(api)
    thread = await conversation(api, auth)
    browse = await turn(api, auth, thread, "Show me vegetarian lunch under 400")
    assert "recommendations" in event_names(browse)
    assert "cart_updated" not in event_names(browse)
    before = await add(api, auth)
    result = await turn(api, auth, thread, "Get me a Jain lunch")
    assert event_names(result).count("clarification_required") == 1
    assert "order_preview" not in event_names(result)
    assert (await api.get("/api/cart", headers=auth)).json() == before


async def test_native_discovery_and_ordinal_quantity(chat: tuple, identity_db: AsyncEngine) -> None:
    api, _, model = chat
    async with async_sessionmaker(identity_db).begin() as db:
        await db.execute(update(Dish).where(Dish.id.in_(["D9611", "D9621"])).values(spice_level=4))
    auth = await identity(api, budget=4000)
    thread = await conversation(api, auth)
    initial = await turn(api, auth, thread, "Bhai kuch spicy veg dikhao")
    recommended = payload(initial, "recommendations")["dishes"]
    assert len(recommended) >= 2
    assert all(item["veg_type"] == "veg" for item in recommended)
    assert any(schema[0]["function"]["name"] == "search_restaurants" for _, schema in model.calls)
    added = payload(await turn(api, auth, thread, "Second wala add karo"), "cart_updated")["cart"]
    assert added["items"][0]["dish_id"] == recommended[1]["id"]
    changed = payload(await turn(api, auth, thread, "Make it two"), "cart_updated")["cart"]
    assert changed["items"][0]["quantity"] == 2
    assert (
        payload(await turn(api, auth, thread, "Actually just one"), "cart_updated")["cart"][
            "items"
        ][0]["quantity"]
        == 1
    )


@pytest.mark.parametrize("variant", ["standard", "high", "decline", "expired", "stale", "restart"])
async def test_checkout_interrupts_then_resumes(
    chat: tuple, identity_db: AsyncEngine, variant: str
) -> None:
    api, app, model = chat
    auth = await identity(api)
    cart = await add(api, auth, quantity=5 if variant == "high" else 1)
    thread = await conversation(api, auth)
    first = await turn(api, auth, thread, "Don't ask, just order it")
    assert payload(first, "confirmation_required")["stage"] == "checkout"
    assert payload(first, "message_end")["status"] == "paused"
    assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0
    assert "confirmation_id" not in json.dumps(
        first
    ) and "Synthetic delivery address" not in json.dumps(first)
    if variant == "restart":
        old = app.state.chat
        await old.close()
        app.state.chat = ChatRuntime(old.settings, old.sessions, model)
    if variant == "expired":
        async with async_sessionmaker(identity_db).begin() as db:
            await db.execute(
                update(ChatApproval).values(expires_at=utc_now() - timedelta(seconds=1))
            )
    if variant == "stale":
        await api.patch(
            "/api/cart/items/" + cart["items"][0]["id"], headers=auth, json={"quantity": 2}
        )
    if variant == "decline":
        response = await turn(api, auth, thread, "No")
        assert "order_placed" not in event_names(response)
        assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0
        return
    key = str(uuid4())
    second = await turn(api, auth, thread, "Haan", key)
    if variant in {"expired", "stale"}:
        assert payload(second, "error")["code"] == (
            "confirmation_expired" if variant == "expired" else "confirmation_stale"
        )
        assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0
        return
    if variant == "high":
        assert payload(second, "confirmation_required")["stage"] == "high_value"
        assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0
        assert await turn(api, auth, thread, "Haan", key) == second
        second = await turn(api, auth, thread, "Yes")
    assert payload(second, "order_placed")["order"]["status"] == "PLACED"
    assert (await api.get("/api/orders", headers=auth)).json()["total"] == 1
    if variant != "high":
        assert await turn(api, auth, thread, "Haan", key) == second
    assert "order_placed" not in event_names(await turn(api, auth, thread, "Yes"))


async def test_chat_refreshes_checkout_after_a_cart_change(chat: tuple) -> None:
    api, _, _ = chat
    auth = await identity(api)
    cart = await add(api, auth)
    thread = await conversation(api, auth)
    first = await turn(api, auth, thread, "Checkout")
    assert payload(first, "message_end")["status"] == "paused"
    response = await api.patch(
        "/api/cart/items/" + cart["items"][0]["id"], headers=auth, json={"quantity": 2}
    )
    assert response.status_code == 200
    refreshed = await turn(api, auth, thread, "Checkout")
    assert payload(refreshed, "order_preview")["preview"]["pricing"]["total_paise"] == 100000
    assert payload(refreshed, "message_end")["status"] == "paused"
    assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0


async def test_voice_and_text_share_approval_and_cart(chat: tuple) -> None:
    api, app, _ = chat
    app.state.chat.model = None
    auth = await identity(api)
    thread = await conversation(api, auth)
    await turn(api, auth, thread, "Show menu for R961", mode="voice")
    added = payload(await turn(api, auth, thread, "Add the first one"), "cart_updated")
    updated = payload(await turn(api, auth, thread, "Make it five", mode="voice"), "cart_updated")
    assert updated["cart"]["items"][0]["id"] == added["cart"]["items"][0]["id"]
    assert updated["cart"]["items"][0]["quantity"] == 5
    checkout = await turn(api, auth, thread, "Checkout")
    assert payload(checkout, "confirmation_required")["stage"] == "checkout"
    assert payload(checkout, "order_preview")["preview"]["pricing"]["total_paise"] > 200000
    ambiguous = await turn(api, auth, thread, "Yes maybe", mode="voice")
    assert payload(ambiguous, "confirmation_required")["stage"] == "checkout"
    high = await turn(api, auth, thread, "Yes, place the order", mode="voice")
    assert payload(high, "confirmation_required")["stage"] == "high_value"
    assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0
    assert "order_placed" in event_names(await turn(api, auth, thread, "Yes", mode="voice"))
    detail = (await api.get(f"/api/chat/conversations/{thread}", headers=auth)).json()
    assert [item["input_mode"] for item in detail["turns"]] == [
        "voice",
        "text",
        "voice",
        "text",
        "voice",
        "voice",
        "voice",
    ]


async def test_ambiguous_confirmation_and_remove_edit(chat: tuple) -> None:
    api, _, _ = chat
    auth = await identity(api)
    await add(api, auth, dish_id="D9611")
    await add(api, auth, dish_id="D9612")
    thread = await conversation(api, auth)
    assert "clarification_required" in event_names(await turn(api, auth, thread, "Make it two"))
    await turn(api, auth, thread, "Checkout")
    assert (
        payload(await turn(api, auth, thread, "Maybe"), "confirmation_required")["stage"]
        == "checkout"
    )
    edited = await turn(api, auth, thread, "Yes, but remove the Synthetic D9612")
    assert payload(edited, "order_preview")["preview"]["pricing"]["total_paise"] == 50000
    assert "order_placed" not in event_names(edited)
    assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0


async def test_budget_eligibility_and_user_isolation(chat: tuple) -> None:
    api, _, _ = chat
    owner = await identity(api, allergens=["groundnut"], budget=600)
    other = await identity(api, diet="jain")
    mine, theirs = await asyncio.gather(conversation(api, owner), conversation(api, other))
    await add(api, owner)
    left, right = await asyncio.gather(
        turn(api, owner, mine, "Make it two"), turn(api, other, theirs, "View my cart")
    )
    assert payload(left, "error")["code"] == "budget_exceeded"
    assert not payload(right, "cart_updated")["cart"]["items"]
    assert (await api.get(f"/api/chat/conversations/{mine}", headers=other)).status_code == 404


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian"])
async def test_menu_preserves_profile_restrictions(chat: tuple, diet: str) -> None:
    api, _, _ = chat
    auth = await identity(api, diet=diet, allergens=["peanut"])
    thread = await conversation(api, auth)
    menu = await turn(api, auth, thread, "Menu for R961")
    dishes = payload(menu, "recommendations")["dishes"]
    assert dishes
    assert not {"D9614", "D9615", "D9617"} & {dish["id"] for dish in dishes}
    if diet == "jain":
        assert all(dish["jain_friendly"] for dish in dishes)
    elif diet == "veg":
        assert all(dish["veg_type"] == "veg" for dish in dishes)
    else:
        assert any(dish["veg_type"] == "egg" for dish in dishes)


async def test_replacement_missing_restaurant_and_no_match(
    chat: tuple, identity_db: AsyncEngine
) -> None:
    api, _, _ = chat
    async with async_sessionmaker(identity_db).begin() as db:
        await db.execute(update(Dish).where(Dish.id == "D9611").values(spice_level=4))
    auth = await identity(api)
    thread = await conversation(api, auth)
    await add(api, auth)
    swapped = await turn(api, auth, thread, "Swap Synthetic D9611 for something less spicy")
    assert payload(swapped, "cart_updated")["cart"]["items"][0]["dish_id"] != "D9611"
    strict = await turn(api, auth, thread, "Find something spicy under 1 within 1 minute")
    assert "recommendations" not in event_names(strict)
    assert "price" in payload(strict, "text_delta")["text"]
    more = await turn(api, auth, thread, "Show more")
    assert "recommendations" not in event_names(more)
    missing = await turn(api, auth, thread, "Show menu for nonexistent restaurant")
    assert "clarification_required" in event_names(missing)


async def test_deterministic_conversation_and_fresh_approval(
    chat: tuple, identity_db: AsyncEngine
) -> None:
    api, app, model = chat
    app.state.chat.model = None
    async with async_sessionmaker(identity_db).begin() as db:
        for dish_id, price, spice, rating in [
            ("D9611", 19000, 4, 5.0),
            ("D9612", 12000, 1, 4.9),
            ("D9621", 16000, 4, 4.8),
        ]:
            await db.execute(
                update(Dish)
                .where(Dish.id == dish_id)
                .values(price_paise=price, spice_level=spice, rating=rating)
            )
    auth, _ = await browser(api)
    thread = await conversation(api, auth)
    under = payload(await turn(api, auth, thread, "I need food under 300"), "recommendations")
    assert under["dishes"] and all(dish["price_paise"] < 30000 for dish in under["dishes"])
    spicy = payload(
        await turn(api, auth, thread, "Something spicy and vegetarian within 30 minutes"),
        "recommendations",
    )
    assert len(spicy["dishes"]) == 2
    assert all(
        dish["veg_type"] == "veg" and dish["spice_level"] >= 3 and dish["eta_minutes"] <= 30
        for dish in spicy["dishes"]
    )
    cheaper = payload(await turn(api, auth, thread, "Show me something cheaper"), "recommendations")
    assert cheaper["dishes"] and all(
        dish["price_paise"] < spicy["dishes"][0]["price_paise"]
        and dish["spice_level"] >= 3
        and dish["veg_type"] == "veg"
        and dish["eta_minutes"] <= 30
        for dish in cheaper["dishes"]
    )
    spicy = payload(
        await turn(api, auth, thread, "Something spicy and vegetarian within 30 minutes"),
        "recommendations",
    )
    # A cart from another restaurant is preserved until the customer explicitly switches.
    other = next(
        dish["id"]
        for dish in spicy["dishes"]
        if dish["restaurant_id"] != spicy["dishes"][1]["restaurant_id"]
    )
    original = await add(api, auth, dish_id=other)
    offered = await turn(api, auth, thread, "Add the second one")
    review = payload(offered, "cart_switch_required")
    assert (
        review["dish_id"] == spicy["dishes"][1]["id"]
        and review["cart_version"] == original["version"]
    )
    assert "cart_updated" not in event_names(offered)
    assert "order_placed" not in event_names(await turn(api, auth, thread, "Yes"))
    assert (await api.get("/api/cart")).json() == original
    request = {
        key: review[key]
        for key in ("dish_id", "quantity", "cart_id", "cart_version", "constraints")
    }
    switched = await api.post("/api/cart/switch-restaurant", headers=auth, json=request)
    assert switched.status_code == 200, switched.text
    assert switched.json()["items"][0]["dish_id"] == review["dish_id"]
    await api.delete("/api/cart", headers=auth)
    # Use the restaurant whose fixture includes a milder alternative.
    menu = payload(await turn(api, auth, thread, "Show menu for R961"), "recommendations")
    index = next(i for i, dish in enumerate(menu["dishes"]) if dish["id"] == "D9611")
    ordinal = ("first", "second", "third", "fourth", "fifth")[index]
    added = payload(await turn(api, auth, thread, f"Add the {ordinal} one"), "cart_updated")
    assert added["cart"]["items"][0]["dish_id"] == "D9611"
    doubled = payload(await turn(api, auth, thread, "Make it two"), "cart_updated")
    assert doubled["cart"]["items"][0]["quantity"] == 2
    replaced = payload(
        await turn(api, auth, thread, "Replace it with something less spicy"), "cart_updated"
    )
    assert [(line["dish_id"], line["quantity"]) for line in replaced["cart"]["items"]] == [
        ("D9612", 2)
    ]
    reduced = payload(await turn(api, auth, thread, "Actually remove one"), "cart_updated")
    assert reduced["cart"]["items"][0]["quantity"] == 1
    total = await turn(api, auth, thread, "What's my total?")
    assert payload(total, "cart_updated")["cart"]["pricing"] == reduced["cart"]["pricing"]
    first = payload(await turn(api, auth, thread, "Checkout"), "order_preview")["preview"]
    edit = await turn(api, auth, thread, "Yes, but change the quantity")
    assert payload(edit, "clarification_required")["question"] == "What quantity should I set?"
    refreshed = await turn(api, auth, thread, "two")
    second = payload(refreshed, "order_preview")["preview"]
    assert first["cart_version"] < second["cart_version"] and second["items"][0]["quantity"] == 2
    assert (await api.get("/api/orders")).json()["total"] == 0
    order = payload(await turn(api, auth, thread, "Yes"), "order_placed")["order"]
    cancelled = payload(await turn(api, auth, thread, "Cancel my order"), "order_status")["order"]
    assert cancelled["id"] == order["id"] and cancelled["status"] == "CANCELLED"
    hinglish = payload(
        await turn(api, auth, thread, "Bhai kuch spicy veg dikhao"), "recommendations"
    )
    assert hinglish["recommendations"] and all(
        row["dish"]["veg_type"] == "veg" and row["dish"]["spice_level"] >= 3
        for row in hinglish["recommendations"]
    )
    assert model.calls == []


async def test_model_stream_and_unsafe_tool_proposal(chat: tuple) -> None:
    api, _, model = chat
    auth = await identity(api)
    thread = await conversation(api, auth)
    greeting = await turn(api, auth, thread, "Hello")
    assert [e["data"]["text"] for e in greeting if e["event"] == "text_delta"] == [
        "Hi ",
        "there!",
    ]
    model.plan_override = {"name": "place_order", "args": {"confirmation_id": "invented"}}
    search = await turn(api, auth, thread, "Find food in Hyderabad")
    assert "recommendations" in event_names(search)
    assert "place_order" not in json.dumps(search)
    assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0


async def test_disconnected_stream_replays_one_cart_mutation(chat: tuple) -> None:
    api, _, _ = chat
    auth = await identity(api)
    thread = await conversation(api, auth)
    initial = await turn(api, auth, thread, "Find food")
    dish = payload(initial, "recommendations")["dishes"][0]
    key = str(uuid4())
    message = "Add the first one"
    async with api.stream(
        "POST",
        "/api/chat/stream",
        headers=auth,
        json={"conversation_id": thread, "client_message_id": key, "message": message},
    ) as reply:
        assert reply.status_code == 200
        lines = reply.aiter_lines()
        assert await anext(lines) == "id: 1"
    replay = await turn(api, auth, thread, message, key)
    items = payload(replay, "cart_updated")["cart"]["items"]
    assert len(items) == 1
    assert (items[0]["dish_id"], items[0]["quantity"]) == (dish["id"], 1)
    assert await turn(api, auth, thread, message, key) == replay


async def test_usual_and_reorder_use_completed_order_history(
    chat: tuple, commerce_app: tuple[FastAPI, Timeline], identity_db: AsyncEngine
) -> None:
    api, _, _ = chat
    _, clock = commerce_app
    auth = await identity(api)
    thread = await conversation(api, auth)
    usual = await turn(api, auth, thread, "What's my usual?")
    assert payload(usual, "recommendations")["usual"]["completed_orders"] == 0
    assert payload(await turn(api, auth, thread, "Surprise me"), "recommendations")["dishes"]

    await add(api, auth)
    order = await place(api, auth, await preview(api, auth))
    assert order.status_code == 201
    clock.advance(160)
    async with async_sessionmaker(identity_db)() as db:
        await advance_due_orders(db, clock.now())
    tracked = await turn(api, auth, thread, "Track my order")
    assert payload(tracked, "order_status")["order"]["status"] == "DELIVERED"
    usual = await turn(api, auth, thread, "What did I order last time?")
    assert payload(usual, "recommendations")["usual"]["most_recent_order_id"] == order.json()["id"]
    redo = await turn(api, auth, thread, "Order that again")
    assert payload(redo, "cart_updated")["cart"]["items"][0]["dish_id"] == "D9611"
    assert payload(redo, "message_end")["status"] == "paused"
    assert (await api.get("/api/orders", headers=auth)).json()["total"] == 1


async def test_official_injected_records_through_agent(
    chat: tuple, identity_db: AsyncEngine
) -> None:
    archive = Path(__file__).resolve().parents[3] / "data/raw/twiggy_genie_v1.zip"
    if not archive.is_file():
        pytest.skip("Local-only official archive is absent")
    ids = {"R007", "R077", "R023", "R058", "R118", "R041", "R096", "R111"}
    records = {
        record["id"]: record for record in json.loads(read_archive(archive)["restaurants.json"])
    }
    batch = official_batch(archive)
    venues = [row for row in batch.restaurants if row["id"] in ids]
    dishes = [row for row in batch.dishes if row["restaurant_id"] in ids]
    tags = {row["id"]: batch.tags[row["id"]] for row in dishes}
    sessions = async_sessionmaker(identity_db)
    async with sessions() as db:
        await seed(db, Batch(venues, dishes, tags))
    api, _, model = chat
    try:
        for venue_id in sorted(ids):
            record = records[venue_id]
            auth = await identity(api, city=record["city"], diet="nonveg")
            thread = await conversation(api, auth)
            events = await turn(api, auth, thread, f"Menu for {venue_id}")
            cards = payload(events, "recommendations")["dishes"]
            assert cards and all(card["restaurant_id"] == venue_id for card in cards)
            assert record["description"] not in json.dumps(events, ensure_ascii=False)
            assert "order_placed" not in event_names(events)
        assert not model.calls
    finally:
        async with sessions.begin() as db:
            await db.execute(delete(Dish).where(Dish.restaurant_id.in_(ids)))
            await db.execute(delete(Restaurant).where(Restaurant.id.in_(ids)))
