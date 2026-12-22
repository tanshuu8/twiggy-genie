from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.catalog import DishResult, Page

type MealPeriod = Literal["breakfast", "lunch", "evening_snacks", "dinner", "late_night"]


class Recommendation(BaseModel):
    dish: DishResult
    restaurant_name: str
    cuisine: str
    reasons: list[str]
    kind: Literal["contextual", "similar", "cart_addition", "reorder"]


class RecommendationPage(Page[Recommendation]):
    period: MealPeriod
    collaborative_available: bool = False


class UsualOrder(BaseModel):
    completed_orders: int
    typical_order_value_paise: int | None
    favourite_restaurant_ids: list[str]
    preferred_cuisines: list[str]
    preferred_spice_level: int | None
    most_recent_order_id: UUID | None
    most_recent_order_at: datetime | None
    most_recent_order_reorderable: bool = False
    suggestions: list[Recommendation]
