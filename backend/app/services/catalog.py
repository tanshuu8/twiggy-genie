from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Float, Integer, case, cast, func, null, or_, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select
from sqlalchemy.sql.selectable import CTE
from starlette.exceptions import HTTPException

from app.core.identity import Diet, UserContext
from app.guardrails.context import SpendingLimit, merge_allergens, narrow_diet, tighter
from app.guardrails.decisions import PolicyDecision
from app.guardrails.policy_engine import allergen_checks, diet_eligibility
from app.guardrails.untrusted_content import display_text
from app.models.catalog import Dish, DishAllergen, Restaurant
from app.models.identity import Allergen
from app.schemas.catalog import (
    Availability,
    CatalogQuery,
    DishResult,
    DishSearchPage,
    Page,
    RestaurantResult,
)
from app.search.hybrid_search import RankedCandidates, SearchRuntime
from app.services.addresses import default_address, read_address
from app.services.catalog_rules import availability_status, haversine_km, travel_minutes
from app.services.profiles import read_profile, to_paise


@dataclass(frozen=True, slots=True)
class Location:
    city: str
    latitude: float
    longitude: float


@dataclass(frozen=True, slots=True)
class CatalogContext:
    now: datetime
    speed_kmph: float
    city: str | None = None
    diet: Diet | None = None
    allergens: tuple[str, ...] = ()
    budget: Decimal | None = None
    location: Location | None = None
    search: SearchRuntime | None = None
    preferred_cuisines: tuple[str, ...] = ()


async def catalog_context(
    db: AsyncSession,
    user: UserContext | None,
    address_id: UUID | None,
    now: datetime,
    speed: float,
    search: SearchRuntime | None = None,
) -> CatalogContext:
    if user is None:
        if address_id is not None:
            raise HTTPException(401)
        return CatalogContext(now, speed, search=search)
    profile = await read_profile(db, user)
    if address_id is not None:
        address = await read_address(db, user, address_id)
    else:
        address = await default_address(db, user)
    location = None
    if address and address.latitude is not None and address.longitude is not None:
        location = Location(address.city, address.latitude, address.longitude)
    return CatalogContext(
        now,
        speed,
        address.city if address else profile.city,
        profile.diet,
        tuple(profile.allergens),
        profile.budget,
        location,
        search,
        tuple(profile.preferred_cuisines),
    )


def restaurants_scope(
    params: CatalogQuery, context: CatalogContext, restaurant_id: str | None, *, default_city: bool
) -> CTE:
    status = availability_status(context.now)
    distance = cast(null(), Float)
    if location := context.location:
        distance = case(
            (
                Restaurant.city == location.city,
                haversine_km(
                    Restaurant.latitude, Restaurant.longitude, location.latitude, location.longitude
                ),
            ),
            else_=distance,
        )
    statement = select(
        Restaurant.id,
        Restaurant.name,
        Restaurant.city,
        Restaurant.cuisine,
        Restaurant.rating,
        Restaurant.price_band,
        Restaurant.latitude,
        Restaurant.longitude,
        Restaurant.opens_at,
        Restaurant.closes_at,
        status.label("availability"),
        distance.label("distance_km"),
    )
    city = params.city or (context.city if default_city else None)
    if city:
        statement = statement.where(Restaurant.city == city)
    if params.cuisine:
        statement = statement.where(Restaurant.cuisine == params.cuisine)
    if restaurant_id is not None:
        statement = statement.where(Restaurant.id == restaurant_id)
    if params.open_now is not None:
        statement = statement.where((status == "open") == params.open_now)
    return statement.cte("restaurant_scope")


def matching_dishes(
    scope: CTE,
    params: CatalogQuery,
    context: CatalogContext,
    *,
    by_restaurant: bool,
    dish_id: str | None = None,
) -> CTE:
    travel = travel_minutes(scope.c.distance_km, context.speed_kmph)
    eta = case(
        (scope.c.availability == "open", travel + Dish.prep_minutes), else_=cast(null(), Integer)
    )
    query = (
        select(
            Dish.id.label("dish_id"),
            Dish.restaurant_id,
            Dish.name.label("dish_name"),
            Dish.veg_type,
            Dish.jain_friendly,
            Dish.spice_level,
            Dish.price_paise,
            Dish.rating.label("dish_rating"),
            Dish.prep_minutes,
            Dish.allergen_metadata_known,
            travel.label("travel_minutes"),
            eta.label("eta_minutes"),
        )
        .join(scope, scope.c.id == Dish.restaurant_id)
        .where(Dish.is_available, diet_eligibility(narrow_diet(context.diet, params.diet)))
    )
    if dish_id is not None:
        query = query.where(Dish.id == dish_id)
    if params.q:
        query = query.where(
            or_(
                Dish.name.icontains(params.q, autoescape=True),
                scope.c.name.icontains(params.q, autoescape=True),
            )
        )
    if params.veg is not None:
        query = query.where((Dish.veg_type == "veg") == params.veg)
    if params.jain_friendly is not None:
        query = query.where(Dish.jain_friendly == params.jain_friendly)
    if params.min_price is not None:
        query = query.where(Dish.price_paise >= to_paise(params.min_price))
    limit = tighter(
        SpendingLimit(limit_paise=to_paise(context.budget)) if context.budget is not None else None,
        SpendingLimit(limit_paise=to_paise(params.max_price), comparison=params.price_comparison)
        if params.max_price is not None
        else None,
        SpendingLimit(limit_paise=params.max_price_paise, comparison=params.price_comparison)
        if params.max_price_paise is not None
        else None,
    )
    if limit is not None:
        query = query.where(Dish.price_paise <= limit.maximum_paise)
    if params.min_rating is not None:
        rating = scope.c.rating if by_restaurant else Dish.rating
        query = query.where(rating >= params.min_rating)
    if params.min_spice is not None:
        query = query.where(Dish.spice_level >= params.min_spice)
    if params.max_spice is not None:
        query = query.where(Dish.spice_level <= params.max_spice)
    if params.max_eta_minutes is not None:
        query = query.where(eta <= params.max_eta_minutes)

    allergens = allergen_checks(merge_allergens(context.allergens, params.exclude_allergens))
    return query.where(allergens.known, ~allergens.conflict).cte("matching_dishes")


async def eligible_dish_rows(
    db: AsyncSession,
    params: CatalogQuery,
    context: CatalogContext,
    restaurant_id: str | None = None,
    *,
    by_restaurant: bool = False,
) -> list[RowMapping]:
    scope = restaurants_scope(params, context, restaurant_id, default_city=restaurant_id is None)
    matched = matching_dishes(
        scope, params.model_copy(update={"q": None}), context, by_restaurant=by_restaurant
    )
    return list(
        (
            await db.execute(
                select(scope, matched).join(matched, matched.c.restaurant_id == scope.c.id)
            )
        ).mappings()
    )


async def ranked_matches(
    db: AsyncSession,
    scope: CTE,
    params: CatalogQuery,
    context: CatalogContext,
    *,
    by_restaurant: bool,
) -> tuple[CTE, RankedCandidates | None]:
    if not params.q or context.search is None:
        return matching_dishes(scope, params, context, by_restaurant=by_restaurant), None
    matched = matching_dishes(
        scope, params.model_copy(update={"q": None}), context, by_restaurant=by_restaurant
    )
    rows = list(
        (
            await db.execute(
                select(scope, matched).join(matched, matched.c.restaurant_id == scope.c.id)
            )
        ).mappings()
    )
    ranked = await context.search.rank(
        db, params.q, rows, params.search_mode, context.preferred_cuisines
    )
    ordering = {key: position for position, key in enumerate(ranked.ids)}
    rank = (
        case(ordering, value=matched.c.dish_id, else_=len(ordering))
        if ordering
        else cast(null(), Integer)
    )
    return select(matched, rank.label("search_rank")).where(matched.c.dish_id.in_(ranked.ids)).cte(
        "ranked_matches"
    ), ranked


def availability(row: RowMapping) -> Availability:
    return Availability(
        status=row["availability"],
        is_orderable=row["availability"] == "open",
        opens_at=row["opens_at"],
        closes_at=row["closes_at"],
    )


async def declared_allergens(db: AsyncSession, rows: list[RowMapping]) -> dict[str, list[str]]:
    result = {
        row["dish_id"]: [] for row in rows if row["dish_id"] and row["allergen_metadata_known"]
    }
    if result:
        for dish_id, name in await db.execute(
            select(DishAllergen.dish_id, Allergen.name)
            .join(Allergen)
            .where(DishAllergen.dish_id.in_(list(result)))
            .order_by(Allergen.name)
        ):
            result[dish_id].append(name)
    return result


def dish_result(row: RowMapping, allergens: dict[str, list[str]]) -> DishResult:
    distance = row["distance_km"]
    return DishResult(
        id=row["dish_id"],
        restaurant_id=row["restaurant_id"],
        name=display_text(row["dish_name"]),
        veg_type=row["veg_type"],
        jain_friendly=row["jain_friendly"],
        spice_level=row["spice_level"],
        price_paise=row["price_paise"],
        price=Decimal(row["price_paise"]).scaleb(-2),
        rating=row["dish_rating"],
        declared_allergens=allergens.get(row["dish_id"]),
        preparation_minutes=row["prep_minutes"],
        distance_km=round(distance, 3) if distance is not None else None,
        travel_minutes=row["travel_minutes"],
        eta_minutes=row["eta_minutes"],
        availability=availability(row),
    )


def restaurant_result(row: RowMapping, allergens: dict[str, list[str]]) -> RestaurantResult:
    minimum = row["min_price_paise"]
    maximum = row["max_price_paise"]
    distance = row["distance_km"]
    return RestaurantResult(
        id=row["id"],
        name=display_text(row["name"]),
        city=row["city"],
        cuisine=row["cuisine"],
        rating=row["rating"],
        price_band=row["price_band"],
        latitude=row["latitude"],
        longitude=row["longitude"],
        availability=availability(row),
        eligible_dish_count=row["eligible_count"] or 0,
        min_eligible_price=Decimal(minimum).scaleb(-2) if minimum is not None else None,
        max_eligible_price=Decimal(maximum).scaleb(-2) if maximum is not None else None,
        distance_km=round(distance, 3) if distance is not None else None,
        matching_dish=dish_result(row, allergens) if row["dish_id"] else None,
    )


async def rows_for_page(
    db: AsyncSession, query: Select, params: CatalogQuery, order: tuple
) -> tuple[list[RowMapping], int]:
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    statement = (
        query.order_by(*order).offset((params.page - 1) * params.page_size).limit(params.page_size)
    )
    return list((await db.execute(statement)).mappings()), total or 0


def page[T](items: list[T], params: CatalogQuery, total: int) -> Page[T]:
    return Page(
        items=items,
        page=params.page,
        page_size=params.page_size,
        total=total,
        total_pages=(total + params.page_size - 1) // params.page_size,
    )


def restaurant_rows(
    scope: CTE,
    matched: CTE,
    *,
    eta_first: bool = False,
    detail: bool = False,
    relevance_first: bool = False,
) -> tuple[Select, CTE]:
    order = [matched.c.price_paise, matched.c.dish_id]
    if eta_first:
        order.insert(0, matched.c.eta_minutes.asc().nulls_last())
    if relevance_first:
        order.insert(0, matched.c.search_rank)
    ranked = select(
        matched,
        func.count().over(partition_by=matched.c.restaurant_id).label("eligible_count"),
        func.min(matched.c.price_paise)
        .over(partition_by=matched.c.restaurant_id)
        .label("min_price_paise"),
        func.max(matched.c.price_paise)
        .over(partition_by=matched.c.restaurant_id)
        .label("max_price_paise"),
        func.row_number()
        .over(partition_by=matched.c.restaurant_id, order_by=order)
        .label("sample_rank"),
    ).cte("ranked_dishes")
    query = select(scope, ranked).join(
        ranked, (ranked.c.restaurant_id == scope.c.id) & (ranked.c.sample_rank == 1), isouter=detail
    )
    return query, ranked


async def list_restaurants(
    db: AsyncSession, params: CatalogQuery, context: CatalogContext
) -> Page[RestaurantResult]:
    scope = restaurants_scope(params, context, None, default_city=True)
    matched, candidates = await ranked_matches(db, scope, params, context, by_restaurant=True)
    relevance = candidates is not None and params.sort_by in {"rating_desc", "relevance"}
    query, ranked = restaurant_rows(
        scope, matched, eta_first=params.sort_by == "eta_asc", relevance_first=relevance
    )
    sorting = {
        "rating_desc": scope.c.rating.desc(),
        "price_asc": ranked.c.min_price_paise.asc(),
        "price_desc": ranked.c.min_price_paise.desc(),
        "eta_asc": ranked.c.eta_minutes.asc().nulls_last(),
        "distance_asc": scope.c.distance_km.asc().nulls_last(),
        "name_asc": scope.c.name.asc(),
        "relevance": scope.c.rating.desc(),
    }
    primary = ranked.c.search_rank if relevance else sorting[params.sort_by]
    rows, total = await rows_for_page(db, query, params, (primary, scope.c.id))
    PolicyDecision("catalogue_filter_applied").enforce("search_restaurants")
    allergens = await declared_allergens(db, rows)
    return page([restaurant_result(row, allergens) for row in rows], params, total)


async def get_restaurant(
    db: AsyncSession, restaurant_id: str, context: CatalogContext
) -> RestaurantResult:
    params = CatalogQuery()
    scope = restaurants_scope(params, context, restaurant_id, default_city=False)
    query, _ = restaurant_rows(
        scope, matching_dishes(scope, params, context, by_restaurant=True), detail=True
    )
    row = (await db.execute(query)).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    PolicyDecision("catalogue_filter_applied").enforce("get_restaurant")
    return restaurant_result(row, await declared_allergens(db, [row]))


async def list_dishes(
    db: AsyncSession,
    params: CatalogQuery,
    context: CatalogContext,
    restaurant_id: str | None = None,
) -> DishSearchPage:
    if (
        restaurant_id is not None
        and await db.scalar(select(Restaurant.id).where(Restaurant.id == restaurant_id)) is None
    ):
        raise HTTPException(404)
    scope = restaurants_scope(params, context, restaurant_id, default_city=restaurant_id is None)
    matched, candidates = await ranked_matches(db, scope, params, context, by_restaurant=False)
    query = select(scope, matched).join(matched, matched.c.restaurant_id == scope.c.id)
    sorting = {
        "rating_desc": matched.c.dish_rating.desc(),
        "price_asc": matched.c.price_paise.asc(),
        "price_desc": matched.c.price_paise.desc(),
        "eta_asc": matched.c.eta_minutes.asc().nulls_last(),
        "distance_asc": scope.c.distance_km.asc().nulls_last(),
        "name_asc": matched.c.dish_name.asc(),
        "relevance": matched.c.dish_rating.desc(),
    }
    relevance = candidates is not None and params.sort_by in {"rating_desc", "relevance"}
    primary = matched.c.search_rank if relevance else sorting[params.sort_by]
    rows, total = await rows_for_page(db, query, params, (primary, matched.c.dish_id))
    PolicyDecision("catalogue_filter_applied").enforce("list_dishes")
    allergens = await declared_allergens(db, rows)
    result = page([dish_result(row, allergens) for row in rows], params, total)
    return DishSearchPage(
        **result.model_dump(), retrieval_mode=candidates.mode if candidates else "postgres"
    )


async def get_dish(db: AsyncSession, dish_id: str, context: CatalogContext) -> DishResult:
    params = CatalogQuery()
    scope = restaurants_scope(params, context, None, default_city=False)
    matched = matching_dishes(scope, params, context, by_restaurant=False, dish_id=dish_id)
    query = select(scope, matched).join(matched, matched.c.restaurant_id == scope.c.id)
    row = (await db.execute(query)).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    PolicyDecision("catalogue_filter_applied").enforce("get_dish")
    return dish_result(row, await declared_allergens(db, [row]))
