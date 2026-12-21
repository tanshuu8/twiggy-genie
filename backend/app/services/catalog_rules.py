import re
from datetime import datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy import Float, Integer, and_, case, cast, false, func, literal, or_, select
from sqlalchemy.sql.elements import ColumnElement

from app.core.identity import CATALOGUE_ALLERGENS, Diet
from app.models.catalog import Dish, DishAllergen, Restaurant
from app.models.identity import Allergen

LOCAL_ZONE = ZoneInfo("Asia/Kolkata")
EARTH_RADIUS_KM = 6371.0088
HOURS = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]-([01][0-9]|2[0-3]):[0-5][0-9]")


def parse_hours(raw: str | None) -> tuple[time | None, time | None]:
    if not raw or not HOURS.fullmatch(raw):
        return None, None
    start, end = (time.fromisoformat(part) for part in raw.split("-"))
    return (None, None) if start == end else (start, end)


def availability_status(now: datetime) -> ColumnElement[str]:
    local_time = now.astimezone(LOCAL_ZONE).time()
    start, end = Restaurant.opens_at, Restaurant.closes_at
    within = case(
        (start < end, and_(start <= local_time, end > local_time)),
        else_=or_(start <= local_time, end > local_time),
    )
    return case(
        (~Restaurant.source_is_open, "closed"),
        (or_(start.is_(None), end.is_(None), start == end), "unknown"),
        (within, "open"),
        else_="closed",
    )


def haversine_km(
    latitude: ColumnElement[float], longitude: ColumnElement[float], lat: float, lng: float
) -> ColumnElement[float]:
    delta_lat = func.radians(latitude - lat)
    delta_lng = func.radians(longitude - lng)
    a = func.power(func.sin(delta_lat / 2), 2) + func.cos(func.radians(lat)) * func.cos(
        func.radians(latitude)
    ) * func.power(func.sin(delta_lng / 2), 2)
    return cast(
        2 * EARTH_RADIUS_KM * func.asin(func.sqrt(func.least(1.0, func.greatest(0.0, a)))), Float
    )


def travel_minutes(distance: ColumnElement[float], speed_kmph: float) -> ColumnElement[int]:
    return cast(func.ceil(distance / speed_kmph * 60), Integer)


def diet_eligibility(diet: Diet | None) -> ColumnElement[bool]:
    if diet == Diet.JAIN:
        return and_(Dish.veg_type == "veg", Dish.jain_friendly)
    if diet == Diet.VEG:
        return Dish.veg_type == "veg"
    if diet == Diet.EGGETARIAN:
        return Dish.veg_type.in_(("veg", "egg"))
    return literal(True)


def allergen_eligibility(exclusions: set[str]) -> ColumnElement[bool]:
    if exclusions - set(CATALOGUE_ALLERGENS):
        return false()
    if not exclusions:
        return literal(True)
    conflict = (
        select(DishAllergen.dish_id)
        .join(Allergen)
        .where(DishAllergen.dish_id == Dish.id, Allergen.name.in_(sorted(exclusions)))
        .exists()
    )
    return and_(Dish.allergen_metadata_known, ~conflict)
