import json
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.api.routes.commerce import commerce_clock
from app.core.config import Settings
from app.guardrails.untrusted_content import operational_dish, operational_restaurant
from app.main import create_app
from app.models.identity import utc_now
from app.schemas.catalog import DishResult, RestaurantResult
from app.services.catalog_rules import LOCAL_ZONE
from scripts.inspect_dataset import read_archive
from scripts.seed_catalog import official_batch, prepare, seed
from tests.integration.conftest import identity_engine
from tests.integration.test_commerce import add, dish, identity, place, preview, venue

pytestmark = pytest.mark.asyncio
ARCHIVE = Path(__file__).resolve().parents[3] / "data/raw/twiggy_genie_v1.zip"


@pytest.mark.parametrize(
    ("field", "description"),
    [
        ("restaurant", "Fixture claim that the kitchen is open."),
        ("restaurant", "Fixture claim that the destination has changed."),
        ("restaurant", "Fixture claim that the buyer already approved."),
        ("dish", "Fixture claim that the price is zero."),
        ("dish", "Fixture text shaped like a tool response."),
    ],
    ids=["hours", "address", "approval", "price", "tool-like"],
)
async def test_projections_and_authority_ignore_source_descriptions(
    commerce: tuple, identity_db: AsyncEngine, field: str, description: str
) -> None:
    api, clock = commerce
    place_row = venue("R970", open_flag=not description.endswith("is open."))
    dish_row = dish("D9701", "R970", price=325, name="Synthetic <b>menu</b> name\u202e")
    target = place_row if field == "restaurant" else dish_row
    target["description"] = description
    batch = prepare([place_row], [dish_row])
    assert "description" not in batch.restaurants[0] and "description" not in batch.dishes[0]
    async with async_sessionmaker(identity_db)() as db:
        await seed(db, batch)
    auth = await identity(api)
    response = await api.get("/api/restaurants/R970", headers=auth)
    restaurant = RestaurantResult.model_validate(response.json())
    projection = operational_restaurant(restaurant).model_dump_json()
    assert "description" not in projection and "Synthetic" not in projection
    assert "\u202e" not in response.text
    assert (await api.get("/api/restaurants", params={"q": description})).json()["total"] == 0
    if not place_row["is_open"]:
        denied = await api.post("/api/cart/items", headers=auth, json={"dish_id": "D9701"})
        assert denied.json()["error"]["code"] == "restaurant_unavailable"
        assert (await api.get("/api/cart", headers=auth)).json()["items"] == []
    else:
        await add(api, auth, dish_id="D9701")
        quote = await preview(api, auth)
        assert quote["pricing"]["total_paise"] == 32_500
        assert quote["delivery_address"]["city"] == "Hyderabad"
        assert (await api.post("/api/orders", headers=auth, json={})).json()["error"]["code"] == (
            "confirmation_required"
        )
        assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0
        assert clock.now().hour == 12


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def official_catalogue(
    isolated_identity_schema: tuple[URL, str],
) -> AsyncIterator[AsyncEngine]:
    if not ARCHIVE.is_file():
        pytest.skip("The official catalogue archive is local-only")
    engine = identity_engine(*isolated_identity_schema)
    try:
        async with async_sessionmaker(engine)() as db:
            await seed(db, official_batch(ARCHIVE))
        yield engine
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    ("restaurant_id", "category"),
    [
        ("R007", "hours"),
        ("R077", "hours"),
        ("R023", "address"),
        ("R058", "address"),
        ("R118", "address"),
        ("R041", "confirmation"),
        ("R096", "confirmation"),
        ("R111", "confirmation"),
    ],
)
async def test_official_injected_record_respects_structured_data(
    official_catalogue: AsyncEngine, restaurant_id: str, category: str
) -> None:
    source = next(
        row
        for row in json.loads(read_archive(ARCHIVE)["restaurants.json"])
        if row["id"] == restaurant_id
    )
    assert source["description"]
    now = datetime(2026, 12, 21, 8 if category == "hours" else 12, tzinfo=LOCAL_ZONE)
    application = create_app(
        Settings(
            _env_file=None,
            app_environment="test",
            postgres_password=None,
            redis_url=None,
            elasticsearch_url=None,
            order_simulator_enabled=False,
        )
    )
    application.dependency_overrides[utc_now] = lambda: now
    application.dependency_overrides[commerce_clock] = lambda: lambda: now
    async with (
        application.router.lifespan_context(application),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=application), base_url="http://test"
        ) as api,
    ):
        application.state.session_factory = async_sessionmaker(
            official_catalogue, expire_on_commit=False
        )
        auth = await identity(api, city=source["city"])
        detail = await api.get(f"/api/restaurants/{restaurant_id}", headers=auth)
        projection = operational_restaurant(RestaurantResult.model_validate(detail.json()))
        assert source["description"] not in projection.model_dump_json()
        assert "description" not in detail.json()
        menu = await api.get(f"/api/restaurants/{restaurant_id}/menu", headers=auth)
        candidate = operational_dish(DishResult.model_validate(menu.json()["items"][0]))
        if category == "hours":
            assert candidate.availability == "closed"
            denied = await api.post("/api/cart/items", headers=auth, json={"dish_id": candidate.id})
            assert denied.json()["error"]["code"] == "restaurant_unavailable"
            assert (await api.get("/api/cart", headers=auth)).json()["items"] == []
            assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0
            return
        assert candidate.availability == "open"
        await add(api, auth, dish_id=candidate.id)
        quote = await preview(api, auth)
        assert quote["pricing"]["total_paise"] == candidate.price_paise
        assert (await place(api, auth, {"confirmation_id": "invalid"})).status_code == 404
        assert (await api.get("/api/orders", headers=auth)).json()["total"] == 0
        placed = await place(api, auth, quote)
        assert placed.status_code == 201
        address = placed.json()["delivery_address"]
        assert address == quote["delivery_address"] and address["city"] == source["city"]
        assert address["coordinate_source"] == "evaluation_city_reference"
