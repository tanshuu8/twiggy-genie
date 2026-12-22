from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.identity import AppSettings, Db, commerce_user, no_store
from app.api.routes.catalog import Clock, Filters, Search, Viewer
from app.core.identity import UserContext
from app.recommendations import engine
from app.recommendations.schemas import RecommendationPage, UsualOrder
from app.schemas.catalog import CatalogueId, DishSearchPage
from app.services import catalog

router = APIRouter(tags=["search and recommendations"], dependencies=[Depends(no_store)])
Owner = Annotated[UserContext, Depends(commerce_user)]


@router.get("/search")
async def search_dishes(
    params: Filters,
    db: Db,
    user: Viewer,
    now: Clock,
    settings: AppSettings,
    search: Search,
) -> DishSearchPage:
    context = await catalog.catalog_context(
        db, user, params.address_id, now, settings.delivery_speed_kmph, search
    )
    return await catalog.list_dishes(
        db,
        params.model_copy(
            update={"open_now": True if params.open_now is None else params.open_now}
        ),
        context,
    )


@router.get("/search/suggestions")
async def suggestions(
    params: Filters,
    db: Db,
    user: Viewer,
    now: Clock,
    settings: AppSettings,
    search: Search,
) -> DishSearchPage:
    context = await catalog.catalog_context(
        db, user, params.address_id, now, settings.delivery_speed_kmph, search
    )
    return await catalog.list_dishes(
        db,
        params.model_copy(
            update={"search_mode": "lexical", "sort_by": "relevance", "open_now": True}
        ),
        context,
    )


@router.get("/recommendations")
async def recommendations(
    params: Filters,
    db: Db,
    user: Owner,
    now: Clock,
    settings: AppSettings,
    search: Search,
) -> RecommendationPage:
    context = await catalog.catalog_context(
        db, user, params.address_id, now, settings.delivery_speed_kmph, search
    )
    return await engine.recommend(db, user, context, params, settings)


@router.get("/recommendations/similar/{dish_id}")
async def similar(
    dish_id: CatalogueId,
    params: Filters,
    db: Db,
    user: Owner,
    now: Clock,
    settings: AppSettings,
    search: Search,
) -> RecommendationPage:
    context = await catalog.catalog_context(
        db, user, params.address_id, now, settings.delivery_speed_kmph, search
    )
    return await engine.recommend(
        db, user, context, params, settings, kind="similar", dish_id=dish_id
    )


@router.get("/recommendations/cart")
async def cart(
    params: Filters,
    db: Db,
    user: Owner,
    now: Clock,
    settings: AppSettings,
    search: Search,
) -> RecommendationPage:
    context = await catalog.catalog_context(
        db, user, params.address_id, now, settings.delivery_speed_kmph, search
    )
    return await engine.recommend(db, user, context, params, settings, kind="cart_addition")


@router.get("/recommendations/usual")
async def usual(
    params: Filters,
    db: Db,
    user: Owner,
    now: Clock,
    settings: AppSettings,
    search: Search,
) -> UsualOrder:
    context = await catalog.catalog_context(
        db, user, params.address_id, now, settings.delivery_speed_kmph, search
    )
    return await engine.usual_order(db, user, context, params, settings)
