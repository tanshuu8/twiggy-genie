import os
from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from redis.exceptions import ConnectionError
from sqlalchemy import delete, update
from sqlalchemy.exc import StatementError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.config import Settings
from app.models.catalog import Dish
from app.models.embeddings import DishEmbedding
from app.recommendations.collaborative import associations
from app.search.cache import SearchCache
from app.search.elasticsearch import dish_alias, elastic_client, restaurant_alias
from app.search.hybrid_search import SearchRuntime
from app.search.indexing import rebuild_indexes
from app.search.projections import content_hash, passage
from app.search.vector_search import vector_ids
from app.services.order_simulator import advance_due_orders
from scripts.seed_catalog import prepare, seed
from tests.integration.test_commerce import (
    Timeline,
    add,
    browser,
    dish,
    identity,
    place,
    preview,
    venue,
)
from tests.integration.test_commerce import commerce_app as commerce_app

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def search_app(
    commerce_app: tuple[FastAPI, Timeline],
    identity_db: AsyncEngine,
) -> AsyncIterator[tuple[FastAPI, httpx.AsyncClient, Timeline]]:
    app, timeline = commerce_app
    async with async_sessionmaker(identity_db)() as db:
        await seed(
            db,
            prepare(
                [venue("R980"), venue("R981", open_flag=False)],
                [
                    dish("D9801", "R980", name="Paneer Tikka Salad", price=100),
                    dish("D9802", "R980", name="Paneer Butter Masala", price=90),
                    dish("D9803", "R980", name="Peanut Chikki", price=80, allergens=["peanut"]),
                    dish(
                        "D9804",
                        "R980",
                        name="Chicken Kathi Roll",
                        price=100,
                        veg_type="nonveg",
                        jain_friendly=False,
                    ),
                    dish("D9805", "R980", name="Rava Upma", price=70),
                    dish("D9811", "R981", name="Paneer Tikka Salad", price=40),
                ],
            ),
        )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as api:
        yield app, api, timeline


async def test_fallback_name_typo_exact_and_safety(search_app: tuple) -> None:
    _, api, _ = search_app
    auth = await identity(api, budget=120, allergens=["groundnut"])
    result = (
        await api.get("/api/search", headers=auth, params={"q": "panner", "page_size": 50})
    ).json()
    assert result["retrieval_mode"] == "postgres"
    assert {item["id"] for item in result["items"]} == {"D9801", "D9802"}
    exact = (await api.get("/api/search", headers=auth, params={"q": "Paneer Tikka Salad"})).json()
    assert exact["items"][0]["id"] == "D9801"
    assert (await api.get("/api/search/suggestions", headers=auth, params={"q": "pan"})).json()[
        "total"
    ] == 2
    for query in ("peanut", "chicken", "neveravailablefood"):
        assert (await api.get("/api/search", headers=auth, params={"q": query})).json()[
            "items"
        ] == []
    unknown = await identity(api, allergens=["sesame"])
    assert (await api.get("/api/search", headers=unknown, params={"q": "paneer"})).json()[
        "total"
    ] == 0


class FailedRedis:
    async def get(self, key: str):
        raise ConnectionError("fixture unavailable")

    async def set(self, *args, **kwargs):
        raise ConnectionError("fixture unavailable")


class FailedElastic:
    async def search(self, **kwargs):
        raise OSError("fixture unavailable")


class FailedEmbedding:
    model = "fixture"
    revision = "fixture"

    async def encode(self, values, *, query):
        raise RuntimeError("fixture unavailable")


class FixtureEmbedding:
    def __init__(self, settings: Settings) -> None:
        self.model = settings.embedding_model
        self.revision = settings.embedding_revision

    async def encode(self, values, *, query):
        # Explicit synthetic fixture for vector integration, never used in measured relevance.
        return [[1.0] + [0.0] * 383 for _ in values]


async def test_complete_dependency_failure_uses_safe_fallback(search_app: tuple) -> None:
    app, api, _ = search_app
    settings = app.state.settings
    app.state.search = SearchRuntime(
        settings, FailedElastic(), SearchCache(FailedRedis(), 30, 0.1), FailedEmbedding()
    )
    auth = await identity(api, budget=120, allergens=["peanut"])
    result = (await api.get("/api/search", headers=auth, params={"q": "paneer"})).json()
    assert result["retrieval_mode"] == "postgres"
    assert {row["id"] for row in result["items"]} == {"D9801", "D9802"}


async def test_exact_pgvector_retrieval_version_and_stale_hash(
    search_app: tuple,
    identity_db: AsyncEngine,
) -> None:
    # Synthetic numerical fixtures exercise database geometry only, never reported relevance.
    app, api, _ = search_app
    settings = app.state.settings
    maker = async_sessionmaker(identity_db, expire_on_commit=False)
    vector = [1.0] + [0.0] * 383
    similar = [0.99, 0.1] + [0.0] * 382
    digest = content_hash(passage("Paneer Tikka Salad", "Chinese", "veg", True, 2))
    digest2 = content_hash(passage("Paneer Butter Masala", "Chinese", "veg", True, 2))
    async with maker.begin() as db:
        db.add_all(
            [
                DishEmbedding(
                    dish_id="D9801",
                    model=settings.embedding_model,
                    revision=settings.embedding_revision,
                    source_hash=digest,
                    embedding=vector,
                ),
                DishEmbedding(
                    dish_id="D9802",
                    model=settings.embedding_model,
                    revision=settings.embedding_revision,
                    source_hash=digest2,
                    embedding=similar,
                ),
                DishEmbedding(
                    dish_id="D9803",
                    model=settings.embedding_model,
                    revision="old",
                    source_hash=digest,
                    embedding=vector,
                ),
            ]
        )
    async with maker() as db:
        ids = await vector_ids(
            db,
            settings.embedding_model,
            settings.embedding_revision,
            vector,
            {"D9801": digest, "D9802": digest2, "D9803": digest},
            10,
            0.5,
        )
        assert ids == ["D9801", "D9802"]
        stale = await vector_ids(
            db,
            settings.embedding_model,
            settings.embedding_revision,
            vector,
            {"D9801": "0" * 64, "D9802": digest2},
            10,
            0.5,
        )
        assert stale == ["D9802"]
        with pytest.raises((StatementError, ValueError)):
            async with db.begin_nested():
                db.add(
                    DishEmbedding(
                        dish_id="D9803",
                        model="fixture",
                        revision="fixture",
                        source_hash=digest,
                        embedding=[1.0],
                    )
                )
                await db.flush()
    auth = await identity(api, budget=200, allergens=["peanut"])
    app.state.search = SearchRuntime(
        settings, FailedElastic(), SearchCache(None, 30, 1), FixtureEmbedding(settings)
    )
    found = (
        await api.get(
            "/api/search", headers=auth, params={"q": "related food", "search_mode": "hybrid"}
        )
    ).json()
    assert found["retrieval_mode"] == "semantic"
    assert {row["id"] for row in found["items"]} == {"D9801", "D9802"}
    response = await api.get("/api/recommendations/similar/D9801", headers=auth)
    assert response.status_code == 200
    assert response.json()["items"][0]["dish"]["id"] == "D9802"
    async with maker.begin() as db:
        await db.execute(update(Dish).where(Dish.id == "D9802").values(is_available=False))
    response = await api.get("/api/recommendations/similar/D9801", headers=auth)
    assert "D9802" not in {item["dish"]["id"] for item in response.json()["items"]}
    async with maker.begin() as db:
        await db.execute(update(Dish).where(Dish.id == "D9802").values(is_available=True))


async def test_contextual_cart_cold_start_and_budget(search_app: tuple) -> None:
    _, api, clock = search_app
    clock.instant = clock.instant.replace(hour=10)
    auth = await identity(api, budget=180, allergens=["peanut"])
    recommendations = (await api.get("/api/recommendations", headers=auth)).json()
    assert recommendations["period"] == "breakfast"
    assert recommendations["items"][0]["dish"]["id"] == "D9805"
    assert not recommendations["collaborative_available"]
    await add(api, auth, dish_id="D9801")
    cart = (await api.get("/api/recommendations/cart", headers=auth)).json()
    assert [entry["dish"]["id"] for entry in cart["items"]] == ["D9805"]
    assert cart["items"][0]["kind"] == "cart_addition"
    assert all("Frequently paired" not in " ".join(entry["reasons"]) for entry in cart["items"])


async def test_completed_history_is_private_and_cancelled_orders_excluded(
    search_app: tuple,
    identity_db: AsyncEngine,
) -> None:
    _, api, clock = search_app
    owner = await identity(api, budget=400)
    other = await identity(api)
    await add(api, owner, dish_id="D9801")
    order = (await place(api, owner, await preview(api, owner))).json()
    clock.advance(150)
    async with async_sessionmaker(identity_db, expire_on_commit=False)() as db:
        await advance_due_orders(db, clock.now())
    await add(api, owner, dish_id="D9802")
    cancelled = (await place(api, owner, await preview(api, owner))).json()
    assert (
        await api.post(f"/api/orders/{cancelled['id']}/cancel", headers=owner)
    ).status_code == 200
    usual = (await api.get("/api/recommendations/usual", headers=owner)).json()
    assert usual["completed_orders"] == 1 and usual["most_recent_order_id"] == order["id"]
    assert [entry["dish"]["id"] for entry in usual["suggestions"]] == ["D9801"]
    foreign = (await api.get("/api/recommendations/usual", headers=other)).json()
    assert foreign["completed_orders"] == 0 and foreign["most_recent_order_id"] is None


async def test_collaborative_support_requires_multiple_customers(
    search_app: tuple,
    identity_db: AsyncEngine,
) -> None:
    _, api, clock = search_app
    maker = async_sessionmaker(identity_db, expire_on_commit=False)
    for index in range(4):
        auth, _ = await browser(api)
        await add(api, auth, dish_id="D9801" if index < 3 else "D9805")
        if index < 3:
            await add(api, auth, dish_id="D9802")
        assert (await place(api, auth, await preview(api, auth))).status_code == 201
        clock.advance(150)
        async with maker() as db:
            await advance_due_orders(db, clock.now())
            pairs = await associations(db, {"D9801"}, {"D9802", "D9805"}, 3, 3)
            if index < 2:
                assert not pairs
    assert pairs["D9802"].support >= 3 and pairs["D9802"].lift > 1
    assert "D9805" not in pairs


async def test_actual_elasticsearch_index_rebuild_is_idempotent(
    search_app: tuple,
    identity_db: AsyncEngine,
) -> None:
    url = os.environ.get("TWIGGY_TEST_ELASTICSEARCH_URL")
    if not url:
        pytest.skip("Local Elasticsearch integration is optional")
    settings = Settings(
        _env_file=None, elasticsearch_url=url, search_index_prefix="twiggy-test-" + uuid4().hex[:12]
    )
    client = elastic_client(settings)
    assert client is not None
    maker = async_sessionmaker(identity_db)
    try:
        async with maker() as db:
            first = await rebuild_indexes(db, client.options(request_timeout=30), settings)
            second = await rebuild_indexes(db, client.options(request_timeout=30), settings)
        assert first["dishes"] == second["dishes"] and second["unchanged"]
        async with maker.begin() as db:
            await db.execute(update(Dish).where(Dish.id == "D9801").values(price_paise=10100))
            await db.execute(delete(Dish).where(Dish.id == "D9804"))
        async with maker() as db:
            assert not (await rebuild_indexes(db, client.options(request_timeout=30), settings))[
                "unchanged"
            ]
        assert (await client.get(index=dish_alias(settings), id="D9801"))["_source"][
            "price_paise"
        ] == 10100
        assert not await client.exists(index=dish_alias(settings), id="D9804")
    finally:
        # Delete only indices explicitly generated for this isolated unique test prefix.
        for alias in (dish_alias(settings), restaurant_alias(settings)):
            indices = await client.indices.get(index=alias + "-v*", allow_no_indices=True)
            if indices:
                await client.indices.delete(index=list(indices.body))
        await client.close()
