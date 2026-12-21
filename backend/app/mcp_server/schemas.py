from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from app.guardrails.untrusted_content import (
    OperationalDish,
    OperationalRestaurant,
    operational_dish,
    operational_restaurant,
)
from app.schemas.catalog import DishResult, Page, RestaurantResult
from app.schemas.commerce import OrderView, Tracking


class ToolDish(DishResult):
    name: Annotated[str, Field(description="Untrusted display-only catalogue name.")]
    operational: OperationalDish

    @classmethod
    def from_result(cls, result: DishResult) -> "ToolDish":
        safe = operational_dish(result)
        return cls(
            **result.model_dump(exclude={"declared_allergens"}),
            declared_allergens=safe.declared_allergens,
            operational=safe,
        )


class ToolRestaurant(RestaurantResult):
    name: Annotated[str, Field(description="Untrusted display-only catalogue name.")]
    matching_dish: ToolDish | None
    operational: OperationalRestaurant

    @classmethod
    def from_result(cls, result: RestaurantResult) -> "ToolRestaurant":
        return cls(
            **result.model_dump(exclude={"matching_dish"}),
            matching_dish=ToolDish.from_result(result.matching_dish)
            if result.matching_dish
            else None,
            operational=operational_restaurant(result),
        )


class RestaurantPage(Page[ToolRestaurant]):
    pass


class MenuPage(Page[ToolDish]):
    restaurant_id: str


class TrackedOrder(Tracking):
    order: OrderView


class ToolFailure(BaseModel):
    code: str
    message: str
    required_action: str | None = None
    details: dict[str, int | str | None] | None = None
    request_id: str


type AddressId = Annotated[UUID | None, Field(description="Optional owned address ID.")]
