import asyncio
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.models.catalog import Dish, Restaurant
from app.models.commerce import OrderConfirmation
from app.services import addresses, carts, profiles
from app.services.accounts import token_digest
from app.services.order_simulator import advance_due_orders
from tests.integration.test_commerce import add, browser, identity, place, preview

pytestmark = pytest.mark.asyncio


async def test_high_value_warning_is_distinct_bound_and_single_use(
    commerce: tuple, identity_db: AsyncEngine
) -> None:
    api, _ = commerce
    async with async_sessionmaker(identity_db).begin() as db:
        await db.execute(update(Dish).where(Dish.id == "D9619").values(price_paise=200_001))
    auth = await identity(api)
    await add(api, auth, dish_id="D9619")
    quote = await preview(api, auth)
    payload = {"confirmation_id": quote["confirmation_id"], "expected_total_paise": 200_001}
    assert quote["additional_confirmation_required"]
    early = await api.post("/api/orders/confirm-high-value", headers=auth, json=payload)
    assert early.json()["error"]["code"] == "initial_confirmation_required"
    wrong_total = await api.post(
        "/api/orders/confirm", headers=auth, json={**payload, "expected_total_paise": 200_000}
    )
    assert wrong_total.json()["error"]["code"] == "approval_total_mismatch"
    warning = (await api.post("/api/orders/confirm", headers=auth, json=payload)).json()
    missing = await api.post("/api/orders/confirm-high-value", headers=auth, json=payload)
    assert missing.json()["error"]["code"] == "high_value_warning_required"
    assert (await place(api, auth, quote, approval_id=warning["warning_id"])).status_code == 409
    stranger = await identity(api)
    await add(api, stranger, dish_id="D9619")
    foreign = await api.post(
        "/api/orders/confirm-high-value",
        headers=stranger,
        json={**payload, "warning_id": warning["warning_id"]},
    )
    assert foreign.status_code == 404
    assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0
    approved = await api.post(
        "/api/orders/confirm-high-value",
        headers=auth,
        json={**payload, "warning_id": warning["warning_id"]},
    )
    receipt = approved.json()["approval_id"]
    assert (await place(api, auth, quote, approval_id=receipt)).status_code == 201
    assert (await place(api, auth, quote, approval_id=receipt)).json()["error"]["code"] == (
        "confirmation_consumed"
    )
    assert (await api.get("/api/orders", headers=auth)).json()["total"] == 1
    assert (await api.get("/api/orders", headers=stranger)).json()["total"] == 0


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ("allergy", "confirmation_stale"),
        ("default_address", "confirmation_stale"),
        ("price_reverted", "confirmation_stale"),
        ("closed", "restaurant_unavailable"),
        ("reopened", "confirmation_stale"),
        ("expired", "confirmation_expired"),
        ("temporary_diet", "confirmation_stale"),
        ("item_replaced", "confirmation_stale"),
    ],
)
async def test_quote_revalidation_does_not_consume_or_order(
    commerce: tuple, identity_db: AsyncEngine, change: str, error: str
) -> None:
    api, clock = commerce
    if change == "closed":
        clock.advance(11 * 60 * 60 - 1)
    auth, _ = await browser(api)
    cart = await add(api, auth, dish_id="D9614")
    quote = await preview(api, auth)
    maker = async_sessionmaker(identity_db)
    if change == "allergy":
        await api.patch("/api/profile", headers=auth, json={"allergens": ["groundnuts"]})
        assert (await api.post("/api/orders/preview", headers=auth)).json()["error"]["code"] == (
            "allergen_conflict"
        )
    elif change == "default_address":
        response = await api.post(
            "/api/addresses",
            headers=auth,
            json={
                "label": "New",
                "details": "Synthetic new address",
                "city": "Hyderabad",
                "is_default": True,
            },
        )
        assert response.status_code == 201
    elif change == "price_reverted":
        for price in (50_001, 50_000):
            async with maker.begin() as db:
                await db.execute(update(Dish).where(Dish.id == "D9614").values(price_paise=price))
    elif change == "closed":
        clock.advance(1)
    elif change == "reopened":
        for flag in (False, True):
            async with maker.begin() as db:
                await db.execute(
                    update(Restaurant).where(Restaurant.id == "R961").values(source_is_open=flag)
                )
    elif change == "expired":
        clock.advance(300)
    elif change == "temporary_diet":
        await api.patch(
            "/api/cart/constraints", headers=auth, json={"constraints": {"diet": "jain"}}
        )
    else:
        response = await api.post(
            f"/api/cart/items/{cart['items'][0]['id']}/replace",
            headers=auth,
            json={"dish_id": "D9611"},
        )
        assert response.status_code == 200
    before = (await api.get("/api/cart", headers=auth)).json()
    rejected = await place(api, auth, quote)
    assert rejected.json()["error"]["code"] == error
    assert (await api.get("/api/cart", headers=auth)).json() == before
    assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0
    async with maker() as db:
        confirmation = await db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.token_digest == token_digest(quote["confirmation_id"])
            )
        )
        assert confirmation is not None and confirmation.consumed_at is None


@pytest.mark.parametrize("mutation", ["cart", "profile", "address"])
async def test_mutation_wins_while_checkout_waits_on_owner_lock(
    commerce: tuple, monkeypatch: pytest.MonkeyPatch, mutation: str
) -> None:
    api, _ = commerce
    auth, address = await browser(api)
    cart = await add(api, auth)
    quote = await preview(api, auth)
    acquired, release = asyncio.Event(), asyncio.Event()
    if mutation == "cart":
        original_snapshot = carts.snapshot

        async def hold_cart(*args: object, **kwargs: object):
            if kwargs.get("operation") == "edit_cart":
                acquired.set()
                await release.wait()
            return await original_snapshot(*args, **kwargs)

        monkeypatch.setattr(carts, "snapshot", hold_cart)
        edit = api.patch(
            f"/api/cart/items/{cart['items'][0]['id']}", headers=auth, json={"quantity": 2}
        )
    else:
        module = profiles if mutation == "profile" else addresses
        original_lock = module.lock_user

        async def hold_owner(*args: object):
            user = await original_lock(*args)
            acquired.set()
            await release.wait()
            return user

        monkeypatch.setattr(module, "lock_user", hold_owner)
        edit = (
            api.patch("/api/profile", headers=auth, json={"allergens": ["peanut"]})
            if mutation == "profile"
            else api.patch(
                f"/api/addresses/{address}", headers=auth, json={"details": "New destination"}
            )
        )
    mutation_task = asyncio.create_task(edit)
    try:
        await asyncio.wait_for(acquired.wait(), timeout=5)
        checkout_task = asyncio.create_task(place(api, auth, quote))
        await asyncio.sleep(0.03)
        assert not checkout_task.done()
    finally:
        release.set()
    written, rejected = await asyncio.gather(mutation_task, checkout_task)
    assert written.status_code == 200
    assert rejected.json()["error"]["code"] == "confirmation_stale"
    assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0
    assert len((await api.get("/api/cart", headers=auth)).json()["items"]) == 1


async def test_duplicate_checkout_and_foreign_order_access(commerce: tuple) -> None:
    api, _ = commerce
    owner = await identity(api)
    stranger = await identity(api)
    await add(api, owner)
    quote = await preview(api, owner)
    await add(api, stranger)
    assert (await place(api, stranger, quote)).status_code == 404
    results = await asyncio.gather(place(api, owner, quote), place(api, owner, quote))
    assert sorted(result.status_code for result in results) == [201, 409]
    order = next(result.json()["id"] for result in results if result.status_code == 201)
    assert (await api.get(f"/api/orders/{order}", headers=stranger)).status_code == 404
    assert (await api.post(f"/api/orders/{order}/cancel", headers=stranger)).status_code == 404
    assert (await api.get("/api/orders", headers=owner)).json()["total"] == 1
    assert (await api.get("/api/orders", headers=stranger)).json()["total"] == 0


async def test_transition_wins_cancellation_race_once_preparation_is_due(
    commerce: tuple, identity_db: AsyncEngine
) -> None:
    api, clock = commerce
    auth = await identity(api)
    await add(api, auth)
    order = (await place(api, auth, await preview(api, auth))).json()["id"]
    clock.advance(45)
    maker = async_sessionmaker(identity_db, expire_on_commit=False)
    async with maker() as db:
        _, cancellation = await asyncio.gather(
            advance_due_orders(db, clock.now()),
            api.post(f"/api/orders/{order}/cancel", headers=auth),
        )
    assert cancellation.status_code == 409
    tracking = (await api.get(f"/api/orders/{order}/track", headers=auth)).json()
    assert UUID(tracking["order_id"]) == UUID(order)
    assert [event["status"] for event in tracking["events"]] == ["PLACED", "ACCEPTED", "PREPARING"]
