from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.guardrails.decisions import PolicyDecision
from app.models.commerce import OrderConfirmation

HIGH_VALUE_THRESHOLD_PAISE = 200_000


class ConfirmationStage(StrEnum):
    PREVIEWED = "previewed"
    AWAITING_HIGH_VALUE_APPROVAL = "awaiting_high_value_approval"
    HIGH_VALUE_APPROVED = "high_value_approved"
    CONSUMED = "consumed"
    EXPIRED = "expired"
    STALE = "stale"


def high_value(total_paise: int) -> bool:
    return total_paise > HIGH_VALUE_THRESHOLD_PAISE


def confirmation_stage(
    confirmation: OrderConfirmation, cart_version: int, now: datetime
) -> ConfirmationStage:
    if confirmation.consumed_at is not None:
        return ConfirmationStage.CONSUMED
    if confirmation.expires_at <= now:
        return ConfirmationStage.EXPIRED
    if (
        confirmation.invalidated_at is not None
        or confirmation.cart_version != cart_version
        or confirmation.address_id is None
    ):
        return ConfirmationStage.STALE
    if confirmation.initial_confirmed_at is None:
        return ConfirmationStage.PREVIEWED
    if confirmation.approved_at is None:
        return ConfirmationStage.AWAITING_HIGH_VALUE_APPROVAL
    return ConfirmationStage.HIGH_VALUE_APPROVED


STALE_CONFIRMATION = PolicyDecision(
    "confirmation",
    "confirmation_stale",
    "The checkout details changed. Preview the cart again.",
    "preview_order",
)
EXPIRED_CONFIRMATION = PolicyDecision(
    "confirmation",
    "confirmation_expired",
    "This confirmation expired. Preview the cart again.",
    "preview_order",
)
CONFIRMATION_ERRORS = {
    ConfirmationStage.CONSUMED: PolicyDecision(
        "confirmation",
        "confirmation_consumed",
        "This confirmation was already used.",
        "preview_order",
    ),
    ConfirmationStage.EXPIRED: EXPIRED_CONFIRMATION,
    ConfirmationStage.STALE: STALE_CONFIRMATION,
}


async def invalidate_user_previews(
    db: AsyncSession, user_id: UUID, now: datetime, *, default_only: bool = False
) -> None:
    statement = update(OrderConfirmation).where(
        OrderConfirmation.user_id == user_id,
        OrderConfirmation.invalidated_at.is_(None),
        OrderConfirmation.consumed_at.is_(None),
    )
    if default_only:
        statement = statement.where(OrderConfirmation.uses_default_address)
    await db.execute(statement.values(invalidated_at=now))
