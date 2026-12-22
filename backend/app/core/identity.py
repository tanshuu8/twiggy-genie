from dataclasses import dataclass
from enum import StrEnum
from typing import Literal
from unicodedata import category
from uuid import UUID

type City = Literal["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"]
type Cuisine = Literal[
    "Biryani",
    "Chinese",
    "Desserts",
    "Healthy",
    "North Indian",
    "Seafood",
    "South Indian",
    "Street Food",
]


class Diet(StrEnum):
    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


class AccountType(StrEnum):
    REGULAR = "regular"
    EVALUATION = "evaluation"


class TokenPurpose(StrEnum):
    AGENT = "agent"
    MCP = "mcp"
    EVALUATION = "evaluation"


@dataclass(frozen=True, slots=True)
class UserContext:
    user_id: UUID
    account_type: AccountType


# Arithmetic mean of each city's 20 restaurant locations, rounded to five decimal places.
CITY_LOCATIONS: dict[City, tuple[float, float]] = {
    "Bengaluru": (12.96801, 77.58710),
    "Chennai": (13.06893, 80.27467),
    "Delhi": (28.62248, 77.21457),
    "Hyderabad": (17.38923, 78.48036),
    "Mumbai": (19.05897, 72.87822),
    "Pune": (18.51159, 73.87447),
}
CITY_ALIASES = {city.casefold(): city for city in CITY_LOCATIONS} | {
    "bangalore": "Bengaluru",
    "madras": "Chennai",
    "new delhi": "Delhi",
    "bombay": "Mumbai",
    "poona": "Pune",
}
CATALOGUE_ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")
ALLERGEN_ALIASES = {
    "milk": "dairy",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "moongphali": "peanut",
    "moongfali": "peanut",
    "eggs": "egg",
    "peanuts": "peanut",
    "soya": "soy",
    "soy bean": "soy",
    "soy beans": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "shell fish": "shellfish",
}


def normalize_city(value: object) -> object:
    if isinstance(value, str):
        return CITY_ALIASES.get(" ".join(value.casefold().split()), value)
    return value


def normalize_allergen(value: str) -> str:
    if any(category(char).startswith("C") and char != "\t" for char in value):
        raise ValueError("Allergen names cannot contain control characters.")
    name = " ".join(value.casefold().split())
    if not 1 <= len(name) <= 100:
        raise ValueError("Allergen names must contain 1 to 100 characters.")
    alias = " ".join(name.replace("-", " ").replace("_", " ").split())
    return ALLERGEN_ALIASES.get(alias, name)
