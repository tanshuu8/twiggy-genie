import asyncio
from collections.abc import AsyncIterator
from time import monotonic
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.identity import UserContext
from app.models.commerce import OrderStatus
from app.schemas.commerce import Tracking
from app.services.order_history import tracking

TERMINAL = {OrderStatus.DELIVERED, OrderStatus.CANCELLED}


def frames(snapshot: Tracking, cursor: str | None) -> list[str]:
    ids = [str(event.id) for event in snapshot.events]
    start = ids.index(cursor) + 1 if cursor in ids else 0
    if not cursor or cursor not in ids or start == len(ids):
        updates = [snapshot]
    else:
        updates = [
            snapshot.model_copy(
                update={
                    "events": snapshot.events[: index + 1],
                    "status": snapshot.events[index].status,
                    "next_transition_at": None,
                }
            )
            for index in range(start, len(ids) - 1)
        ] + [snapshot]
    return [
        (f"id: {update.events[-1].id}\n" if update.events else "")
        + f"event: tracking\ndata: {update.model_dump_json()}\n\n"
        for update in updates
    ]


async def stream(
    sessions: async_sessionmaker[AsyncSession],
    user: UserContext,
    order_id: UUID,
    snapshot: Tracking,
    cursor: str | None,
) -> AsyncIterator[str]:
    deadline = monotonic() + 60
    heartbeat = monotonic() + 12
    yield "retry: 1500\n\n"
    while True:
        for frame in frames(snapshot, cursor):
            yield frame
        cursor = str(snapshot.events[-1].id) if snapshot.events else None
        if snapshot.status in TERMINAL:
            return
        while monotonic() < deadline:
            # Each read releases its connection before the next wait.
            await asyncio.sleep(2)
            async with sessions() as db:
                snapshot = await tracking(db, user, order_id)
            newest = str(snapshot.events[-1].id) if snapshot.events else None
            if newest != cursor:
                break
            if monotonic() >= heartbeat:
                yield ": keep-alive\n\n"
                heartbeat = monotonic() + 12
        else:
            return
