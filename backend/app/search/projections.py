from dataclasses import dataclass
from hashlib import sha256
from typing import get_args

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identity import CATALOGUE_ALLERGENS, Cuisine
from app.guardrails.untrusted_content import display_text
from app.models.catalog import Dish, DishAllergen, Restaurant
from app.models.identity import Allergen
from app.search.normalization import verified_food_name

CUISINES = frozenset(get_args(Cuisine.__value__))
SPICE = ("no spice", "very mild", "mild", "medium spice", "spicy", "very spicy")
DIETS = {"veg": "vegetarian", "egg": "egg", "nonveg": "nonvegetarian"}
TEXT_VERSION = "passage-v1"


def passage(name: str, cuisine: str, diet: str, jain: bool, spice: int) -> str:
    # Names outside the reviewed vocabulary contribute no free text.
    parts = [verified_food_name(name), cuisine if cuisine in CUISINES else "", DIETS.get(diet, "")]
    if jain and diet == "veg":
        parts.append("Jain friendly")
    if 0 <= spice < len(SPICE):
        parts.append(SPICE[spice])
    return " ".join(part for part in parts if part)


def content_hash(value: str) -> str:
    return sha256(f"{TEXT_VERSION}\n{value}".encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class CatalogueDocument:
    dish_id: str
    restaurant_id: str
    dish_name: str
    restaurant_name: str
    city: str
    cuisine: str
    veg_type: str
    jain_friendly: bool
    declared_allergens: list[str] | None
    spice_level: int
    price_paise: int
    rating: float
    preparation_minutes: int
    is_available: bool

    @property
    def text(self) -> str:
        return passage(
            self.dish_name, self.cuisine, self.veg_type, self.jain_friendly, self.spice_level
        )


async def catalogue_documents(db: AsyncSession) -> list[CatalogueDocument]:
    tags: dict[str, list[str]] = {}
    for key, name in await db.execute(select(DishAllergen.dish_id, Allergen.name).join(Allergen)):
        tags.setdefault(key, []).append(name)
    documents = []
    rows = await db.execute(
        select(Dish, Restaurant)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .order_by(Dish.id)
    )
    for dish, restaurant in rows:
        names = sorted(tags.get(dish.id, []))
        declared = (
            names
            if dish.allergen_metadata_known and set(names) <= set(CATALOGUE_ALLERGENS)
            else None
        )
        documents.append(
            CatalogueDocument(
                dish.id,
                restaurant.id,
                display_text(dish.name),
                display_text(restaurant.name),
                restaurant.city,
                restaurant.cuisine,
                dish.veg_type,
                dish.jain_friendly,
                declared,
                dish.spice_level,
                dish.price_paise,
                float(dish.rating),
                dish.prep_minutes,
                dish.is_available,
            )
        )
    return documents
