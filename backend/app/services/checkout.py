import json
import re
import secrets
from datetime import UTC, timedelta
from hashlib import sha256
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import CommerceError
from app.core.identity import UserContext
from app.guardrails.confirmation import (
    CONFIRMATION_ERRORS,
    EXPIRED_CONFIRMATION,
    STALE_CONFIRMATION,
    ConfirmationStage,
    confirmation_stage,
    high_value,
)
from app.guardrails.context import RequestConstraints
from app.guardrails.decisions import PolicyDecision
from app.guardrails.policy_engine import delivery_decision
from app.models.catalog import Restaurant
from app.models.commerce import (
    Cart,
    CartItem,
    Order,
    OrderConfirmation,
    OrderEvent,
    OrderItem,
    OrderStatus,
)
from app.schemas.commerce import (
    DeliveryAddress,
    HighValueApproval,
    HighValueWarning,
    OrderPreview,
    OrderView,
)
from app.services.accounts import token_digest
from app.services.carts import (
    CartSnapshot,
    Clock,
    invalidate_previews,
    item_plan,
    items_in_cart,
    owner_cart,
    snapshot,
)
from app.services.catalog_rules import availability_status, current_opening_start
from app.services.order_history import order_view

CONFIRMATION_FORMAT = re.compile(r"oc_[A-Za-z0-9_-]{43}")
WARNING_FORMAT = re.compile(r"ow_[A-Za-z0-9_-]{43}")
APPROVAL_FORMAT = re.compile(r"oa_[A-Za-z0-9_-]{43}")


NOT_FOUND = PolicyDecision(
    "confirmation",
    "not_found",
    "Not Found",
    "preview_order",
    status=404,
)
ADDITIONAL_APPROVAL = PolicyDecision(
    "confirmation",
    "additional_approval_required",
    "Complete the separate high-value approval.",
    "approve_high_value",
)


async def locked_quote(
    db: AsyncSession,
    user: UserContext,
    cart: Cart,
    address_id: UUID | None,
    clock: Clock,
    speed: float,
    operation: str,
) -> CartSnapshot:
    plan = item_plan(await items_in_cart(db, cart))
    if not plan or cart.restaurant_id is None:
        raise CommerceError(409, "empty_cart", "Add an eligible dish before checkout.")
    quote = await snapshot(db, user, cart, plan, address_id, clock, speed, operation=operation)
    if quote.address is None:
        raise CommerceError(409, "delivery_address_required", "Choose an owned delivery address.")
    return quote


def quote_digest(quote: CartSnapshot, user: UserContext) -> bytes:
    assert quote.address is not None
    bound = {
        "user_id": str(user.user_id),
        "cart": quote.view.model_dump(mode="json"),
        "address": DeliveryAddress.model_validate(quote.address).model_dump(mode="json"),
        "address_updated_at": quote.address.updated_at.astimezone(UTC).isoformat(),
        "dish_policy_versions": quote.dish_policy_versions,
        "restaurant_policy_version": quote.restaurant_policy_version,
        "opening_start": quote.opening_start.isoformat() if quote.opening_start else None,
        "profile": {
            "city": quote.profile.city,
            "diet": quote.profile.diet,
            "budget": str(quote.profile.budget),
            "allergens": sorted(quote.profile.allergens),
        },
    }
    payload = json.dumps(bound, sort_keys=True, separators=(",", ":")).encode()
    return sha256(payload).digest()


async def preview_order(
    db: AsyncSession,
    user: UserContext,
    address_id: UUID | None,
    clock: Clock,
    settings: Settings,
    constraints: RequestConstraints | None = None,
) -> OrderPreview:
    cart = await owner_cart(db, user, lock=True)
    if cart is None:
        raise CommerceError(409, "empty_cart", "Add an eligible dish before checkout.")
    previous = RequestConstraints.model_validate(cart.policy_constraints)
    proposed = previous.narrowed(constraints)
    if proposed != previous:
        cart.policy_constraints = proposed.model_dump(mode="json", exclude_defaults=True)
        cart.version += 1
        await invalidate_previews(db, cart, clock())
    quote = await locked_quote(
        db,
        user,
        cart,
        address_id,
        clock,
        settings.delivery_speed_kmph,
        "preview_order",
    )
    assert quote.address is not None and quote.view.restaurant is not None
    raw = "oc_" + secrets.token_urlsafe(32)
    expires = clock() + timedelta(seconds=settings.order_confirmation_ttl_seconds)
    db.add(
        OrderConfirmation(
            user_id=user.user_id,
            cart_id=cart.id,
            cart_version=cart.version,
            address_id=quote.address.id,
            uses_default_address=address_id is None,
            token_digest=token_digest(raw),
            quote_digest=quote_digest(quote, user),
            expires_at=expires,
        )
    )
    await db.commit()
    return OrderPreview(
        confirmation_id=raw,
        cart_version=cart.version,
        restaurant=quote.view.restaurant,
        items=quote.view.items,
        pricing=quote.view.pricing,
        budget=quote.view.budget,
        delivery_address=DeliveryAddress.model_validate(quote.address),
        eta_minutes=quote.view.eta_minutes,
        expires_at=expires,
        additional_confirmation_required=high_value(quote.view.pricing.total_paise),
        constraints=quote.view.constraints,
    )


async def confirmed_quote(
    db: AsyncSession,
    user: UserContext,
    raw: str | None,
    clock: Clock,
    settings: Settings,
    operation: str,
) -> tuple[Cart, OrderConfirmation, CartSnapshot, ConfirmationStage]:
    if raw is None:
        PolicyDecision(
            "confirmation",
            "confirmation_required",
            "Preview the cart and confirm the order.",
            "preview_order",
            status=422,
        ).enforce(operation)
    assert raw is not None
    if not CONFIRMATION_FORMAT.fullmatch(raw):
        NOT_FOUND.enforce(operation)
    cart = await owner_cart(db, user, lock=True)
    if cart is None:
        NOT_FOUND.enforce(operation)
    assert cart is not None
    confirmation = await db.scalar(
        select(OrderConfirmation)
        .where(
            OrderConfirmation.user_id == user.user_id,
            OrderConfirmation.cart_id == cart.id,
            OrderConfirmation.token_digest == token_digest(raw),
        )
        .with_for_update()
    )
    if confirmation is None:
        NOT_FOUND.enforce(operation)
    assert confirmation is not None
    stage = confirmation_stage(confirmation, cart.version, clock())
    if stage in CONFIRMATION_ERRORS:
        CONFIRMATION_ERRORS[stage].enforce(operation)
    address_id = None if confirmation.uses_default_address else confirmation.address_id
    quote = await locked_quote(
        db, user, cart, address_id, clock, settings.delivery_speed_kmph, operation
    )
    assert quote.address is not None
    if not secrets.compare_digest(quote_digest(quote, user), confirmation.quote_digest):
        STALE_CONFIRMATION.enforce(operation)
    return cart, confirmation, quote, stage


def high_value_total(quote: CartSnapshot, expected_total: int, operation: str) -> int:
    total = quote.view.pricing.total_paise
    if not high_value(total):
        PolicyDecision(
            "confirmation",
            "approval_not_required",
            "This total does not require additional approval.",
            "place_order",
        ).enforce(operation)
    if expected_total != total:
        PolicyDecision(
            "confirmation",
            "approval_total_mismatch",
            "Approve the displayed server total.",
            "review_order_total",
        ).enforce(operation)
    return total


async def confirm_initial(
    db: AsyncSession,
    user: UserContext,
    raw: str | None,
    expected_total: int,
    clock: Clock,
    settings: Settings,
) -> HighValueWarning:
    operation = "confirm_initial"
    _, confirmation, quote, stage = await confirmed_quote(db, user, raw, clock, settings, operation)
    total = high_value_total(quote, expected_total, operation)
    now = clock()
    if confirmation.expires_at <= now:
        EXPIRED_CONFIRMATION.enforce(operation)
    if stage != ConfirmationStage.PREVIEWED:
        PolicyDecision(
            "confirmation",
            "initial_confirmation_already_recorded",
            "Initial confirmation was already recorded. Preview again if the warning was lost.",
            "review_high_value_warning",
        ).enforce(operation)
    warning = "ow_" + secrets.token_urlsafe(32)
    confirmation.initial_confirmed_at = now
    confirmation.warning_digest = token_digest(warning)
    PolicyDecision("confirmation").enforce(operation)
    await db.commit()
    return HighValueWarning(
        total_paise=total, expires_at=confirmation.expires_at, warning_id=warning
    )


async def approve_high_value(
    db: AsyncSession,
    user: UserContext,
    raw: str | None,
    expected_total: int,
    warning: str | None,
    clock: Clock,
    settings: Settings,
) -> HighValueApproval:
    operation = "approve_high_value"
    _, confirmation, quote, stage = await confirmed_quote(db, user, raw, clock, settings, operation)
    high_value_total(quote, expected_total, operation)
    if stage == ConfirmationStage.PREVIEWED:
        PolicyDecision(
            "confirmation",
            "initial_confirmation_required",
            "Confirm the order before approving the high-value warning.",
            "confirm_order",
        ).enforce(operation)
    if stage == ConfirmationStage.HIGH_VALUE_APPROVED:
        PolicyDecision(
            "confirmation",
            "approval_already_issued",
            "Additional approval was already issued.",
            "place_order",
        ).enforce(operation)
    if (
        warning is None
        or not WARNING_FORMAT.fullmatch(warning)
        or confirmation.warning_digest is None
        or not secrets.compare_digest(token_digest(warning), confirmation.warning_digest)
    ):
        PolicyDecision(
            "confirmation",
            "high_value_warning_required",
            "Review the warning issued after initial confirmation.",
            "review_high_value_warning",
        ).enforce(operation)
    now = clock()
    if confirmation.expires_at <= now:
        EXPIRED_CONFIRMATION.enforce(operation)
    approval = "oa_" + secrets.token_urlsafe(32)
    confirmation.approval_digest = token_digest(approval)
    confirmation.approved_at = now
    PolicyDecision("confirmation").enforce(operation)
    await db.commit()
    return HighValueApproval(approval_id=approval, expires_at=confirmation.expires_at)


async def place_order(
    db: AsyncSession,
    user: UserContext,
    raw: str | None,
    approval: str | None,
    clock: Clock,
    settings: Settings,
) -> OrderView:
    operation = "place_order"
    cart, confirmation, quote, stage = await confirmed_quote(
        db, user, raw, clock, settings, operation
    )
    pricing = quote.view.pricing
    if high_value(pricing.total_paise) and (
        stage != ConfirmationStage.HIGH_VALUE_APPROVED
        or confirmation.approval_digest is None
        or approval is None
        or not APPROVAL_FORMAT.fullmatch(approval)
        or not secrets.compare_digest(token_digest(approval), confirmation.approval_digest)
    ):
        ADDITIONAL_APPROVAL.enforce(operation)
    assert quote.address is not None and quote.view.restaurant is not None
    now = clock()
    if confirmation.expires_at <= now:
        EXPIRED_CONFIRMATION.enforce(operation)
    restaurant = quote.view.restaurant
    status, opens_at = (
        await db.execute(
            select(availability_status(now), Restaurant.opens_at).where(
                Restaurant.id == restaurant.id
            )
        )
    ).one()
    delivery_decision(status, quote.address.city, restaurant.city).enforce(operation)
    if opens_at is None or current_opening_start(now, opens_at) != quote.opening_start:
        STALE_CONFIRMATION.enforce(operation)
    offsets = settings.order_simulation_offsets
    order = Order(
        user_id=user.user_id,
        cart_id=cart.id,
        cart_version=cart.version,
        confirmation_id=confirmation.id,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        delivery_address=DeliveryAddress.model_validate(quote.address).model_dump(mode="json"),
        **pricing.model_dump(),
        budget_paise=quote.view.budget.budget_paise,
        budget_comparison=quote.view.budget.comparison,
        eta_minutes=quote.view.eta_minutes,
        status=OrderStatus.PLACED,
        placed_at=now,
        next_transition_at=now + timedelta(seconds=offsets[0]),
        simulation_offsets=list(offsets),
    )
    db.add(order)
    await db.flush()
    lines = [
        OrderItem(
            order_id=order.id,
            dish_id=item.dish_id,
            name=item.name,
            quantity=item.quantity,
            unit_price_paise=item.unit_price_paise,
            prep_minutes=item.preparation_minutes,
        )
        for item in quote.view.items
    ]
    db.add_all(lines)
    db.add(OrderEvent(order_id=order.id, status=OrderStatus.PLACED, occurred_at=now))
    confirmation.consumed_at = now
    await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.policy_constraints = {}
    cart.budget_revision = None
    cart.version += 1
    await invalidate_previews(db, cart, now)
    await db.commit()
    if wake := db.info.get("order_wake"):
        wake.set()
    PolicyDecision("confirmation").enforce(operation)
    return order_view(order, lines)
