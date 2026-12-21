import json
import re
import secrets
from datetime import UTC, timedelta
from hashlib import sha256
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app.core.config import Settings
from app.core.exceptions import CommerceError
from app.core.identity import UserContext
from app.models.catalog import Dish, Restaurant
from app.models.commerce import (
    Cart,
    CartItem,
    Order,
    OrderConfirmation,
    OrderEvent,
    OrderItem,
    OrderStatus,
)
from app.schemas.commerce import DeliveryAddress, HighValueApproval, OrderPreview, OrderView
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
from app.services.order_history import order_view

HIGH_VALUE_THRESHOLD_PAISE = 200_000
CONFIRMATION_FORMAT = re.compile(r"oc_[A-Za-z0-9_-]{43}")
APPROVAL_FORMAT = re.compile(r"oa_[A-Za-z0-9_-]{43}")


def high_value(total_paise: int) -> bool:
    return total_paise > HIGH_VALUE_THRESHOLD_PAISE


async def locked_quote(
    db: AsyncSession,
    user: UserContext,
    cart: Cart,
    address_id: UUID | None,
    clock: Clock,
    speed: float,
) -> CartSnapshot:
    plan = item_plan(await items_in_cart(db, cart))
    if not plan or cart.restaurant_id is None:
        raise CommerceError(409, "empty_cart", "Add an eligible dish before checkout.")
    # Imports lock restaurants before dishes. Hold matching share locks through placement.
    await db.execute(
        select(Restaurant.id).where(Restaurant.id == cart.restaurant_id).with_for_update(read=True)
    )
    await db.execute(
        select(Dish.id)
        .where(Dish.id.in_([dish for dish, _ in plan.values()]))
        .order_by(Dish.id)
        .with_for_update(read=True)
    )
    quote = await snapshot(db, user, cart, plan, address_id, clock(), speed, validate=True)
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
    db: AsyncSession, user: UserContext, address_id: UUID | None, clock: Clock, settings: Settings
) -> OrderPreview:
    cart = await owner_cart(db, user, lock=True)
    if cart is None:
        raise CommerceError(409, "empty_cart", "Add an eligible dish before checkout.")
    quote = await locked_quote(db, user, cart, address_id, clock, settings.delivery_speed_kmph)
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
    )


async def confirmed_quote(
    db: AsyncSession,
    user: UserContext,
    raw: str,
    clock: Clock,
    settings: Settings,
) -> tuple[Cart, OrderConfirmation, CartSnapshot]:
    if not CONFIRMATION_FORMAT.fullmatch(raw):
        raise HTTPException(404)
    cart = await owner_cart(db, user, lock=True)
    if cart is None:
        raise HTTPException(404)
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
        raise HTTPException(404)
    if confirmation.consumed_at is not None:
        raise CommerceError(409, "confirmation_consumed", "This confirmation was already used.")
    if confirmation.expires_at <= clock():
        raise CommerceError(
            409, "confirmation_expired", "This confirmation expired. Preview the cart again."
        )
    stale = CommerceError(
        409, "confirmation_stale", "The checkout details changed. Preview the cart again."
    )
    if confirmation.invalidated_at is not None or cart.version != confirmation.cart_version:
        raise stale
    if confirmation.address_id is None:
        raise stale
    address_id = None if confirmation.uses_default_address else confirmation.address_id
    quote = await locked_quote(db, user, cart, address_id, clock, settings.delivery_speed_kmph)
    if not secrets.compare_digest(quote_digest(quote, user), confirmation.quote_digest):
        raise stale
    if confirmation.expires_at <= clock():
        raise CommerceError(
            409, "confirmation_expired", "This confirmation expired. Preview the cart again."
        )
    if quote.view.budget.status == "over_budget":
        raise CommerceError(
            409,
            "budget_exceeded",
            "Revise the budget explicitly or update the cart, then preview again.",
        )
    return cart, confirmation, quote


async def approve_high_value(
    db: AsyncSession,
    user: UserContext,
    raw: str,
    expected_total: int,
    clock: Clock,
    settings: Settings,
) -> HighValueApproval:
    _, confirmation, quote = await confirmed_quote(db, user, raw, clock, settings)
    total = quote.view.pricing.total_paise
    if not high_value(total):
        raise CommerceError(
            409, "approval_not_required", "This total does not require additional approval."
        )
    if expected_total != total:
        raise CommerceError(409, "approval_total_mismatch", "Approve the displayed server total.")
    if confirmation.approved_at is not None:
        raise CommerceError(
            409, "approval_already_issued", "Additional approval was already issued."
        )
    now = clock()
    if confirmation.expires_at <= now:
        raise CommerceError(
            409, "confirmation_expired", "This confirmation expired. Preview the cart again."
        )
    approval = "oa_" + secrets.token_urlsafe(32)
    confirmation.approval_digest = token_digest(approval)
    confirmation.approved_at = now
    await db.commit()
    return HighValueApproval(approval_id=approval, expires_at=confirmation.expires_at)


async def place_order(
    db: AsyncSession,
    user: UserContext,
    raw: str,
    approval: str | None,
    clock: Clock,
    settings: Settings,
) -> OrderView:
    cart, confirmation, quote = await confirmed_quote(db, user, raw, clock, settings)
    pricing = quote.view.pricing
    if high_value(pricing.total_paise) and (
        confirmation.approval_digest is None
        or approval is None
        or not APPROVAL_FORMAT.fullmatch(approval)
        or not secrets.compare_digest(token_digest(approval), confirmation.approval_digest)
    ):
        raise CommerceError(
            409, "additional_approval_required", "Complete the separate high-value approval."
        )
    assert quote.address is not None and quote.view.restaurant is not None
    now = clock()
    if confirmation.expires_at <= now:
        raise CommerceError(
            409, "confirmation_expired", "This confirmation expired. Preview the cart again."
        )
    restaurant = quote.view.restaurant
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
    cart.version += 1
    await invalidate_previews(db, cart, now)
    await db.commit()
    return order_view(order, lines)
