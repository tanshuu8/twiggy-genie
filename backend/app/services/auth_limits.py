from datetime import UTC, datetime, timedelta
from hashlib import sha256

from sqlalchemy import case, func, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app.models.identity import AuthRateLimit, utc_now


async def enforce_rate_limit(
    db: AsyncSession, window_seconds: int, buckets: tuple[tuple[str, int], ...]
) -> None:
    now = utc_now()
    window = int(now.timestamp()) // window_seconds * window_seconds
    window_start = datetime.fromtimestamp(window, UTC)
    allowed = True
    for bucket, limit in buckets:
        key = sha256(bucket.encode()).digest()
        previous_window = AuthRateLimit.window_start < window_start
        count = await db.scalar(
            insert(AuthRateLimit)
            .values(key=key, window_start=window_start, attempts=1)
            .on_conflict_do_update(
                index_elements=[AuthRateLimit.key],
                set_={
                    # A delayed request can acquire the row after the next window starts.
                    "window_start": func.greatest(AuthRateLimit.window_start, window_start),
                    "attempts": case((previous_window, 1), else_=AuthRateLimit.attempts + 1),
                },
                where=or_(previous_window, AuthRateLimit.attempts < limit),
            )
            .returning(AuthRateLimit.attempts)
        )
        allowed = allowed and count is not None
    await db.commit()
    if not allowed:
        finished_at = utc_now()
        active_window = max(window, int(finished_at.timestamp()) // window_seconds * window_seconds)
        retry_after = (
            datetime.fromtimestamp(active_window, UTC)
            + timedelta(seconds=window_seconds)
            - finished_at
        )
        raise HTTPException(429, headers={"Retry-After": str(int(retry_after.total_seconds()) + 1)})
