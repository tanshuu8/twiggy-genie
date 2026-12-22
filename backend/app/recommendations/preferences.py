from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from statistics import median_low
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identity import UserContext
from app.models.catalog import Dish, Restaurant
from app.models.commerce import Order, OrderItem, OrderStatus


@dataclass(slots=True)
class Preferences:
    orders: int = 0
    dishes: Counter[str] = field(default_factory=Counter)
    restaurants: Counter[str] = field(default_factory=Counter)
    cuisines: Counter[str] = field(default_factory=Counter)
    spices: Counter[int] = field(default_factory=Counter)
    typical_paise: int | None = None
    latest_id: UUID | None = None
    latest_at: datetime | None = None
    latest_items: dict[str, int] = field(default_factory=dict)


async def preferences(
    db: AsyncSession, user: UserContext, now: datetime, limit: int
) -> Preferences:
    orders = list(
        await db.scalars(
            select(Order)
            .where(Order.user_id == user.user_id, Order.status == OrderStatus.DELIVERED)
            .order_by(Order.placed_at.desc(), Order.id)
            .limit(limit)
        )
    )
    result = Preferences(orders=len(orders))
    if not orders:
        return result
    by_id = {order.id: order for order in orders}
    result.typical_paise = median_low([order.total_paise for order in orders])
    result.latest_id, result.latest_at = orders[0].id, orders[0].placed_at
    for order in orders:
        days = max(0, (now - order.placed_at).total_seconds() / 86400)
        result.restaurants[order.restaurant_id] += 1 / (1 + days / 30)
    seen_cuisines: set[tuple[UUID, str]] = set()
    for item, dish, cuisine in await db.execute(
        select(OrderItem, Dish, Restaurant.cuisine)
        .join(Dish, Dish.id == OrderItem.dish_id)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(OrderItem.order_id.in_(list(by_id)))
        .order_by(OrderItem.order_id, OrderItem.dish_id)
    ):
        order = by_id[item.order_id]
        days = max(0, (now - order.placed_at).total_seconds() / 86400)
        weight = 1 / (1 + days / 30)
        result.dishes[dish.id] += weight
        result.spices[dish.spice_level] += weight
        if (order.id, cuisine) not in seen_cuisines:
            result.cuisines[cuisine] += weight
            seen_cuisines.add((order.id, cuisine))
        if order.id == result.latest_id:
            result.latest_items[dish.id] = item.quantity
    return result
