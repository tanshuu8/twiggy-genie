from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Integer, cast, null, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app.core.exceptions import CommerceError
from app.core.identity import UserContext
from app.models.catalog import Dish, Restaurant
from app.models.commerce import Cart, CartItem, OrderConfirmation
from app.models.identity import Address
from app.schemas.commerce import BudgetStatus, CartRestaurant, CartView, CommerceLine, Pricing
from app.schemas.identity import ProfileResponse
from app.services.addresses import default_address, read_address
from app.services.catalog_rules import (
    allergen_eligibility,
    availability_status,
    diet_eligibility,
    haversine_km,
    travel_minutes,
)
from app.services.profiles import lock_user, read_profile, to_paise

type Clock = Callable[[], datetime]
type Plan = dict[UUID, tuple[str, int]]


@dataclass(frozen=True, slots=True)
class CartSnapshot:
    view: CartView
    profile: ProfileResponse
    address: Address | None


def summarize_price(subtotal: int, limit: int | None) -> tuple[Pricing, BudgetStatus]:
    pricing = Pricing(
        subtotal_paise=subtotal,
        delivery_paise=0,
        additional_paise=0,
        total_paise=subtotal,
    )
    status = "not_set" if limit is None else "over_budget" if subtotal > limit else "within_budget"
    budget = BudgetStatus(
        status=status,
        budget_paise=limit,
        remaining_paise=None if limit is None else limit - subtotal,
    )
    return pricing, budget


async def owner_cart(
    db: AsyncSession, user: UserContext, *, lock: bool = False, create: bool = False
) -> Cart | None:
    if lock:
        await lock_user(db, user.user_id)
    query = select(Cart).where(Cart.user_id == user.user_id)
    cart = await db.scalar(query.with_for_update() if lock else query)
    if cart is None and create:
        cart = Cart(user_id=user.user_id)
        db.add(cart)
        await db.flush()
    return cart


async def items_in_cart(db: AsyncSession, cart: Cart | None) -> dict[UUID, CartItem]:
    if cart is None:
        return {}
    rows = await db.scalars(
        select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.id)
    )
    return {row.id: row for row in rows}


def item_plan(items: dict[UUID, CartItem]) -> Plan:
    return {item_id: (item.dish_id, item.quantity) for item_id, item in items.items()}


async def snapshot(
    db: AsyncSession,
    user: UserContext,
    cart: Cart | None,
    plan: Plan,
    address_id: UUID | None,
    now: datetime,
    speed: float,
    *,
    validate: bool = False,
) -> CartSnapshot:
    profile = await read_profile(db, user)
    address = (
        await read_address(db, user, address_id)
        if address_id is not None
        else await default_address(db, user)
    )
    limit = to_paise(profile.budget) if profile.budget is not None else None
    lines: list[CommerceLine] = []
    restaurant = None
    eta = None
    if plan:
        ids = {dish_id for dish_id, _ in plan.values()}
        eligibility = diet_eligibility(profile.diet) & allergen_eligibility(set(profile.allergens))
        found = {
            row.id: (row, eligible)
            for row, eligible in await db.execute(select(Dish, eligibility).where(Dish.id.in_(ids)))
        }
        if found.keys() != ids:
            raise HTTPException(404)
        restaurants = {dish.restaurant_id for dish, _ in found.values()}
        if len(restaurants) != 1:
            raise CommerceError(
                409, "different_restaurant", "A cart can contain dishes from one restaurant."
            )
        restaurant_id = next(iter(restaurants))
        hours = availability_status(now)
        travel = cast(null(), Integer)
        if address and address.latitude is not None and address.longitude is not None:
            travel = travel_minutes(
                haversine_km(
                    Restaurant.latitude, Restaurant.longitude, address.latitude, address.longitude
                ),
                speed,
            )
        place, status, minutes = (
            await db.execute(
                select(Restaurant, hours, travel).where(Restaurant.id == restaurant_id)
            )
        ).one()
        restaurant = CartRestaurant(
            id=place.id,
            name=place.name,
            city=place.city,
            availability=status,
        )
        city = address.city if address is not None else profile.city
        if validate:
            if status != "open":
                raise CommerceError(409, "restaurant_unavailable", "The restaurant is unavailable.")
            if city != place.city:
                raise CommerceError(
                    409,
                    "delivery_city_mismatch",
                    "Choose a delivery location in the restaurant's city.",
                )
            if profile.diet is None or not all(eligible for _, eligible in found.values()):
                raise CommerceError(
                    409,
                    "dish_ineligible",
                    "Review your profile and the dishes' dietary and allergen eligibility.",
                )
        for item_id, (dish_id, quantity) in plan.items():
            dish = found[dish_id][0]
            lines.append(
                CommerceLine(
                    id=item_id,
                    dish_id=dish_id,
                    name=dish.name,
                    quantity=quantity,
                    unit_price_paise=dish.price_paise,
                    line_total_paise=dish.price_paise * quantity,
                    preparation_minutes=dish.prep_minutes,
                )
            )
        # Treat preparation as parallel in this simulator; add the slowest line to travel.
        if status == "open" and city == place.city and minutes is not None:
            eta = max(line.preparation_minutes for line in lines) + minutes
    lines.sort(key=lambda line: line.dish_id)
    pricing, budget = summarize_price(sum(line.line_total_paise for line in lines), limit)
    return CartSnapshot(
        CartView(
            id=cart.id if cart else None,
            version=cart.version if cart else 0,
            restaurant=restaurant,
            items=lines,
            pricing=pricing,
            budget=budget,
            eta_minutes=eta,
        ),
        profile,
        address,
    )


async def invalidate_previews(db: AsyncSession, cart: Cart, now: datetime) -> None:
    await db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.cart_id == cart.id,
            OrderConfirmation.invalidated_at.is_(None),
            OrderConfirmation.consumed_at.is_(None),
            OrderConfirmation.expires_at > now,
        )
        .values(invalidated_at=now)
    )


async def view_cart(
    db: AsyncSession, user: UserContext, address_id: UUID | None, clock: Clock, speed: float
) -> CartView:
    cart = await owner_cart(db, user)
    plan = item_plan(await items_in_cart(db, cart))
    return (await snapshot(db, user, cart, plan, address_id, clock(), speed)).view


@dataclass(frozen=True, slots=True)
class CartOperation:
    item_id: UUID | None = None
    dish_id: str | None = None
    quantity: int | None = None
    remove: bool = False
    clear: bool = False


def apply_edit(plan: Plan, operation: CartOperation) -> None:
    item_id, dish_id, quantity = operation.item_id, operation.dish_id, operation.quantity
    if operation.clear:
        plan.clear()
        return
    if item_id is not None and item_id not in plan:
        raise HTTPException(404)
    if operation.remove and item_id is not None:
        del plan[item_id]
        return
    if item_id is None:
        assert dish_id is not None and quantity is not None
        existing = next((key for key, (dish, _) in plan.items() if dish == dish_id), None)
        if existing is not None:
            quantity += plan[existing][1]
        plan[existing or uuid4()] = (dish_id, quantity)
    else:
        previous_dish, previous_quantity = plan[item_id]
        new_dish = dish_id or previous_dish
        target = next(
            (key for key, (dish, _) in plan.items() if key != item_id and dish == new_dish),
            None,
        )
        new_quantity = previous_quantity if quantity is None else quantity
        if target is not None:
            plan[target] = (new_dish, plan[target][1] + new_quantity)
            del plan[item_id]
        else:
            plan[item_id] = (new_dish, new_quantity)
    if any(not 1 <= count <= 99 for _, count in plan.values()):
        raise CommerceError(422, "invalid_quantity", "Each cart line must contain 1 to 99 items.")


async def edit_cart(
    db: AsyncSession,
    user: UserContext,
    operation: CartOperation,
    address_id: UUID | None,
    clock: Clock,
    speed: float,
) -> CartView:
    cart = await owner_cart(db, user, lock=True, create=True)
    assert cart is not None
    original = await items_in_cart(db, cart)
    plan = item_plan(original)
    apply_edit(plan, operation)
    now = clock()
    view = (
        await snapshot(
            db,
            user,
            cart,
            plan,
            address_id,
            now,
            speed,
            validate=not (operation.remove or operation.clear),
        )
    ).view
    for item_id, row in original.items():
        if item_id not in plan:
            await db.delete(row)
    for item_id, (dish_id, quantity) in plan.items():
        row = original.get(item_id)
        if row is None:
            db.add(CartItem(id=item_id, cart_id=cart.id, dish_id=dish_id, quantity=quantity))
        else:
            row.dish_id, row.quantity = dish_id, quantity
    cart.restaurant_id = view.restaurant.id if view.restaurant else None
    cart.version += 1
    await invalidate_previews(db, cart, now)
    await db.commit()
    return view.model_copy(update={"version": cart.version})
