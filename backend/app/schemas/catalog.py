from datetime import time
from decimal import Decimal
from typing import Annotated, Literal, Self, get_args
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from app.core.identity import Cuisine, Diet, normalize_allergen
from app.schemas.identity import CityInput, Input, Rupees

type VegType = Literal["veg", "egg", "nonveg"]
type Sort = Literal[
    "rating_desc", "price_asc", "price_desc", "eta_asc", "distance_asc", "name_asc", "relevance"
]
type SearchMode = Literal["hybrid", "lexical", "semantic", "postgres"]
type AvailabilityStatus = Literal["open", "closed", "unknown"]
type CatalogueId = Annotated[str, StringConstraints(min_length=1, max_length=24)]


class CatalogLocation(Input):
    address_id: UUID | None = None


class CatalogQuery(CatalogLocation):
    q: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
        | None
    ) = None
    city: CityInput | None = None
    cuisine: Cuisine | None = None
    diet: Diet | None = None
    veg: bool | None = None
    jain_friendly: bool | None = None
    exclude_allergens: list[str] = Field(default_factory=list, max_length=30)
    min_price: Rupees | None = None
    max_price: Rupees | None = None
    max_price_paise: int | None = Field(default=None, ge=0, le=999_999_999_999)
    price_comparison: Literal["under", "up_to"] = "up_to"
    min_rating: Decimal | None = Field(default=None, ge=0, le=5, allow_inf_nan=False)
    min_spice: int | None = Field(default=None, ge=0, le=5)
    max_spice: int | None = Field(default=None, ge=0, le=5)
    max_eta_minutes: int | None = Field(default=None, ge=0, le=1440)
    open_now: bool | None = None
    sort_by: Sort = "rating_desc"
    search_mode: SearchMode = "hybrid"
    page: int = Field(default=1, ge=1, le=100000)
    page_size: int = Field(default=20, ge=1, le=100)

    @field_validator("exclude_allergens")
    @classmethod
    def normalize_exclusions(cls, values: list[str]) -> list[str]:
        names = [normalize_allergen(part) for value in values for part in value.split(",")]
        if len(names) > 30:
            raise ValueError("At most 30 allergen exclusions are allowed")
        return sorted(set(names))

    @field_validator("cuisine", mode="before")
    @classmethod
    def normalize_cuisine(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        key = " ".join(value.casefold().split())
        return next((name for name in get_args(Cuisine.__value__) if name.casefold() == key), value)

    @model_validator(mode="after")
    def validate_ranges(self) -> Self:
        if (
            self.min_price is not None
            and self.max_price is not None
            and self.min_price > self.max_price
        ):
            raise ValueError("min_price must not exceed max_price")
        if (
            self.min_spice is not None
            and self.max_spice is not None
            and self.min_spice > self.max_spice
        ):
            raise ValueError("min_spice must not exceed max_spice")
        return self


class Availability(BaseModel):
    status: AvailabilityStatus
    is_orderable: bool
    opens_at: time | None
    closes_at: time | None
    timezone: Literal["Asia/Kolkata"] = "Asia/Kolkata"


class DishResult(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int
    price_paise: int
    price: Decimal
    rating: float
    declared_allergens: list[str] | None
    preparation_minutes: int
    distance_km: float | None
    travel_minutes: int | None
    eta_minutes: int | None
    availability: Availability


class RestaurantResult(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    latitude: float
    longitude: float
    availability: Availability
    eligible_dish_count: int
    min_eligible_price: Decimal | None
    max_eligible_price: Decimal | None = None
    distance_km: float | None = None
    matching_dish: DishResult | None


class Page[T](BaseModel):
    items: list[T]
    page: int
    page_size: int
    total: int
    total_pages: int


class DishSearchPage(Page[DishResult]):
    retrieval_mode: SearchMode = "postgres"
