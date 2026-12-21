from typing import Annotated
from unicodedata import category

from pydantic import BaseModel, StringConstraints

from app.core.identity import CATALOGUE_ALLERGENS, City, Cuisine
from app.schemas.catalog import AvailabilityStatus, DishResult, RestaurantResult, VegType

type VenueId = Annotated[str, StringConstraints(pattern=r"^R[0-9]{3}$")]
type MenuItemId = Annotated[str, StringConstraints(pattern=r"^D[0-9]{4}$")]


def display_text(value: str) -> str:
    """Display-only text. Consumers must use a text node or escape for their output format."""
    return " ".join(
        "".join(" " if category(char).startswith("C") else char for char in value).split()
    )[:150]


class OperationalDish(BaseModel):
    id: MenuItemId
    restaurant_id: VenueId
    veg_type: VegType
    jain_friendly: bool
    price_paise: int
    declared_allergens: list[str] | None
    availability: AvailabilityStatus
    eta_minutes: int | None


class OperationalRestaurant(BaseModel):
    id: VenueId
    city: City
    cuisine: Cuisine
    availability: AvailabilityStatus
    matching_dish: OperationalDish | None


def operational_dish(dish: DishResult) -> OperationalDish:
    tags = dish.declared_allergens
    return OperationalDish(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        price_paise=dish.price_paise,
        declared_allergens=tags
        if tags is not None and set(tags).issubset(CATALOGUE_ALLERGENS)
        else None,
        availability=dish.availability.status,
        eta_minutes=dish.eta_minutes,
    )


def operational_restaurant(restaurant: RestaurantResult) -> OperationalRestaurant:
    return OperationalRestaurant(
        id=restaurant.id,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        availability=restaurant.availability.status,
        matching_dish=operational_dish(restaurant.matching_dish)
        if restaurant.matching_dish
        else None,
    )
