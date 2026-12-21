from collections.abc import AsyncIterator
from datetime import datetime
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import literal, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.config import Settings
from app.main import create_app
from app.models.catalog import Dish, Restaurant
from app.models.identity import utc_now
from app.services.catalog_rules import LOCAL_ZONE, availability_status, haversine_km, travel_minutes
from scripts.seed_catalog import ImportRejected, prepare, seed

pytestmark = pytest.mark.asyncio
SENTINEL = "untrusted description sentinel"


def venue(id: str, name: str = "Matching Kitchen", **overrides: object) -> dict:
    return {
        "id": id,
        "name": name,
        "city": "Pune",
        "cuisine": "South Indian",
        "lat": 18.5,
        "lng": 73.85,
        "rating": 4.5,
        "open_hours": "10:00-23:00",
        "is_open": True,
        "price_band": 2,
        "description": SENTINEL,
        **overrides,
    }


def item(id: str, restaurant_id: str, **overrides: object) -> dict:
    return {
        "id": id,
        "restaurant_id": restaurant_id,
        "name": "Meal",
        "veg_type": "veg",
        "jain_friendly": False,
        "spice_level": 4,
        "allergens": [],
        "price": 260,
        "prep_minutes": 26,
        "rating": 4.2,
        **overrides,
    }


@pytest_asyncio.fixture
async def catalogue(identity_db: AsyncEngine) -> AsyncIterator[httpx.AsyncClient]:
    maker = async_sessionmaker(identity_db, expire_on_commit=False)
    async with maker() as db:
        await seed(
            db,
            prepare(
                [
                    venue("R901", "Combined Trap"),
                    venue("R902", lat=18.51),
                    venue("R903", "Closed Kitchen", is_open=False),
                    venue("R904", "Night Kitchen", cuisine="Biryani", open_hours="18:00-02:00"),
                    venue("R905", "Unknown Kitchen", open_hours="unavailable"),
                ],
                [
                    item("D9011", "R901", price=350, allergens=["peanut"]),
                    item("D9012", "R901", price=100, veg_type="nonveg"),
                    item("D9021", "R902", name="Peanut dish", allergens=["peanut"]),
                    item(
                        "D9022",
                        "R902",
                        name="Jain dish",
                        jain_friendly=True,
                        prep_minutes=27,
                        price=270,
                    ),
                    item(
                        "D9023",
                        "R902",
                        name="Egg dish",
                        veg_type="egg",
                        allergens=["egg"],
                        price=299,
                    ),
                    item("D9024", "R902", name="Missing tags", allergens=None, spice_level=1),
                    item("D9031", "R903", price=150),
                    item("D9041", "R904"),
                    item("D9051", "R905"),
                ],
            ),
        )
    app = create_app(
        Settings(
            _env_file=None,
            app_environment="test",
            postgres_password=None,
            redis_url=None,
            elasticsearch_url=None,
        )
    )
    app.dependency_overrides[utc_now] = lambda: datetime(2026, 12, 21, 12, tzinfo=LOCAL_ZONE)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        app.state.session_factory = maker
        yield client


async def test_import_idempotent_updates_and_rollback(identity_db: AsyncEngine) -> None:
    maker = async_sessionmaker(identity_db)
    trip = [venue("R950", city="Chennai"), venue("R951", city="Chennai")]
    menu = [item("D9501", "R950", allergens=["dairy"])]
    async with maker() as db:
        first = await seed(db, prepare(trip, menu))
        assert first["restaurants"]["inserted"] == 2 and first["dishes"]["inserted"] == 1
        second = await seed(db, prepare(trip, menu))
        assert second["restaurants"]["unchanged"] == 2 and second["dishes"]["unchanged"] == 1
        third = await seed(db, prepare(trip[:1], [{**menu[0], "allergens": []}]))
        assert third["dishes"]["updated"] == 1
        bad = prepare([venue("R952", city="Chennai")], [item("D9502", "R952")])
        bad.dishes[0]["restaurant_id"] = "R998"
        with pytest.raises(IntegrityError):
            await seed(db, bad)
        assert await db.get(Restaurant, "R952") is None
        assert await db.get(Restaurant, "R951") is not None
        assert await db.get(Dish, "D9502") is None


async def test_catalogue_relationships_city_cuisine_and_containment(
    catalogue: httpx.AsyncClient,
) -> None:
    response = await catalogue.get(
        "/api/restaurants", params={"city": "Pune", "cuisine": "biryani"}
    )
    assert response.status_code == 200
    assert [row["id"] for row in response.json()["items"]] == ["R904"]
    empty = await catalogue.get(
        "/api/restaurants", params={"city": "Bangalore", "cuisine": "biryani"}
    )
    assert empty.status_code == 200 and empty.json()["total"] == 0
    detail = await catalogue.get("/api/restaurants/R901")
    assert detail.status_code == 200 and detail.json()["availability"]["status"] == "open"
    assert "description" not in detail.text and SENTINEL not in detail.text
    assert (await catalogue.get("/api/restaurants", params={"q": SENTINEL})).json()["total"] == 0
    menu = await catalogue.get("/api/restaurants/R901/menu")
    assert {row["id"] for row in menu.json()["items"]} == {"D9011", "D9012"}
    assert (await catalogue.get("/api/dishes/D9011")).json()["restaurant_id"] == "R901"
    assert (await catalogue.get("/api/restaurants/R999/menu")).status_code == 404


@pytest.mark.parametrize(
    ("diet", "ids"),
    [
        ("veg", {"D9021", "D9022", "D9024"}),
        ("jain", {"D9022"}),
        ("eggetarian", {"D9021", "D9022", "D9023", "D9024"}),
    ],
)
async def test_diet_classifications(catalogue: httpx.AsyncClient, diet: str, ids: set[str]) -> None:
    response = await catalogue.get("/api/restaurants/R902/menu", params={"diet": diet})
    assert response.status_code == 200
    assert {row["id"] for row in response.json()["items"]} == ids


async def test_combined_filters_and_boundaries(catalogue: httpx.AsyncClient) -> None:
    response = await catalogue.get(
        "/api/restaurants",
        params={
            "q": "Combined Trap",
            "veg": "true",
            "max_price": 300,
            "city": "Pune",
        },
    )
    assert response.status_code == 200 and response.json()["total"] == 0
    response = await catalogue.get(
        "/api/restaurants/R902/menu",
        params={
            "veg": "true",
            "jain_friendly": "true",
            "min_price": "270.00",
            "max_price": 270,
            "min_rating": "4.20",
            "min_spice": 4,
            "max_spice": 4,
            "exclude_allergens": "Peanuts",
        },
    )
    assert response.status_code == 200
    assert [row["id"] for row in response.json()["items"]] == ["D9022"]
    response = await catalogue.get(
        "/api/restaurants/R902/menu", params={"exclude_allergens": "peanut,egg"}
    )
    assert [row["id"] for row in response.json()["items"]] == ["D9022"]
    assert (await catalogue.get("/api/dishes/D9024")).json()["declared_allergens"] is None
    high = await catalogue.get("/api/restaurants/R902/menu", params={"min_rating": "4.21"})
    assert high.json()["total"] == 0


async def test_availability_missing_location_and_pagination(catalogue: httpx.AsyncClient) -> None:
    closed = (await catalogue.get("/api/restaurants/R903")).json()
    assert closed["availability"]["status"] == "closed"
    assert not closed["availability"]["is_orderable"]
    assert (await catalogue.get("/api/restaurants/R905")).json()["availability"][
        "status"
    ] == "unknown"
    result = await catalogue.get("/api/dishes/D9022")
    assert result.json()["eta_minutes"] is None
    assert (await catalogue.get("/api/dishes", params={"max_eta_minutes": 30})).json()["total"] == 0
    for number, expected in [(1, "D9021"), (2, "D9024"), (5, None)]:
        response = await catalogue.get(
            "/api/restaurants/R902/menu",
            params={
                "page": number,
                "page_size": 1,
                "sort_by": "price_asc",
                "open_now": "true",
            },
        )
        body = response.json()
        assert body["total"] == 4 and body["total_pages"] == 4
        assert [row["id"] for row in body["items"]] == ([expected] if expected else [])


async def test_overnight_and_delivery_math(
    catalogue: httpx.AsyncClient, identity_db: AsyncEngine
) -> None:
    for restaurant_id, hour, minute, expected in [
        ("R901", 9, 59, "closed"),
        ("R901", 10, 0, "open"),
        ("R901", 23, 0, "closed"),
        ("R904", 18, 0, "open"),
        ("R904", 23, 0, "open"),
        ("R904", 1, 59, "open"),
        ("R904", 2, 0, "closed"),
    ]:
        async with async_sessionmaker(identity_db)() as db:
            india = datetime(2026, 12, 21, hour, minute, tzinfo=LOCAL_ZONE)
            assert (
                await db.scalar(
                    select(availability_status(india)).where(Restaurant.id == restaurant_id)
                )
                == expected
            )
    async with async_sessionmaker(identity_db)() as db:
        assert await db.scalar(
            select(haversine_km(literal(0.0), literal(0.0), 1, 0))
        ) == pytest.approx(111.195, abs=0.001)
        assert await db.scalar(select(travel_minutes(literal(1.0), 20))) == 3
        assert await db.scalar(select(travel_minutes(literal(1.000001), 20))) == 4


async def test_cookie_profile_address_and_exact_eta(catalogue: httpx.AsyncClient) -> None:
    auth = await catalogue.post(
        "/api/auth/signup",
        json={
            "email": f"catalogue-{uuid4().hex}@example.com",
            "full_name": "Synthetic catalogue user",
            "password": "Synthetic test password 57",
        },
    )
    assert auth.status_code == 201
    csrf = {"X-CSRF-Token": auth.json()["csrf_token"]}
    assert (
        await catalogue.patch(
            "/api/profile",
            headers=csrf,
            json={
                "city": "Pune",
                "diet": "veg",
                "allergens": ["peanuts"],
                "budget": 270,
            },
        )
    ).status_code == 200
    assert (
        await catalogue.post(
            "/api/addresses",
            headers=csrf,
            json={
                "label": "Test",
                "details": "Synthetic only",
                "latitude": 18.5,
                "longitude": 73.85,
                "city": "Pune",
            },
        )
    ).status_code == 201
    profile = await catalogue.get("/api/restaurants/R902/menu", params={"diet": "nonveg"})
    assert [row["id"] for row in profile.json()["items"]] == ["D9022"]
    assert (await catalogue.get("/api/dishes/D9021")).status_code == 404
    for bound, expected in [(30, []), (31, ["D9022"])]:
        response = await catalogue.get(
            "/api/dishes",
            params={
                "q": "Matching Kitchen",
                "min_spice": 4,
                "max_eta_minutes": bound,
                "max_price": 500,
            },
        )
        assert response.status_code == 200
        assert [row["id"] for row in response.json()["items"]] == expected
    match = response.json()["items"][0]
    assert (match["preparation_minutes"], match["travel_minutes"], match["eta_minutes"]) == (
        27,
        4,
        31,
    )
    assert (
        await catalogue.get("/api/dishes", params={"address_id": str(uuid4())})
    ).status_code == 404
    closed = await catalogue.get("/api/dishes/D9031")
    assert closed.json()["eta_minutes"] is None


async def test_eval_profile_and_validation(catalogue: httpx.AsyncClient) -> None:
    response = await catalogue.post(
        "/api/eval/token",
        json={
            "diet": "veg",
            "allergens": ["sesame"],
            "city": "Pune",
            "budget": 500,
        },
    )
    assert response.status_code == 200
    bearer = {"Authorization": f"Bearer {response.json()['token']}"}
    assert (await catalogue.get("/api/restaurants", headers=bearer)).json()["total"] == 0
    assert (
        await catalogue.get("/api/dishes", headers={"Authorization": "Bearer invalid"})
    ).status_code == 401
    invalid = await catalogue.get("/api/restaurants", params={"min_spice": 5, "max_spice": 2})
    assert invalid.status_code == 422
    assert (await catalogue.get("/api/restaurants", params={"page_size": 101})).status_code == 422


async def test_missing_import_relationship() -> None:
    with pytest.raises(ImportRejected, match="Missing restaurant relationship"):
        prepare([venue("R901")], [item("D9011", "R999")])
