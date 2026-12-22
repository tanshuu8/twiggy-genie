from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials

from app.api.identity import AppSettings, Db, PresentedCookie, bearer_scheme, no_store
from app.core.identity import UserContext
from app.models.identity import utc_now
from app.schemas.catalog import (
    CatalogLocation,
    CatalogQuery,
    CatalogueId,
    DishResult,
    Page,
    RestaurantResult,
)
from app.search.hybrid_search import SearchRuntime
from app.services import catalog
from app.services.accounts import resolve_bearer_token, resolve_browser_session

router = APIRouter(tags=["catalogue"], dependencies=[Depends(no_store)])
Filters = Annotated[CatalogQuery, Query()]
Location = Annotated[CatalogLocation, Query()]
Clock = Annotated[datetime, Depends(utc_now)]


async def optional_catalog_user(
    db: Db,
    request: Request,
    cookie: PresentedCookie,
    bearer: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> UserContext | None:
    if "Authorization" in request.headers:
        return await resolve_bearer_token(db, bearer.credentials if bearer else None)
    if cookie is not None:
        return (await resolve_browser_session(db, cookie)).context
    return None


Viewer = Annotated[UserContext | None, Depends(optional_catalog_user)]


def search_runtime(request: Request) -> SearchRuntime:
    return request.app.state.search


Search = Annotated[SearchRuntime, Depends(search_runtime)]


@router.get("/restaurants")
async def restaurants(
    params: Filters, db: Db, user: Viewer, now: Clock, settings: AppSettings, search: Search
) -> Page[RestaurantResult]:
    context = await catalog.catalog_context(
        db, user, params.address_id, now, settings.delivery_speed_kmph, search
    )
    return await catalog.list_restaurants(db, params, context)


@router.get("/restaurants/{restaurant_id}")
async def restaurant(
    restaurant_id: CatalogueId,
    params: Location,
    db: Db,
    user: Viewer,
    now: Clock,
    settings: AppSettings,
) -> RestaurantResult:
    context = await catalog.catalog_context(
        db, user, params.address_id, now, settings.delivery_speed_kmph
    )
    return await catalog.get_restaurant(db, restaurant_id, context)


@router.get("/restaurants/{restaurant_id}/menu")
async def menu(
    restaurant_id: CatalogueId,
    params: Filters,
    db: Db,
    user: Viewer,
    now: Clock,
    settings: AppSettings,
    search: Search,
) -> Page[DishResult]:
    context = await catalog.catalog_context(
        db, user, params.address_id, now, settings.delivery_speed_kmph, search
    )
    return await catalog.list_dishes(db, params, context, restaurant_id)


@router.get("/dishes")
async def dishes(
    params: Filters, db: Db, user: Viewer, now: Clock, settings: AppSettings, search: Search
) -> Page[DishResult]:
    context = await catalog.catalog_context(
        db, user, params.address_id, now, settings.delivery_speed_kmph, search
    )
    return await catalog.list_dishes(db, params, context)


@router.get("/dishes/{dish_id}")
async def dish(
    dish_id: CatalogueId, params: Location, db: Db, user: Viewer, now: Clock, settings: AppSettings
) -> DishResult:
    context = await catalog.catalog_context(
        db, user, params.address_id, now, settings.delivery_speed_kmph
    )
    return await catalog.get_dish(db, dish_id, context)
