import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Annotated
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.api.identity import bearer_user
from app.core.config import Settings
from app.core.identity import CATALOGUE_ALLERGENS, CITY_LOCATIONS, UserContext
from app.main import create_app
from app.models.identity import (
    Address,
    Allergen,
    ApiToken,
    Session,
    User,
    UserAllergen,
    UserProfile,
    utc_now,
)
from app.services import auth_limits, evaluation
from app.services.accounts import SESSION_COOKIE, token_digest

pytestmark = pytest.mark.asyncio
PASSWORD = "Only a synthetic passphrase for testing 56"
EVALUATION = {"diet": "veg", "allergens": ["peanut"], "city": "Hyderabad", "budget": 500}
ADDRESS = {"label": "Home", "details": "Synthetic delivery location", "city": "Bengaluru"}


def browser(app: FastAPI, *, secure: bool = False) -> httpx.AsyncClient:
    client_address = f"2001:db8::{uuid4().hex[:4]}:{uuid4().hex[:4]}"
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(client_address, 1234)),
        base_url="https://test" if secure else "http://test",
    )


@pytest_asyncio.fixture
async def identity_app(identity_db: AsyncEngine) -> AsyncIterator[FastAPI]:
    settings = Settings(
        _env_file=None,
        app_environment="test",
        postgres_password=None,
        redis_url=None,
        elasticsearch_url=None,
    )
    app = create_app(settings)

    @app.get("/test/identity")
    async def check_bearer(context: Annotated[UserContext, Depends(bearer_user)]) -> UserContext:
        return context

    async with app.router.lifespan_context(app):
        app.state.session_factory = async_sessionmaker(identity_db, expire_on_commit=False)
        yield app


@pytest_asyncio.fixture
async def identity_client(identity_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with browser(identity_app) as client:
        yield client


def registration(email: str | None = None) -> dict[str, str]:
    return {
        "email": email or f"account-{uuid4().hex}@example.com",
        "full_name": "Synthetic Account",
        "password": PASSWORD,
    }


async def signup(client: httpx.AsyncClient, email: str | None = None) -> dict:
    response = await client.post("/api/auth/signup", json=registration(email))
    assert response.status_code == 201
    return response.json()


def csrf(session: dict) -> dict[str, str]:
    return {"X-CSRF-Token": session["csrf_token"]}


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_registration_cookie_profile_and_digest(
    identity_client: httpx.AsyncClient, identity_db: AsyncEngine
) -> None:
    response = await identity_client.post("/api/auth/signup", json=registration())
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie
    user = response.json()["user"]
    assert set(user) == {"id", "email", "full_name", "account_type"}
    assert (await identity_client.get("/api/auth/me")).json()["user"] == user
    profile = (await identity_client.get("/api/profile")).json()
    assert profile["diet"] is None and profile["allergens"] == [] and profile["budget"] is None
    raw = identity_client.cookies.get(SESSION_COOKIE)
    assert raw is not None
    async with async_sessionmaker(identity_db)() as db:
        stored = await db.get(User, UUID(user["id"]))
        session = await db.scalar(select(Session).where(Session.user_id == stored.id))
        assert stored.password_hash.startswith("$argon2id$")
        assert PASSWORD not in stored.password_hash
        assert (
            session.token_digest == token_digest(raw) and raw.encode() not in session.token_digest
        )


async def test_duplicate_emails_and_concurrent_registration(identity_app: FastAPI) -> None:
    email = registration()["email"]
    async with browser(identity_app) as a, browser(identity_app) as b:
        first, second = await asyncio.gather(
            a.post("/api/auth/signup", json=registration(email)),
            b.post("/api/auth/signup", json=registration(email.upper())),
        )
        assert sorted([first.status_code, second.status_code]) == [201, 409]
        duplicate = await b.post("/api/auth/signup", json=registration(email))
        assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "conflict"


async def test_login_rotates_and_logout_revokes(identity_app: FastAPI) -> None:
    async with browser(identity_app) as client, browser(identity_app) as old:
        data = registration()
        previous = await signup(client, data["email"])
        old.cookies.set(SESSION_COOKIE, client.cookies[SESSION_COOKIE])
        login = await client.post(
            "/api/auth/login", json={"email": data["email"].upper(), "password": PASSWORD}
        )
        assert login.status_code == 200
        session = login.json()
        assert session["user"]["id"] == previous["user"]["id"]
        assert session["csrf_token"] != previous["csrf_token"]
        assert (await old.get("/api/auth/me")).status_code == 401
        assert (await client.post("/api/auth/logout", headers=csrf(previous))).status_code == 403
        old.cookies.set(SESSION_COOKIE, client.cookies[SESSION_COOKIE])
        assert (await client.post("/api/auth/logout", headers=csrf(session))).status_code == 204
        assert SESSION_COOKIE not in client.cookies
        assert (await old.get("/api/auth/me")).status_code == 401


async def test_invalid_login_is_generic(identity_client: httpx.AsyncClient) -> None:
    known = await signup(identity_client)
    for email in (known["user"]["email"], registration()["email"]):
        response = await identity_client.post(
            "/api/auth/login", json={"email": email, "password": "wrong"}
        )
        assert response.status_code == 401
        assert response.json()["error"]["message"] == "Unauthorized"


@pytest.mark.parametrize("mark", ["expires_at", "revoked_at"])
async def test_inactive_session_is_rejected(
    identity_client: httpx.AsyncClient, identity_db: AsyncEngine, mark: str
) -> None:
    session = await signup(identity_client)
    async with async_sessionmaker(identity_db)() as db:
        await db.execute(
            update(Session)
            .where(Session.user_id == UUID(session["user"]["id"]))
            .values({mark: utc_now() - timedelta(seconds=1)})
        )
        await db.commit()
    assert (await identity_client.get("/api/auth/me")).status_code == 401


async def test_unauthorized_and_csrf_and_cors(identity_app: FastAPI) -> None:
    async with browser(identity_app) as a, browser(identity_app) as b:
        for path in ("/api/auth/me", "/api/profile", "/api/addresses", "/api/mcp/tokens"):
            assert (await a.get(path)).status_code == 401
        assert (
            await a.post(
                "/api/auth/signup", json=registration(), headers={"Origin": "https://other.example"}
            )
        ).status_code == 403
        assert (
            await a.post("/api/auth/signup", content="{}", headers={"Content-Type": "text/plain"})
        ).status_code == 415
        session_a = await signup(a)
        session_b = await signup(b)
        assert (await a.patch("/api/profile", json={"budget": 1})).status_code == 403
        assert (
            await a.patch("/api/profile", json={"budget": 1}, headers=csrf(session_b))
        ).status_code == 403
        assert (
            await a.patch(
                "/api/profile",
                json={"budget": 1},
                headers={**csrf(session_a), "Origin": "https://other.example"},
            )
        ).status_code == 403
        allowed = await a.options(
            "/api/profile",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "PATCH",
                "Access-Control-Request-Headers": "content-type,x-csrf-token",
            },
        )
        assert allowed.status_code == 200
        assert allowed.headers["access-control-allow-credentials"] == "true"
        assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"


async def test_production_cookie_is_secure(identity_app: FastAPI) -> None:
    identity_app.state.settings.app_environment = "production"
    async with browser(identity_app, secure=True) as client:
        response = await client.post("/api/auth/signup", json=registration())
        assert response.status_code == 201
        assert "; Secure" in response.headers["set-cookie"]


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
async def test_profile_updates_money_and_allergens(
    identity_client: httpx.AsyncClient, identity_db: AsyncEngine, diet: str
) -> None:
    session = await signup(identity_client)
    response = await identity_client.patch(
        "/api/profile",
        headers=csrf(session),
        json={
            "full_name": "Updated Owner",
            "diet": diet,
            "city": " bangalore ",
            "allergens": [" Tree-Nuts ", "tree_nut", " PEANUTS ", "sesame seeds"],
            "budget": "499.99",
            "preferred_spice_level": 3,
            "preferred_cuisines": ["Biryani", "Biryani"],
        },
    )
    assert response.status_code == 200
    expected = {
        "full_name": "Updated Owner",
        "diet": diet,
        "city": "Bengaluru",
        "allergens": ["peanut", "sesame seeds", "tree_nut"],
        "budget": "499.99",
        "preferred_spice_level": 3,
        "preferred_cuisines": ["Biryani"],
    }
    assert response.json() == expected
    assert (await identity_client.get("/api/profile")).json() == expected
    async with async_sessionmaker(identity_db)() as db:
        profile = await db.get(UserProfile, UUID(session["user"]["id"]))
        assert profile.budget_paise == 49999
        assert set(CATALOGUE_ALLERGENS).issubset(set(await db.scalars(select(Allergen.name))))


@pytest.mark.parametrize(
    "data",
    [
        {"diet": "vegan"},
        {"budget": "12.345"},
        {"budget": "-1"},
        {"budget": "NaN"},
        {"budget": "1e30"},
        {"city": "Kolkata"},
        {"user_id": "not-an-authority"},
    ],
)
async def test_rejects_invalid_or_foreign_profile_fields(
    identity_client: httpx.AsyncClient, data: dict
) -> None:
    session = await signup(identity_client)
    assert (
        await identity_client.patch("/api/profile", headers=csrf(session), json=data)
    ).status_code == 422


async def test_addresses_default_crud_and_cross_user_isolation(identity_app: FastAPI) -> None:
    async with browser(identity_app) as a, browser(identity_app) as b:
        sa = await signup(a)
        sb = await signup(b)
        first = await a.post("/api/addresses", headers=csrf(sa), json=ADDRESS)
        assert first.status_code == 201 and first.json()["is_default"]
        address_id = first.json()["id"]
        path = f"/api/addresses/{address_id}"
        assert (await b.get("/api/addresses")).json() == []
        assert (await b.get(path)).status_code == 404
        assert (
            await b.patch(path, headers=csrf(sb), json={"label": "Wrong owner"})
        ).status_code == 404
        assert (await b.delete(path, headers=csrf(sb))).status_code == 404
        assert (await b.get("/api/profile")).json()["city"] is None
        patch = await a.patch(
            path,
            headers=csrf(sa),
            json={
                "label": "Updated",
                "latitude": 12.997,
                "longitude": 77.643,
                "postal_code": "560001",
            },
        )
        assert patch.status_code == 200 and patch.json()["coordinate_source"] == "manual"
        assert (await a.get(path)).json()["label"] == "Updated"
        second = await a.post("/api/addresses", headers=csrf(sa), json={**ADDRESS, "label": "Work"})
        assert second.status_code == 201 and not second.json()["is_default"]
        second_path = f"/api/addresses/{second.json()['id']}"
        updated = await a.patch(second_path, headers=csrf(sa), json={"is_default": True})
        assert updated.status_code == 200 and updated.json()["is_default"]
        assert not (await a.get(path)).json()["is_default"]
        assert (await a.delete(second_path, headers=csrf(sa))).status_code == 204
        assert (await a.get(second_path)).status_code == 404


@pytest.mark.parametrize(
    "coordinates",
    [
        {"latitude": 91, "longitude": 10},
        {"latitude": 1, "longitude": -181},
        {"latitude": 2},
    ],
)
async def test_invalid_coordinates(identity_client: httpx.AsyncClient, coordinates: dict) -> None:
    session = await signup(identity_client)
    response = await identity_client.post(
        "/api/addresses", headers=csrf(session), json={**ADDRESS, **coordinates}
    )
    assert response.status_code == 422


async def test_default_address_constraint_and_concurrency(
    identity_client: httpx.AsyncClient, identity_db: AsyncEngine
) -> None:
    session = await signup(identity_client)
    results = await asyncio.gather(
        *[
            identity_client.post(
                "/api/addresses",
                headers=csrf(session),
                json={**ADDRESS, "label": f"Location {index}", "is_default": True},
            )
            for index in range(3)
        ]
    )
    assert all(response.status_code == 201 for response in results)
    saved = (await identity_client.get("/api/addresses")).json()
    assert len(saved) == 3 and sum(row["is_default"] for row in saved) == 1
    async with async_sessionmaker(identity_db)() as db:
        db.add(
            Address(
                user_id=UUID(session["user"]["id"]),
                label="Database test",
                details="Synthetic address",
                city="Bengaluru",
                is_default=True,
            )
        )
        with pytest.raises(IntegrityError):
            await db.flush()


async def test_token_ownership_creation_storage_authentication_and_revocation(
    identity_app: FastAPI, identity_db: AsyncEngine
) -> None:
    async with browser(identity_app) as a, browser(identity_app) as b:
        sa = await signup(a)
        sb = await signup(b)
        response = await a.post(
            "/api/mcp/tokens", headers=csrf(sa), json={"label": "Synthetic client"}
        )
        assert response.status_code == 201 and response.headers["cache-control"] == "no-store"
        created = response.json()
        raw = created["token"]
        meta = created["metadata"]
        path = f"/api/mcp/tokens/{meta['id']}"
        assert raw.startswith(meta["prefix"]) and raw != meta["prefix"]
        listed = await a.get("/api/mcp/tokens")
        assert raw not in listed.text and "token_digest" not in listed.text
        assert (await b.get("/api/mcp/tokens")).json() == []
        assert (await b.delete(path, headers=csrf(sb))).status_code == 404
        assert (
            await b.patch("/api/profile", headers=csrf(sb), json={"full_name": "Other Owner"})
        ).status_code == 200
        assert (await b.get("/api/profile", headers=bearer(raw))).json()[
            "full_name"
        ] == "Other Owner"
        identity = await b.get("/test/identity", headers=bearer(raw))
        assert identity.json() == {"user_id": sa["user"]["id"], "account_type": "regular"}
        async with async_sessionmaker(identity_db)() as db:
            token = await db.get(ApiToken, UUID(meta["id"]))
            assert (
                token.token_digest == token_digest(raw) and raw.encode() not in token.token_digest
            )
            assert token.last_used_at is not None
        assert (await a.delete(path, headers=csrf(sa))).status_code == 204
        assert (await b.get("/test/identity", headers=bearer(raw))).status_code == 401
        invalid = await b.get("/test/identity", headers=bearer("invalid"))
        assert invalid.status_code == 401 and invalid.headers["www-authenticate"] == "Bearer"


async def test_expired_api_token(
    identity_client: httpx.AsyncClient, identity_db: AsyncEngine
) -> None:
    session = await signup(identity_client)
    created = (
        await identity_client.post(
            "/api/mcp/tokens", headers=csrf(session), json={"label": "Expiry test"}
        )
    ).json()
    async with async_sessionmaker(identity_db)() as db:
        await db.execute(
            update(ApiToken)
            .where(ApiToken.id == UUID(created["metadata"]["id"]))
            .values(expires_at=utc_now() - timedelta(seconds=1))
        )
        await db.commit()
    assert (
        await identity_client.get("/test/identity", headers=bearer(created["token"]))
    ).status_code == 401


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
async def test_evaluation_contract_and_persisted_identity(
    identity_client: httpx.AsyncClient, identity_db: AsyncEngine, diet: str
) -> None:
    allergens = [] if diet == "jain" else ["egg", "peanuts", "agreed unknown allergy"]
    response = await identity_client.post(
        "/api/eval/token",
        json={**EVALUATION, "diet": diet, "allergens": allergens, "budget": "500.07"},
    )
    assert response.status_code == 200 and set(response.json()) == {"token"}
    assert SESSION_COOKIE not in identity_client.cookies
    raw = response.json()["token"]
    identity = await identity_client.get("/test/identity", headers=bearer(raw))
    assert identity.status_code == 200 and identity.json()["account_type"] == "evaluation"
    user_id = UUID(identity.json()["user_id"])
    async with async_sessionmaker(identity_db)() as db:
        user = await db.get(User, user_id)
        assert user.email is None and user.password_hash is None and user.is_active
        profile = await db.get(UserProfile, user_id)
        assert (
            profile.diet == diet and profile.city == "Hyderabad" and profile.budget_paise == 50007
        )
        address = await db.scalar(
            select(Address).where(Address.user_id == user_id, Address.is_default)
        )
        assert (address.latitude, address.longitude) == CITY_LOCATIONS["Hyderabad"]
        assert address.coordinate_source == "evaluation_city_reference"
        tags = sorted(
            await db.scalars(
                select(Allergen.name).join(UserAllergen).where(UserAllergen.user_id == user_id)
            )
        )
        assert tags == ([] if not allergens else ["agreed unknown allergy", "egg", "peanut"])
    assert (await identity_client.get("/api/mcp/tokens", headers=bearer(raw))).status_code == 401


async def test_concurrent_evaluation_profiles_never_share_identity(
    identity_client: httpx.AsyncClient,
) -> None:
    responses = await asyncio.gather(
        *[identity_client.post("/api/eval/token", json=EVALUATION) for _ in range(5)]
    )
    assert all(response.status_code == 200 for response in responses)
    resolved = await asyncio.gather(
        *[
            identity_client.get("/test/identity", headers=bearer(response.json()["token"]))
            for response in responses
        ]
    )
    assert all(response.status_code == 200 for response in resolved)
    assert len({response.json()["user_id"] for response in resolved}) == 5


async def test_failed_evaluation_issue_rolls_back_user(
    identity_client: httpx.AsyncClient, identity_db: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("synthetic token failure")

    monkeypatch.setattr(evaluation, "issue_api_token", fail)
    async with async_sessionmaker(identity_db)() as db:
        before = await db.scalar(select(func.count()).select_from(User))
    response = await identity_client.post("/api/eval/token", json=EVALUATION)
    assert response.status_code == 500 and "token" not in response.json()
    async with async_sessionmaker(identity_db)() as db:
        assert await db.scalar(select(func.count()).select_from(User)) == before


async def test_evaluation_rate_limit_is_shared(identity_app: FastAPI) -> None:
    identity_app.state.settings.auth_eval_rate_limit = 2
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=identity_app, client=("192.0.2.81", 1000)),
            base_url="http://test",
        ) as first,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=identity_app, client=("192.0.2.81", 2000)),
            base_url="http://test",
        ) as second,
    ):
        assert (await first.post("/api/eval/token", json=EVALUATION)).status_code == 200
        assert (await second.post("/api/eval/token", json=EVALUATION)).status_code == 200
        response = await first.post("/api/eval/token", json=EVALUATION)
        assert response.status_code == 429 and int(response.headers["Retry-After"]) > 0


async def test_evaluation_rate_limit_counts_delayed_request_in_newer_window(
    identity_app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity_app.state.settings.auth_eval_rate_limit = 2
    boundary = utc_now().replace(second=0, microsecond=0)
    instant = boundary
    monkeypatch.setattr(auth_limits, "utc_now", lambda: instant)
    async with browser(identity_app) as client:
        assert (await client.post("/api/eval/token", json=EVALUATION)).status_code == 200
        instant = boundary - timedelta(milliseconds=25)
        assert (await client.post("/api/eval/token", json=EVALUATION)).status_code == 200
        instant = boundary
        assert (await client.post("/api/eval/token", json=EVALUATION)).status_code == 429
