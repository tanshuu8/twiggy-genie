import asyncio
from dataclasses import replace
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app.core.config import Settings
from app.core.identity import UserContext
from app.guardrails.context import merge_allergens, narrow_diet
from app.guardrails.untrusted_content import display_text
from app.models.catalog import Dish, Restaurant
from app.models.embeddings import DishEmbedding
from app.recommendations.collaborative import associations
from app.recommendations.contextual import meal_match, meal_period
from app.recommendations.preferences import Preferences, preferences
from app.recommendations.schemas import MealPeriod, Recommendation, RecommendationPage, UsualOrder
from app.schemas.catalog import CatalogQuery
from app.search.hybrid_search import row_hash
from app.search.normalization import verified_food_name
from app.search.projections import content_hash, passage
from app.search.vector_search import vector_ids
from app.services import carts, catalog
from app.services.catalog import CatalogContext
from app.services.profiles import read_profile

type RecommendationKind = Literal["contextual", "similar", "cart_addition", "reorder"]


async def similar_scores(
    db: AsyncSession, settings: Settings, anchor_id: str, rows: list[RowMapping]
) -> dict[str, float]:
    source = (
        await db.execute(
            select(Dish, Restaurant.cuisine)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(Dish.id == anchor_id)
        )
    ).one_or_none()
    if source is None:
        raise HTTPException(404)
    anchor, cuisine = source
    digest = content_hash(
        passage(
            anchor.name,
            cuisine,
            anchor.veg_type,
            anchor.jain_friendly,
            anchor.spice_level,
        )
    )
    try:
        async with db.begin_nested():
            async with asyncio.timeout(settings.search_timeout_seconds):
                vector = await db.get(
                    DishEmbedding,
                    (anchor_id, settings.embedding_model, settings.embedding_revision),
                )
                if vector is not None and vector.source_hash == digest:
                    ids = await vector_ids(
                        db,
                        settings.embedding_model,
                        settings.embedding_revision,
                        vector.embedding,
                        {
                            row["dish_id"]: row_hash(row)
                            for row in rows
                            if row["dish_id"] != anchor_id
                        },
                        settings.search_candidate_limit,
                        settings.embedding_min_similarity,
                    )
                    if ids:
                        return {key: 1 / (1 + rank / 20) for rank, key in enumerate(ids)}
    except (SQLAlchemyError, OSError, TimeoutError):
        pass
    # Related structured cuisine, verified base name, diet and spice; never invent ingredients.
    name = verified_food_name(anchor.name)
    return {
        row["dish_id"]: (
            0.5 * (cuisine == row["cuisine"])
            + 0.3 * (bool(name) and name == verified_food_name(row["dish_name"]))
            + 0.1 * (anchor.veg_type == row["veg_type"])
            + 0.1 * (1 - abs(anchor.spice_level - row["spice_level"]) / 5)
        )
        for row in rows
        if row["dish_id"] != anchor_id and cuisine == row["cuisine"]
    }


def recommendation_page(
    items: list[Recommendation],
    params: CatalogQuery,
    period: MealPeriod,
    collaborative: bool = False,
) -> RecommendationPage:
    total = len(items)
    start = (params.page - 1) * params.page_size
    return RecommendationPage(
        items=items[start : start + params.page_size],
        page=params.page,
        page_size=params.page_size,
        total=total,
        total_pages=(total + params.page_size - 1) // params.page_size,
        period=period,
        collaborative_available=collaborative,
    )


async def recommend(
    db: AsyncSession,
    user: UserContext,
    context: CatalogContext,
    params: CatalogQuery,
    settings: Settings,
    *,
    kind: RecommendationKind = "contextual",
    dish_id: str | None = None,
    history: Preferences | None = None,
) -> RecommendationPage:
    profile = await read_profile(db, user)
    history = history or await preferences(
        db, user, context.now, settings.recommendation_history_limit
    )
    period = meal_period(context.now, settings.recommendation_period_starts)
    params = params.model_copy(update={"open_now": True})
    restaurant_id = None
    anchors: set[str] = set()
    if kind == "cart_addition":
        cart = await carts.view_cart(
            db, user, params.address_id, lambda: context.now, context.speed_kmph
        )
        if not cart.items or cart.restaurant is None:
            return recommendation_page([], params, period)
        anchors = {item.dish_id for item in cart.items}
        restaurant_id = cart.restaurant.id
        remaining = cart.budget.remaining_paise
        if remaining is not None and remaining < 0:
            return recommendation_page([], params, period)
        cap = remaining
        if cart.constraints.item_budget:
            item_cap = cart.constraints.item_budget.maximum_paise
            cap = item_cap if cap is None else min(cap, item_cap)
        context = replace(
            context,
            diet=narrow_diet(context.diet, cart.constraints.diet),
            allergens=tuple(merge_allergens(context.allergens, cart.constraints.exclude_allergens)),
            budget=Decimal(cap).scaleb(-2) if cap is not None else None,
        )
    rows = await catalog.eligible_dish_rows(db, params, context, restaurant_id)
    # Recommending delivery outside the selected city would be misleading.
    rows = [row for row in rows if row["city"] == context.city and row["dish_id"] not in anchors]
    relevance: dict[str, float] = {}
    if params.q and context.search:
        ranked = await context.search.rank(
            db, params.q, rows, params.search_mode, context.preferred_cuisines
        )
        relevance = {key: 1 / (1 + rank / 20) for rank, key in enumerate(ranked.ids)}
        rows = [row for row in rows if row["dish_id"] in relevance]
    similarity = await similar_scores(db, settings, dish_id, rows) if dish_id is not None else {}
    if kind == "similar":
        rows = [row for row in rows if row["dish_id"] in similarity]
    if kind == "reorder":
        rows = [row for row in rows if row["dish_id"] in history.dishes]
    pairs = await associations(
        db,
        anchors,
        {row["dish_id"] for row in rows},
        settings.recommendation_min_support,
        settings.recommendation_min_customers,
    )
    ranked_rows = []
    max_history = max(history.dishes.values(), default=1)
    explicit_cuisines = set(profile.preferred_cuisines)
    for row in rows:
        key = row["dish_id"]
        reasons = []
        score = float(row["dish_rating"]) / 5 * 0.1
        if key in relevance:
            score += relevance[key]
            reasons.append("Matches your search")
        if key in similarity:
            score += similarity[key]
            reasons.append("Similar catalogue dish")
        if row["cuisine"] in explicit_cuisines:
            score += settings.recommendation_cuisine_weight
            reasons.append("Matches your preferred cuisine")
        elif history.cuisines[row["cuisine"]] > 0:
            score += settings.recommendation_history_weight / 2
            reasons.append("Cuisine from your completed orders")
        if key in history.dishes:
            score += settings.recommendation_history_weight * history.dishes[key] / max_history
            reasons.append("From your completed orders")
        if profile.preferred_spice_level is not None:
            score += 0.05 * (1 - abs(profile.preferred_spice_level - row["spice_level"]) / 5)
            if profile.preferred_spice_level == row["spice_level"]:
                reasons.append("Matches your preferred spice level")
        if meal_match(row["dish_name"], period):
            score += settings.recommendation_time_weight
            reasons.append(f"Suitable for {period.replace('_', ' ')}")
        if row["eta_minutes"] is not None:
            score += 0.1 * max(0, 1 - row["eta_minutes"] / 60)
            if row["eta_minutes"] <= 30:
                reasons.append("Quick estimated delivery")
        if context.budget is not None:
            reasons.append("Within your budget")
        if kind == "cart_addition":
            reasons.append("Same restaurant as your cart")
        if key in pairs:
            score += 0.5 * pairs[key].confidence
            reasons.append("Frequently paired in completed orders")
        ranked_rows.append((-score, key, row, reasons))
    ranked_rows.sort(key=lambda value: (value[0], value[1]))
    # Only public authoritative dish fields and evidence-backed reasons leave the service.
    tags = await catalog.declared_allergens(db, [row for _, _, row, _ in ranked_rows])
    items = [
        Recommendation(
            dish=catalog.dish_result(row, tags),
            restaurant_name=display_text(row["name"]),
            cuisine=row["cuisine"],
            reasons=reasons,
            kind=kind,
        )
        for _, _, row, reasons in ranked_rows
    ]
    return recommendation_page(items, params, period, bool(pairs))


async def usual_order(
    db: AsyncSession,
    user: UserContext,
    context: CatalogContext,
    params: CatalogQuery,
    settings: Settings,
) -> UsualOrder:
    history = await preferences(db, user, context.now, settings.recommendation_history_limit)
    result = await recommend(db, user, context, params, settings, kind="reorder", history=history)
    eligible = await catalog.eligible_dish_rows(
        db, params.model_copy(update={"open_now": True}), context
    )
    prices = {row["dish_id"]: row["price_paise"] for row in eligible}
    can_reorder = bool(history.latest_items) and history.latest_items.keys() <= prices.keys()
    if can_reorder and context.budget is not None:
        can_reorder = (
            sum(prices[key] * quantity for key, quantity in history.latest_items.items())
            <= context.budget * 100
        )
    return UsualOrder(
        completed_orders=history.orders,
        typical_order_value_paise=history.typical_paise,
        favourite_restaurant_ids=[key for key, _ in history.restaurants.most_common(5)],
        preferred_cuisines=[key for key, _ in history.cuisines.most_common(5)],
        preferred_spice_level=history.spices.most_common(1)[0][0] if history.spices else None,
        most_recent_order_id=history.latest_id,
        most_recent_order_at=history.latest_at,
        most_recent_order_reorderable=can_reorder,
        suggestions=result.items,
    )
