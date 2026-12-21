import pytest
from sqlalchemy import Boolean, String, insert, literal, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker
from sqlalchemy.orm import aliased

from app.core.identity import Diet
from app.guardrails.policy_engine import diet_eligibility
from app.models.catalog import Dish, DishAllergen
from app.models.identity import Allergen
from tests.integration.test_commerce import add, identity, preview

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("diet", "dish_id", "constraints", "allowed"),
    [
        ("veg", "D9617", {}, False),
        ("veg", "D9613", {}, False),
        ("jain", "D9616", {}, False),
        ("jain", "D9611", {}, True),
        ("eggetarian", "D9613", {}, True),
        ("eggetarian", "D9617", {}, False),
        ("nonveg", "D9613", {"diet": "veg"}, False),
        ("veg", "D9617", {"diet": "nonveg"}, False),
        ("nonveg", "D9617", {}, True),
    ],
)
async def test_diet_is_intersection_for_discovery_and_cart(
    commerce: tuple, diet: str, dish_id: str, constraints: dict, allowed: bool
) -> None:
    api, _ = commerce
    auth = await identity(api, diet=diet)
    before = (await api.get("/api/cart", headers=auth)).json()
    menu = await api.get("/api/restaurants/R961/menu", headers=auth, params=constraints)
    assert (dish_id in {row["id"] for row in menu.json()["items"]}) is allowed
    result = await api.post(
        "/api/cart/items", headers=auth, json={"dish_id": dish_id, "constraints": constraints}
    )
    if allowed:
        assert result.status_code == 201
        assert result.json()["items"][0]["dish_id"] == dish_id
    else:
        assert result.json()["error"]["code"] == "diet_violation"
        assert (await api.get("/api/cart", headers=auth)).json() == before


@pytest.mark.parametrize(
    ("saved", "extra", "dish_id", "error"),
    [
        (["peanut"], [], "D9614", "allergen_conflict"),
        (["  PeAnUtS\t"], [], "D9614", "allergen_conflict"),
        ([" groundnuts "], [], "D9614", "allergen_conflict"),
        (["moongphali"], [], "D9614", "allergen_conflict"),
        (["egg"], [" Milk "], "D9618", "allergen_conflict"),
        ([], [" EGGS "], "D9613", "allergen_conflict"),
        (["sesame seed"], [], "D9611", "allergen_information_unknown"),
        (["peanut"], [], "D9615", "allergen_information_unknown"),
        (["tree nuts"], [], "D9614", None),
        (["dairy"], [], "D9611", None),
        ([], [], "D9615", None),
    ],
)
async def test_allergen_declarations_and_aliases(
    commerce: tuple, saved: list[str], extra: list[str], dish_id: str, error: str | None
) -> None:
    api, _ = commerce
    auth = await identity(api, diet="eggetarian", allergens=saved)
    menu = await api.get(
        "/api/restaurants/R961/menu",
        headers=auth,
        params={"exclude_allergens": ",".join(extra)} if extra else {},
    )
    assert (dish_id in {dish["id"] for dish in menu.json()["items"]}) is (error is None)
    result = await api.post(
        "/api/cart/items",
        headers=auth,
        json={"dish_id": dish_id, "constraints": {"exclude_allergens": extra}},
    )
    if error:
        assert result.json()["error"]["code"] == error
        assert result.json()["error"]["required_action"] == "select_alternative"
        assert (await api.get("/api/cart", headers=auth)).json()["items"] == []
    else:
        assert result.status_code == 201


@pytest.mark.parametrize("metadata", [None, "contradictory", "invalid"])
async def test_invalid_diet_metadata_is_excluded_before_response(
    identity_db: AsyncEngine, metadata: str | None
) -> None:
    # Use an expression backed by PostgreSQL to exercise values the normal importer rejects.
    values = select(
        literal("D9000", String).label("id"),
        literal("egg" if metadata == "contradictory" else metadata, String).label("veg_type"),
        literal(metadata == "contradictory", Boolean).label("jain_friendly"),
        literal(False, Boolean).label("allergen_metadata_known"),
    ).subquery()
    projected = aliased(Dish, values, adapt_on_names=True)
    async with async_sessionmaker(identity_db)() as db:
        assert await db.scalar(select(diet_eligibility(Diet.NONVEG, projected))) is False


async def test_unknown_catalogue_tag_fails_closed(
    commerce: tuple, identity_db: AsyncEngine
) -> None:
    api, _ = commerce
    async with async_sessionmaker(identity_db).begin() as db:
        tag_id = await db.scalar(
            insert(Allergen).values(name="unclassified synthetic tag").returning(Allergen.id)
        )
        await db.execute(insert(DishAllergen).values(dish_id="D9612", allergen_id=tag_id))
    auth = await identity(api, allergens=["peanut"])
    result = await api.post("/api/cart/items", headers=auth, json={"dish_id": "D9612"})
    assert result.json()["error"]["code"] == "allergen_information_unknown"
    assert (await api.get("/api/cart", headers=auth)).json()["items"] == []


async def test_conflict_in_another_line_blocks_entire_edit(commerce: tuple) -> None:
    api, _ = commerce
    auth = await identity(api)
    await add(api, auth, dish_id="D9614")
    cart = await add(api, auth)
    safe = next(item for item in cart["items"] if item["dish_id"] == "D9611")
    result = await api.patch(
        f"/api/cart/items/{safe['id']}",
        headers=auth,
        json={"quantity": 2, "constraints": {"exclude_allergens": ["peanut"]}},
    )
    assert result.json()["error"]["code"] == "allergen_conflict"
    assert (await api.get("/api/cart", headers=auth)).json() == cart


async def test_unavailable_dish_after_cart_add_blocks_preview(
    commerce: tuple, identity_db: AsyncEngine
) -> None:
    api, _ = commerce
    auth = await identity(api)
    cart = await add(api, auth, dish_id="D9612")
    async with async_sessionmaker(identity_db).begin() as db:
        await db.execute(update(Dish).where(Dish.id == "D9612").values(is_available=False))
    try:
        response = await api.post("/api/orders/preview", headers=auth)
        assert response.json()["error"]["code"] == "dish_unavailable"
        assert (await api.get("/api/cart", headers=auth)).json() == cart
        assert (await api.get("/api/dishes/D9612", headers=auth)).status_code == 404
    finally:
        async with async_sessionmaker(identity_db).begin() as db:
            await db.execute(update(Dish).where(Dish.id == "D9612").values(is_available=True))


async def test_temporary_diet_and_allergens_cannot_be_removed_on_preview(commerce: tuple) -> None:
    api, _ = commerce
    auth = await identity(api, diet="nonveg")
    await add(api, auth)
    response = await api.patch(
        "/api/cart/constraints",
        headers=auth,
        json={"constraints": {"diet": "veg", "exclude_allergens": ["groundnut"]}},
    )
    assert response.status_code == 200
    quote = await preview(api, auth)
    assert quote["constraints"]["diet"] == "veg"
    assert quote["constraints"]["exclude_allergens"] == ["peanut"]
    denied = await api.post(
        "/api/cart/items",
        headers=auth,
        json={"dish_id": "D9617", "constraints": {"diet": "nonveg", "exclude_allergens": []}},
    )
    assert denied.json()["error"]["code"] == "diet_violation"
