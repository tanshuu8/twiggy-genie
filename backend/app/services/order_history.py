from collections import defaultdict
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app.core.exceptions import CommerceError
from app.core.identity import UserContext
from app.guardrails.context import SpendingLimit
from app.guardrails.untrusted_content import display_text
from app.models.commerce import Order, OrderEvent, OrderItem, OrderStatus
from app.schemas.catalog import Page
from app.schemas.commerce import (
    CommerceLine,
    DeliveryAddress,
    HistoryQuery,
    OrderView,
    Pricing,
    RestaurantSummary,
    TimelineEvent,
    Tracking,
)
from app.services.carts import Clock, summarize_price
from app.services.order_simulator import advance_order


def order_view(order: Order, items: list[OrderItem]) -> OrderView:
    limit = (
        SpendingLimit.model_validate(
            {
                "limit_paise": order.budget_paise,
                "comparison": order.budget_comparison or "up_to",
            }
        )
        if order.budget_paise is not None
        else None
    )
    _, budget = summarize_price(order.total_paise, limit)
    return OrderView(
        id=order.id,
        status=order.status,
        placed_at=order.placed_at,
        restaurant=RestaurantSummary(
            id=order.restaurant_id, name=display_text(order.restaurant_name)
        ),
        delivery_address=DeliveryAddress.model_validate(order.delivery_address),
        pricing=Pricing(
            subtotal_paise=order.subtotal_paise,
            delivery_paise=order.delivery_paise,
            additional_paise=order.additional_paise,
            total_paise=order.total_paise,
            currency=order.currency,
        ),
        budget=budget,
        eta_minutes=order.eta_minutes,
        items=[
            CommerceLine(
                id=item.id,
                dish_id=item.dish_id,
                name=display_text(item.name),
                quantity=item.quantity,
                unit_price_paise=item.unit_price_paise,
                line_total_paise=item.unit_price_paise * item.quantity,
                preparation_minutes=item.prep_minutes,
            )
            for item in items
        ],
    )


async def order_items(db: AsyncSession, order_ids: list[UUID]) -> dict[UUID, list[OrderItem]]:
    result: dict[UUID, list[OrderItem]] = defaultdict(list)
    if order_ids:
        for item in await db.scalars(
            select(OrderItem).where(OrderItem.order_id.in_(order_ids)).order_by(OrderItem.dish_id)
        ):
            result[item.order_id].append(item)
    return result


async def orders(db: AsyncSession, user: UserContext, params: HistoryQuery) -> Page[OrderView]:
    base = select(Order).where(Order.user_id == user.user_id)
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    page = list(
        await db.scalars(
            base.order_by(Order.placed_at.desc(), Order.id.desc())
            .offset((params.page - 1) * params.page_size)
            .limit(params.page_size)
        )
    )
    items = await order_items(db, [row.id for row in page])
    return Page(
        items=[order_view(row, items[row.id]) for row in page],
        page=params.page,
        page_size=params.page_size,
        total=total,
        total_pages=(total + params.page_size - 1) // params.page_size,
    )


async def owned_order(
    db: AsyncSession, user: UserContext, order_id: UUID, *, lock: bool = False
) -> Order:
    query = select(Order).where(Order.id == order_id, Order.user_id == user.user_id)
    order = await db.scalar(query.with_for_update() if lock else query)
    if order is None:
        raise HTTPException(404)
    return order


async def get_order(db: AsyncSession, user: UserContext, order_id: UUID) -> OrderView:
    order = await owned_order(db, user, order_id)
    return order_view(order, (await order_items(db, [order_id]))[order_id])


async def tracking(db: AsyncSession, user: UserContext, order_id: UUID) -> Tracking:
    rows = (
        await db.execute(
            select(Order, OrderEvent)
            .outerjoin(OrderEvent)
            .where(Order.id == order_id, Order.user_id == user.user_id)
            .order_by(OrderEvent.id)
        )
    ).all()
    if not rows:
        raise HTTPException(404)
    order = rows[0][0]
    return Tracking(
        order_id=order.id,
        status=order.status,
        next_transition_at=order.next_transition_at,
        events=[TimelineEvent.model_validate(event) for _, event in rows if event is not None],
    )


async def cancel(db: AsyncSession, user: UserContext, order_id: UUID, clock: Clock) -> OrderView:
    order = await owned_order(db, user, order_id, lock=True)
    now = clock()
    advance_order(db, order, now)
    if order.status not in {OrderStatus.PLACED, OrderStatus.ACCEPTED}:
        await db.commit()
        raise CommerceError(
            409, "order_not_cancellable", "Only placed or accepted orders can be cancelled."
        )
    order.status = OrderStatus.CANCELLED
    order.next_transition_at = None
    db.add(OrderEvent(order_id=order.id, status=OrderStatus.CANCELLED, occurred_at=now))
    items = (await order_items(db, [order_id]))[order_id]
    await db.commit()
    return order_view(order, items)
