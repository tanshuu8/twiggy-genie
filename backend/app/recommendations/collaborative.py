from dataclasses import dataclass

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.commerce import Order, OrderItem, OrderStatus
from app.models.identity import User


@dataclass(frozen=True, slots=True)
class Association:
    support: int
    confidence: float
    lift: float


async def associations(
    db: AsyncSession,
    anchors: set[str],
    candidates: set[str],
    min_support: int,
    min_customers: int,
) -> dict[str, Association]:
    if not anchors or not candidates:
        return {}
    # Evaluation identities and cancelled orders do not contribute to shared popularity.
    delivered = (
        select(Order.id, Order.user_id)
        .join(User, User.id == Order.user_id)
        .where(Order.status == OrderStatus.DELIVERED, User.account_type == "regular")
        .cte("delivered")
    )
    anchor_orders = (
        select(distinct(OrderItem.order_id).label("order_id"))
        .join(delivered, delivered.c.id == OrderItem.order_id)
        .where(OrderItem.dish_id.in_(anchors))
        .cte("anchor_orders")
    )
    total = await db.scalar(select(func.count()).select_from(delivered)) or 0
    anchor_count = await db.scalar(select(func.count()).select_from(anchor_orders)) or 0
    if anchor_count < min_support:
        return {}
    pair_counts = await db.execute(
        select(
            OrderItem.dish_id,
            func.count(distinct(OrderItem.order_id)),
            func.count(distinct(delivered.c.user_id)),
        )
        .join(delivered, delivered.c.id == OrderItem.order_id)
        .join(anchor_orders, anchor_orders.c.order_id == OrderItem.order_id)
        .where(OrderItem.dish_id.in_(candidates - anchors))
        .group_by(OrderItem.dish_id)
    )
    support = {
        key: count
        for key, count, users in pair_counts
        if count >= min_support and users >= min_customers
    }
    if not support:
        return {}
    counts = dict(
        (
            await db.execute(
                select(OrderItem.dish_id, func.count(distinct(OrderItem.order_id)))
                .join(delivered, delivered.c.id == OrderItem.order_id)
                .where(OrderItem.dish_id.in_(list(support)))
                .group_by(OrderItem.dish_id)
            )
        ).all()
    )
    result = {}
    for key, count in support.items():
        confidence = count / anchor_count
        lift = confidence / (counts[key] / total)
        if lift > 1:
            result[key] = Association(count, confidence, lift)
    return result
