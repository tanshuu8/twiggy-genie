import pytest

from tests.integration.test_commerce import add, browser, identity, place, preview

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("limit", "comparison", "allowed"),
    [
        (50_001, "under", True),
        (50_000, "up_to", True),
        (50_000, "under", False),
        (49_999, "up_to", False),
    ],
)
async def test_order_and_discovery_budget_boundaries(
    commerce: tuple, limit: int, comparison: str, allowed: bool
) -> None:
    api, _ = commerce
    auth = await identity(api)
    result = await api.get(
        "/api/restaurants/R961/menu",
        headers=auth,
        params={"max_price_paise": limit, "price_comparison": comparison},
    )
    assert ("D9611" in {item["id"] for item in result.json()["items"]}) is allowed
    result = await api.post(
        "/api/cart/items",
        headers=auth,
        json={
            "dish_id": "D9611",
            "constraints": {"order_budget": {"limit_paise": limit, "comparison": comparison}},
        },
    )
    if allowed:
        order = await place(api, auth, await preview(api, auth))
        assert order.status_code == 201
        assert order.json()["pricing"]["total_paise"] == 50_000
        assert order.json()["budget"]["comparison"] == comparison
    else:
        details = result.json()["error"]["details"]
        assert details["excess_paise"] == 1 and details["current_total_paise"] == 50_000
        assert details["limit_paise"] == limit and details["comparison"] == comparison
        assert (await api.get("/api/cart", headers=auth)).json()["items"] == []


@pytest.mark.parametrize("edit", ["quantity", "replace", "temporary_override"])
async def test_over_budget_edits_are_atomic(commerce: tuple, edit: str) -> None:
    api, _ = commerce
    auth = await identity(api)
    cart = await add(api, auth, quantity=2, dish_id="D9612")
    response = await api.patch(
        "/api/cart/constraints",
        headers=auth,
        json={"constraints": {"order_budget": {"limit_paise": 60_000}}},
    )
    cart = response.json()
    path = f"/api/cart/items/{cart['items'][0]['id']}"
    if edit == "replace":
        response = await api.post(path + "/replace", headers=auth, json={"dish_id": "D9611"})
    else:
        payload = {"quantity": 3}
        if edit == "temporary_override":
            payload["constraints"] = {"order_budget": {"limit_paise": 400_000}}
        response = await api.patch(path, headers=auth, json=payload)
    error = response.json()["error"]
    assert error["code"] == "budget_exceeded" and error["details"]["limit_paise"] == 60_000
    assert (await api.get("/api/cart", headers=auth)).json() == cart


async def test_item_limit_applies_per_unit_and_profile_caps_the_order(commerce: tuple) -> None:
    api, _ = commerce
    auth = await identity(api, budget=1200)
    result = await api.post(
        "/api/cart/items",
        headers=auth,
        json={
            "dish_id": "D9611",
            "quantity": 2,
            "constraints": {"item_budget": {"limit_paise": 50_000}},
        },
    )
    assert result.status_code == 201 and result.json()["pricing"]["total_paise"] == 100_000
    rejected = await api.patch(
        f"/api/cart/items/{result.json()['items'][0]['id']}", headers=auth, json={"quantity": 3}
    )
    assert rejected.json()["error"]["details"]["scope"] == "order"


async def test_item_limit_blocks_costly_replacement_without_changing_existing_line(
    commerce: tuple,
) -> None:
    api, _ = commerce
    auth = await identity(api)
    created = await api.post(
        "/api/cart/items",
        headers=auth,
        json={"dish_id": "D9612", "constraints": {"item_budget": {"limit_paise": 30_000}}},
    )
    cart = created.json()
    rejected = await api.post(
        f"/api/cart/items/{cart['items'][0]['id']}/replace",
        headers=auth,
        json={"dish_id": "D9611"},
    )
    assert rejected.json()["error"]["details"]["scope"] == "item"
    assert (await api.get("/api/cart", headers=auth)).json() == cart


async def test_bearer_and_arbitrary_flags_cannot_approve_budget(commerce: tuple) -> None:
    api, _ = commerce
    auth = await identity(api, budget=400)
    body = {
        "cart_version": 0,
        "expected_total_paise": 0,
        "approved_limit": {"limit_paise": 80_000},
    }
    assert (await api.post("/api/cart/approve-budget", headers=auth, json=body)).status_code == 401
    assert (
        await api.post(
            "/api/cart/items", headers=auth, json={"dish_id": "D9611", "approve_budget": True}
        )
    ).status_code == 422
    result = await api.post(
        "/api/cart/items",
        headers=auth,
        json={"dish_id": "D9611", "constraints": {"order_budget": {"limit_paise": 80_000}}},
    )
    assert result.json()["error"]["details"]["limit_paise"] == 40_000
    assert (await api.get("/api/cart", headers=auth)).json()["items"] == []


async def test_browser_revision_preserves_profile_and_expires_with_cart(commerce: tuple) -> None:
    api, _ = commerce
    headers, _ = await browser(api, budget=600)
    cart = await add(api, headers)
    old_quote = await preview(api, headers)
    body = {
        "cart_version": cart["version"],
        "expected_total_paise": cart["pricing"]["total_paise"],
        "approved_limit": {"limit_paise": 105_000},
    }
    assert (await api.post("/api/cart/approve-budget", json=body)).status_code == 403
    stale = await api.post(
        "/api/cart/approve-budget", headers=headers, json={**body, "expected_total_paise": 0}
    )
    assert stale.json()["error"]["code"] == "cart_changed"
    revision = await api.post("/api/cart/approve-budget", headers=headers, json=body)
    assert revision.status_code == 200 and revision.json()["budget"]["budget_paise"] == 105_000
    assert (await place(api, headers, old_quote)).json()["error"]["code"] == "confirmation_stale"
    assert (
        await api.patch(
            f"/api/cart/items/{cart['items'][0]['id']}", headers=headers, json={"quantity": 2}
        )
    ).status_code == 200
    assert (await place(api, headers, await preview(api, headers))).status_code == 201
    balance = await api.get("/api/cart", headers=headers)
    assert balance.json()["items"] == [] and balance.json()["budget"]["budget_paise"] == 60_000
    assert float((await api.get("/api/profile")).json()["budget"]) == 600


async def test_profile_budget_change_revokes_approved_revision(commerce: tuple) -> None:
    api, _ = commerce
    headers, _ = await browser(api, budget=600)
    cart = await add(api, headers)
    assert (
        await api.post(
            "/api/cart/approve-budget",
            headers=headers,
            json={
                "cart_version": cart["version"],
                "expected_total_paise": 50_000,
                "approved_limit": {"limit_paise": 110_000},
            },
        )
    ).status_code == 200
    await api.patch("/api/profile", headers=headers, json={"budget": 700})
    await api.patch("/api/profile", headers=headers, json={"budget": 600})
    denied = await api.patch(
        f"/api/cart/items/{cart['items'][0]['id']}", headers=headers, json={"quantity": 2}
    )
    assert denied.json()["error"]["details"]["limit_paise"] == 60_000
