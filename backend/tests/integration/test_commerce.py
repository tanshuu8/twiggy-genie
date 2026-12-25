import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.api.routes.commerce import commerce_clock
from app.core.config import Settings
from app.main import create_app
from app.models.catalog import Dish
from app.models.commerce import Cart, Order, OrderConfirmation, OrderEvent, OrderItem
from app.models.identity import utc_now
from app.services import checkout
from app.services.accounts import token_digest
from app.services.catalog_rules import LOCAL_ZONE
from app.services.order_simulator import advance_due_orders
from scripts.seed_catalog import prepare, seed

pytestmark = pytest.mark.asyncio


@dataclass
class Timeline:
    instant: datetime = datetime(2026, 12, 21, 12, tzinfo=LOCAL_ZONE)

    def now(self) -> datetime:
        return self.instant

    def advance(self, seconds: int) -> None:
        self.instant += timedelta(seconds=seconds)


def venue(key: str, *, open_flag: bool = True) -> dict:
    return {
        "id": key,
        "name": f"Synthetic {key}",
        "city": "Hyderabad",
        "cuisine": "Chinese",
        "lat": 17.39,
        "lng": 78.48,
        "rating": 4.2,
        "open_hours": "10:00-23:00",
        "is_open": open_flag,
        "price_band": 2,
    }


def dish(key: str, restaurant: str = "R961", **overrides: object) -> dict:
    return {
        "id": key,
        "restaurant_id": restaurant,
        "name": f"Synthetic {key}",
        "veg_type": "veg",
        "jain_friendly": True,
        "spice_level": 2,
        "allergens": [],
        "price": 500,
        "rating": 4.0,
        "prep_minutes": 10,
        **overrides,
    }


@pytest_asyncio.fixture
async def commerce_app(identity_db: AsyncEngine) -> AsyncIterator[tuple[FastAPI, Timeline]]:
    maker = async_sessionmaker(identity_db, expire_on_commit=False)
    async with maker() as db:
        await seed(
            db,
            prepare(
                [venue("R961"), venue("R962"), venue("R963", open_flag=False)],
                [
                    dish("D9611"),
                    dish("D9612", price=300),
                    dish("D9613", veg_type="egg", jain_friendly=False, allergens=["egg"]),
                    dish("D9614", allergens=["peanut"]),
                    dish("D9615", allergens=None),
                    dish("D9616", jain_friendly=False),
                    dish("D9617", veg_type="nonveg", jain_friendly=False),
                    dish("D9618", allergens=["dairy"]),
                    dish("D9619", price=2000),
                    dish("D9621", "R962"),
                    dish("D9631", "R963"),
                ],
            ),
        )
    settings = Settings(
        _env_file=None,
        app_environment="test",
        postgres_password=None,
        redis_url=None,
        elasticsearch_url=None,
        auth_signup_rate_limit=120,
        auth_eval_rate_limit=1000,
        order_simulator_enabled=False,
    )
    app = create_app(settings)
    timeline = Timeline()
    app.dependency_overrides[commerce_clock] = lambda: timeline.now
    app.dependency_overrides[utc_now] = timeline.now
    app.state.mcp_clock = timeline.now
    async with app.router.lifespan_context(app):
        app.state.session_factory = maker
        yield app, timeline


@pytest_asyncio.fixture
async def commerce(
    commerce_app: tuple[FastAPI, Timeline],
) -> AsyncIterator[tuple[httpx.AsyncClient, Timeline]]:
    app, timeline = commerce_app
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as api:
        yield api, timeline


async def identity(
    api: httpx.AsyncClient,
    *,
    budget: int = 4000,
    allergens: list[str] | None = None,
    diet: str = "veg",
    city: str = "Hyderabad",
) -> dict[str, str]:
    response = await api.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "city": city,
            "allergens": allergens or [],
            "budget": budget,
        },
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['token']}"}


async def browser(api: httpx.AsyncClient, budget: int = 4000) -> tuple[dict[str, str], str]:
    auth = await api.post(
        "/api/auth/signup",
        json={
            "email": f"checkout-{uuid4().hex}@example.com",
            "full_name": "Synthetic buyer",
            "password": "Synthetic test passphrase 486",
        },
    )
    assert auth.status_code == 201
    csrf = {"X-CSRF-Token": auth.json()["csrf_token"]}
    profile = await api.patch(
        "/api/profile",
        headers=csrf,
        json={
            "diet": "veg",
            "city": "Hyderabad",
            "budget": budget,
        },
    )
    assert profile.status_code == 200
    address = await api.post(
        "/api/addresses",
        headers=csrf,
        json={
            "label": "Home",
            "details": "Synthetic delivery address",
            "city": "Hyderabad",
            "latitude": 17.39,
            "longitude": 78.48,
        },
    )
    assert address.status_code == 201
    return csrf, address.json()["id"]


async def add(
    api: httpx.AsyncClient, headers: dict, quantity: int = 1, dish_id: str = "D9611"
) -> dict:
    response = await api.post(
        "/api/cart/items",
        headers=headers,
        json={
            "dish_id": dish_id,
            "quantity": quantity,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def preview(api: httpx.AsyncClient, headers: dict) -> dict:
    response = await api.post("/api/orders/preview", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def place(
    api: httpx.AsyncClient, headers: dict, quote: dict, **extra: object
) -> httpx.Response:
    return await api.post(
        "/api/orders",
        headers=headers,
        json={
            "confirmation_id": quote["confirmation_id"],
            **extra,
        },
    )


async def test_cart_crud_atomic_replace_and_restaurant_conflict(commerce: tuple) -> None:
    api, _ = commerce
    user = await identity(api)
    empty = (await api.get("/api/cart", headers=user)).json()
    assert empty["items"] == [] and empty["version"] == 0
    one = await add(api, user)
    line_id = one["items"][0]["id"]
    assert one["pricing"]["subtotal_paise"] == 50000
    path = f"/api/cart/items/{line_id}"
    two = (await api.patch(path, headers=user, json={"quantity": 2})).json()
    assert two["items"][0]["quantity"] == 2 and two["version"] == one["version"] + 1
    duplicate = await add(api, user)
    assert len(duplicate["items"]) == 1 and duplicate["items"][0]["quantity"] == 3
    reordered = (await api.post(path + "/replace", headers=user, json={"dish_id": "D9612"})).json()
    assert reordered["items"][0]["id"] == line_id
    assert (
        reordered["items"][0]["dish_id"] == "D9612" and reordered["pricing"]["total_paise"] == 90000
    )
    conflict = await api.post("/api/cart/items", headers=user, json={"dish_id": "D9621"})
    assert (
        conflict.status_code == 409 and conflict.json()["error"]["code"] == "different_restaurant"
    )
    assert (await api.get("/api/cart", headers=user)).json() == reordered
    failed = await api.post(path + "/replace", headers=user, json={"dish_id": "D9631"})
    assert failed.status_code == 409
    assert (await api.get("/api/cart", headers=user)).json() == reordered
    removed = (await api.delete(path, headers=user)).json()
    assert removed["items"] == [] and removed["version"] == reordered["version"] + 1
    another = await add(api, user, dish_id="D9621")
    cleared = (await api.delete("/api/cart", headers=user)).json()
    assert cleared["items"] == [] and cleared["version"] == another["version"] + 1


@pytest.mark.parametrize(
    "data",
    [
        {"quantity": 0},
        {"quantity": -1},
        {"quantity": 100},
        {"quantity": 1.5},
        {"quantity": True},
        {"unit_price_paise": 1},
        {"user_id": "forbidden"},
    ],
)
async def test_invalid_quantity_and_client_overrides(commerce: tuple, data: dict) -> None:
    api, _ = commerce
    auth = await identity(api)
    response = await api.post("/api/cart/items", headers=auth, json={"dish_id": "D9611", **data})
    assert response.status_code == 422
    assert (await api.get("/api/cart", headers=auth)).json()["items"] == []


async def test_switch_restaurant_requires_current_cart_and_preserves_failed_edits(
    commerce: tuple,
) -> None:
    api, _ = commerce
    auth, _ = await browser(api)
    await add(api, auth, dish_id="D9611")
    original = await add(api, auth, dish_id="D9612")
    path = "/api/cart/switch-restaurant"
    payload = {"cart_id": original["id"], "cart_version": original["version"], "dish_id": "D9621"}
    assert (await api.post(path, json=payload)).status_code == 403
    rejected = await api.post(path, headers=auth, json={**payload, "dish_id": "D9631"})
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "restaurant_unavailable"
    same = await api.post(path, headers=auth, json={**payload, "dish_id": "D9611"})
    assert same.status_code == 409 and same.json()["error"]["code"] == "same_restaurant"
    assert (await api.get("/api/cart")).json() == original

    current = await add(api, auth, dish_id="D9612")
    stale = await api.post(path, headers=auth, json=payload)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "cart_changed"
    assert (await api.get("/api/cart")).json() == current

    quote = await preview(api, auth)
    switched = await api.post(
        path, headers=auth, json={**payload, "cart_version": current["version"]}
    )
    assert switched.status_code == 200, switched.text
    result = switched.json()
    assert result["version"] == current["version"] + 1
    assert result["restaurant"]["id"] == "R962"
    assert [(item["dish_id"], item["quantity"]) for item in result["items"]] == [("D9621", 1)]
    assert (await place(api, auth, quote)).json()["error"]["code"] == "confirmation_stale"


@pytest.mark.parametrize(
    ("dish_id", "code"),
    [
        ("D9631", "restaurant_unavailable"),
        ("D9613", "diet_violation"),
        ("D9614", "allergen_conflict"),
        ("D9615", "allergen_information_unknown"),
    ],
)
async def test_closed_diet_and_allergen_rejection(commerce: tuple, dish_id: str, code: str) -> None:
    api, _ = commerce
    auth = await identity(api, allergens=["peanut"])
    response = await api.post("/api/cart/items", headers=auth, json={"dish_id": dish_id})
    assert response.status_code == 409 and response.json()["error"]["code"] == code


@pytest.mark.parametrize(("quantity", "high"), [(4, False), (5, True)])
async def test_exact_high_value_boundary_and_separate_approval(
    commerce: tuple, quantity: int, high: bool
) -> None:
    api, _ = commerce
    auth = await identity(api)
    await add(api, auth, quantity)
    quote = await preview(api, auth)
    assert quote["pricing"]["total_paise"] == quantity * 50000
    assert quote["additional_confirmation_required"] is high
    assert quote["pricing"]["additional_paise"] == quote["pricing"]["delivery_paise"] == 0
    approval_body = {
        "confirmation_id": quote["confirmation_id"],
        "expected_total_paise": quantity * 50000,
    }
    if high:
        assert (await place(api, auth, quote)).json()["error"][
            "code"
        ] == "additional_approval_required"
        assert (await place(api, auth, quote, approved=True)).status_code == 422
        initial = await api.post("/api/orders/confirm", headers=auth, json=approval_body)
        assert initial.json()["state"] == "awaiting_high_value_approval"
        approval_body["warning_id"] = initial.json()["warning_id"]
        assert (
            await api.post(
                "/api/orders/confirm-high-value",
                headers=auth,
                json={**approval_body, "expected_total_paise": 1},
            )
        ).status_code == 409
        approved = await api.post(
            "/api/orders/confirm-high-value", headers=auth, json=approval_body
        )
        assert approved.status_code == 200
        assert (await place(api, auth, quote, approval_id="wrong")).status_code == 409
        assert (
            await place(api, auth, quote, approval_id=approved.json()["approval_id"])
        ).status_code == 201
    else:
        assert (
            await api.post("/api/orders/confirm-high-value", headers=auth, json=approval_body)
        ).status_code == 409
        assert (await place(api, auth, quote)).status_code == 201


async def test_budget_revision_requires_fresh_preview_and_csrf(commerce: tuple) -> None:
    api, _ = commerce
    auth, _ = await browser(api, budget=600)
    assert (await api.post("/api/cart/items", json={"dish_id": "D9611"})).status_code == 403
    cart = await add(api, auth)
    quote = await preview(api, auth)
    path = f"/api/cart/items/{cart['items'][0]['id']}"
    response = await api.patch(path, headers=auth, json={"quantity": 2})
    assert response.status_code == 409 and response.json()["error"]["code"] == "budget_exceeded"
    assert (await api.patch("/api/profile", headers=auth, json={"budget": 1100})).status_code == 200
    assert (await place(api, auth, quote)).json()["error"]["code"] == "confirmation_stale"
    assert (await api.patch(path, headers=auth, json={"quantity": 2})).status_code == 200
    assert (await place(api, auth, await preview(api, auth))).status_code == 201


async def test_confirmation_validation_and_mutation_invalidation(commerce: tuple) -> None:
    api, timeline = commerce
    auth = await identity(api)
    assert (await api.post("/api/orders/preview", headers=auth)).status_code == 409
    assert (await api.post("/api/orders", headers=auth, json={})).status_code == 422
    assert (await place(api, auth, {"confirmation_id": "invalid"})).status_code == 404
    cart = await add(api, auth)
    old = await preview(api, auth)
    await api.patch(f"/api/cart/items/{cart['items'][0]['id']}", headers=auth, json={"quantity": 2})
    assert (await place(api, auth, old)).json()["error"]["code"] == "confirmation_stale"
    expired = await preview(api, auth)
    timeline.advance(300)
    assert (await place(api, auth, expired)).json()["error"]["code"] == "confirmation_expired"


async def test_address_and_catalogue_price_changes_require_new_preview(
    commerce: tuple,
    identity_db: AsyncEngine,
) -> None:
    api, _ = commerce
    auth, address_id = await browser(api)
    await add(api, auth)
    first = await preview(api, auth)
    patch = await api.patch(
        f"/api/addresses/{address_id}", headers=auth, json={"details": "Updated"}
    )
    assert patch.status_code == 200
    assert (await place(api, auth, first)).json()["error"]["code"] == "confirmation_stale"
    second = await preview(api, auth)
    async with async_sessionmaker(identity_db)() as db:
        await db.execute(update(Dish).where(Dish.id == "D9611").values(price_paise=51500))
        await db.commit()
    try:
        assert (await place(api, auth, second)).json()["error"]["code"] == "confirmation_stale"
        order = (await place(api, auth, await preview(api, auth))).json()
        assert order["items"][0]["unit_price_paise"] == 51500
    finally:
        async with async_sessionmaker(identity_db)() as db:
            await db.execute(update(Dish).where(Dish.id == "D9611").values(price_paise=50000))
            await db.commit()
    history = (await api.get(f"/api/orders/{order['id']}", headers=auth)).json()
    assert history["pricing"]["total_paise"] == 51500
    async with async_sessionmaker(identity_db)() as db:
        with pytest.raises(IntegrityError):
            await db.execute(
                update(OrderItem)
                .where(OrderItem.order_id == UUID(order["id"]))
                .values(unit_price_paise=1)
            )


async def test_cross_user_isolation_and_duplicate_checkout(
    commerce: tuple, identity_db: AsyncEngine
) -> None:
    api, _ = commerce
    owner = await identity(api)
    other = await identity(api)
    buyer_cart = await add(api, owner)
    other_cart = await add(api, other, dish_id="D9612")
    private_item = buyer_cart["items"][0]["id"]
    assert (
        await api.patch(
            f"/api/cart/items/{private_item}",
            headers=other,
            json={"quantity": 2},
        )
    ).status_code == 404
    assert (await api.get("/api/cart", headers=other)).json() == other_cart
    quote = await preview(api, owner)
    assert (await place(api, other, quote)).status_code == 404
    responses = await asyncio.gather(*(place(api, owner, quote) for _ in range(4)))
    assert sorted(response.status_code for response in responses) == [201, 409, 409, 409]
    order_id = next(response.json()["id"] for response in responses if response.status_code == 201)
    own_orders = (await api.get("/api/orders?page_size=1", headers=owner)).json()
    assert own_orders["total"] == 1 and own_orders["items"][0]["id"] == order_id
    assert (await api.get("/api/orders", headers=other)).json()["total"] == 0
    for path in (f"/api/orders/{order_id}", f"/api/orders/{order_id}/track"):
        assert (await api.get(path, headers=other)).status_code == 404
    assert (await api.post(f"/api/orders/{order_id}/cancel", headers=other)).status_code == 404
    assert (await place(api, owner, quote)).json()["error"]["code"] == "confirmation_consumed"
    assert (await api.get("/api/cart", headers=owner)).json()["items"] == []
    async with async_sessionmaker(identity_db)() as db:
        row = await db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.token_digest == token_digest(quote["confirmation_id"])
            )
        )
        assert row and row.consumed_at and len(row.token_digest) == 32
        assert quote["confirmation_id"].encode() not in row.token_digest
        assert (
            await db.scalar(
                select(func.count()).select_from(Order).where(Order.confirmation_id == row.id)
            )
            == 1
        )


async def test_checkout_rollback_preserves_cart_and_confirmation(
    commerce: tuple,
    identity_db: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, _ = commerce
    auth = await identity(api)
    original = await add(api, auth)
    quote = await preview(api, auth)

    async def fail_after_writes(*args: object) -> None:
        raise RuntimeError("Synthetic post-write failure")

    with monkeypatch.context() as context:
        context.setattr(checkout, "invalidate_previews", fail_after_writes)
        response = await place(api, auth, quote)
        assert response.status_code == 500
    async with async_sessionmaker(identity_db)() as db:
        row = await db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.token_digest == token_digest(quote["confirmation_id"])
            )
        )
        assert row and row.consumed_at is None
        assert await db.scalar(select(Order.id).where(Order.confirmation_id == row.id)) is None
        assert (await db.get(Cart, UUID(original["id"]))).version == original["version"]
    assert (await api.get("/api/cart", headers=auth)).json() == original
    assert (await place(api, auth, quote)).status_code == 201


async def test_dietary_profile_change_blocks_checkout(commerce: tuple) -> None:
    api, _ = commerce
    auth, _ = await browser(api)
    await add(api, auth, dish_id="D9614")
    quote = await preview(api, auth)
    assert (
        await api.patch("/api/profile", headers=auth, json={"allergens": ["peanuts"]})
    ).status_code == 200
    response = await place(api, auth, quote)
    assert response.status_code == 409 and response.json()["error"]["code"] == "confirmation_stale"


async def test_complete_persistent_timeline_and_recovery(
    commerce: tuple, identity_db: AsyncEngine
) -> None:
    api, timeline = commerce
    auth = await identity(api)
    await add(api, auth)
    order = (await place(api, auth, await preview(api, auth))).json()
    url = f"/api/orders/{order['id']}/track"
    first = (await api.get(url, headers=auth)).json()
    assert first["status"] == "PLACED" and [event["status"] for event in first["events"]] == [
        "PLACED"
    ]
    for delta, expected in [
        (15, "ACCEPTED"),
        (30, "PREPARING"),
        (45, "OUT_FOR_DELIVERY"),
        (60, "DELIVERED"),
    ]:
        timeline.advance(delta)
        async with async_sessionmaker(identity_db)() as db:
            await advance_due_orders(db, timeline.now())
        state = (await api.get(url, headers=auth)).json()
        assert state["status"] == expected
    sequence = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert [event["status"] for event in state["events"]] == sequence
    assert state["next_transition_at"] is None

    await add(api, auth)
    missed = (await place(api, auth, await preview(api, auth))).json()
    start = timeline.now()
    timeline.advance(155)

    async def resumed_worker() -> None:
        async with async_sessionmaker(identity_db)() as db:
            await advance_due_orders(db, timeline.now())

    await asyncio.gather(resumed_worker(), resumed_worker())
    events = (await api.get(f"/api/orders/{missed['id']}/track", headers=auth)).json()["events"]
    assert [row["status"] for row in events] == sequence
    for offset, event in zip([0, 15, 45, 90, 150], events, strict=True):
        assert datetime.fromisoformat(event["occurred_at"]) == start + timedelta(seconds=offset)
    async with async_sessionmaker(identity_db)() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(OrderEvent)
                .where(OrderEvent.order_id == UUID(missed["id"]))
            )
            == 5
        )


@pytest.mark.parametrize(("elapsed", "allowed"), [(0, True), (15, True), (45, False)])
async def test_cancellation_boundaries_with_worker_race(
    commerce: tuple,
    identity_db: AsyncEngine,
    elapsed: int,
    allowed: bool,
) -> None:
    api, timeline = commerce
    auth = await identity(api)
    await add(api, auth)
    order = (await place(api, auth, await preview(api, auth))).json()
    timeline.advance(elapsed)

    async def worker() -> None:
        async with async_sessionmaker(identity_db)() as db:
            await advance_due_orders(db, timeline.now())

    response, _ = await asyncio.gather(
        api.post(f"/api/orders/{order['id']}/cancel", headers=auth), worker()
    )
    assert response.status_code == (200 if allowed else 409)
    expected = "CANCELLED" if allowed else "PREPARING"
    current = (await api.get(f"/api/orders/{order['id']}/track", headers=auth)).json()
    assert current["status"] == expected
    assert current["events"][-1]["status"] == expected
    if allowed:
        assert current["next_transition_at"] is None
