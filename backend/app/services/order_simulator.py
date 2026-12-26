import asyncio
from datetime import datetime, timedelta

from asyncpg import PostgresError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import logger
from app.models.commerce import Order, OrderEvent, OrderStatus
from app.models.identity import utc_now

TRANSITIONS = (
    OrderStatus.PLACED,
    OrderStatus.ACCEPTED,
    OrderStatus.PREPARING,
    OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.DELIVERED,
)
NEXT_INDEX = {status: index + 1 for index, status in enumerate(TRANSITIONS[:-1])}


def advance_order(db: AsyncSession, order: Order, now: datetime) -> int:
    """Advance a locked order through every transition due at this instant."""
    count = 0
    while order.next_transition_at is not None and order.next_transition_at <= now:
        index = NEXT_INDEX[OrderStatus(order.status)]
        timestamp = order.next_transition_at
        order.status = TRANSITIONS[index]
        db.add(OrderEvent(order_id=order.id, status=order.status, occurred_at=timestamp))
        order.next_transition_at = (
            order.placed_at + timedelta(seconds=order.simulation_offsets[index])
            if index < len(order.simulation_offsets)
            else None
        )
        count += 1
    return count


async def advance_due_orders(db: AsyncSession, now: datetime, limit: int = 100) -> int:
    orders = await db.scalars(
        select(Order)
        .where(Order.next_transition_at <= now)
        .order_by(Order.next_transition_at, Order.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    count = sum(advance_order(db, order, now) for order in orders)
    await db.commit()
    return count


async def run_order_simulator(
    factory: async_sessionmaker[AsyncSession],
    poll_seconds: float,
    wake: asyncio.Event | None = None,
) -> None:
    while True:
        delay = poll_seconds
        if wake is not None:
            # Clear before reading so a concurrent checkout cannot lose its wake-up.
            wake.clear()
        try:
            async with factory() as db:
                await advance_due_orders(db, utc_now())
                if wake is not None:
                    due = await db.scalar(select(func.min(Order.next_transition_at)))
                    delay = (
                        None
                        if due is None
                        else max(poll_seconds, (due - utc_now()).total_seconds())
                    )
        except (SQLAlchemyError, PostgresError, OSError) as exc:
            logger.warning("order_simulator_tick_failed", extra={"error_type": type(exc).__name__})
        if wake is None:
            await asyncio.sleep(poll_seconds)
        else:
            try:
                await asyncio.wait_for(wake.wait(), timeout=delay)
            except TimeoutError:
                pass
