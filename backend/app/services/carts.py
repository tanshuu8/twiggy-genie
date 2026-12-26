from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Integer, cast, null, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app.core.exceptions import CommerceError
from app.core.identity import UserContext
from app.guardrails.context import (
    BudgetRevision,
    RequestConstraints,
    SpendingLimit,
    merge_allergens,
    narrow_diet,
    tighter,
)
from app.guardrails.decisions import PolicyDecision
from app.guardrails.policy_engine import (
    allergen_checks,
    budget_decision,
    delivery_decision,
    diet_eligibility,
    dish_decision,
)
from app.guardrails.untrusted_content import display_text
from app.models.catalog import Dish, Restaurant
from app.models.commerce import Cart, CartItem, OrderConfirmation
from app.models.identity import Address
from app.schemas.commerce import (
    BudgetRevisionRequest,
    BudgetStatus,
    CartRestaurant,
    CartView,
    CommerceLine,
    Pricing,
)
from app.schemas.identity import ProfileResponse
from app.services.addresses import default_address, read_address
from app.services.catalog_rules import (
    availability_status,
    current_opening_start,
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
    dish_policy_versions: dict[str, int]
    restaurant_policy_version: int | None
    opening_start: datetime | None


def summarize_price(subtotal: int, limit: SpendingLimit | None) -> tuple[Pricing, BudgetStatus]:
    pricing = Pricing(
        subtotal_paise=subtotal,
        delivery_paise=0,
        additional_paise=0,
        total_paise=subtotal,
    )
    decision = budget_decision(pricing.total_paise, limit)
    status = "not_set" if limit is None else "within_budget" if decision.allowed else "over_budget"
    budget = BudgetStatus(
        status=status,
        budget_paise=limit.limit_paise if limit else None,
        remaining_paise=None if limit is None else limit.maximum_paise - pricing.total_paise,
        comparison=limit.comparison if limit else None,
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
    clock: Clock,
    speed: float,
    *,
    operation: str | None = None,
    constraints: RequestConstraints | None = None,
    lock_catalogue: bool = False,
) -> CartSnapshot:
    if constraints is None:
        constraints = (
            RequestConstraints.model_validate(cart.policy_constraints)
            if cart
            else RequestConstraints()
        )
    profile = await read_profile(db, user)
    address = (
        await read_address(db, user, address_id)
        if address_id is not None
        else await default_address(db, user)
    )
    saved_budget = to_paise(profile.budget) if profile.budget is not None else None
    revision = (
        BudgetRevision.model_validate(cart.budget_revision)
        if cart and cart.budget_revision
        else None
    )
    if revision is not None and revision.profile_budget_paise == saved_budget:
        limit = tighter(revision.limit, constraints.order_budget)
    else:
        limit = tighter(
            SpendingLimit(limit_paise=saved_budget) if saved_budget is not None else None,
            constraints.order_budget,
        )
    lines: list[CommerceLine] = []
    restaurant = None
    eta = None
    versions: dict[str, int] = {}
    restaurant_version = None
    opening_start = None
    if plan:
        ids = {dish_id for dish_id, _ in plan.values()}
        restaurants = set(await db.scalars(select(Dish.restaurant_id).where(Dish.id.in_(ids))))
        if not restaurants:
            raise HTTPException(404)
        if len(restaurants) != 1:
            raise CommerceError(
                409,
                "different_restaurant",
                "This dish is from another restaurant. Keep your cart or confirm a switch.",
                required_action="review_cart",
            )
        restaurant_id = next(iter(restaurants))
        if operation is not None or lock_catalogue:
            # All writers take user, cart, restaurant, then dish locks in this order.
            await db.execute(
                select(Restaurant.id)
                .where(Restaurant.id == restaurant_id)
                .with_for_update(read=True)
            )
            await db.execute(
                select(Dish.id).where(Dish.id.in_(ids)).order_by(Dish.id).with_for_update(read=True)
            )
        diet = narrow_diet(profile.diet, constraints.diet)
        allergens = allergen_checks(
            merge_allergens(profile.allergens, constraints.exclude_allergens)
        )
        found = {
            dish.id: (dish, diet_ok, known, conflict)
            for dish, diet_ok, known, conflict in await db.execute(
                select(Dish, diet_eligibility(diet), allergens.known, allergens.conflict).where(
                    Dish.id.in_(ids), Dish.restaurant_id == restaurant_id
                )
            )
        }
        if found.keys() != ids:
            raise HTTPException(404)
        now = clock()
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
            name=display_text(place.name),
            city=place.city,
            availability=status,
        )
        city = address.city if address is not None else profile.city
        restaurant_version = place.policy_version
        if status == "open" and place.opens_at is not None:
            opening_start = current_opening_start(now, place.opens_at)
        if operation:
            delivery_decision(status, city, place.city).enforce(operation)
            if profile.diet is None:
                PolicyDecision(
                    "diet",
                    "diet_required",
                    "Set a dietary preference before ordering.",
                    "update_profile",
                ).enforce(operation)
        for item_id, (dish_id, quantity) in plan.items():
            dish, diet_ok, known, conflict = found[dish_id]
            if operation:
                dish_decision(
                    diet_ok=diet_ok,
                    allergen_info_known=known,
                    allergen_conflict=conflict,
                    available=dish.is_available,
                ).enforce(operation)
                if constraints.item_budget is not None:
                    budget_decision(dish.price_paise, constraints.item_budget, "item").enforce(
                        operation
                    )
            versions[dish_id] = dish.policy_version
            lines.append(
                CommerceLine(
                    id=item_id,
                    dish_id=dish_id,
                    name=display_text(dish.name),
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
    if operation:
        budget_decision(pricing.total_paise, limit).enforce(operation)
    return CartSnapshot(
        CartView(
            id=cart.id if cart else None,
            version=cart.version if cart else 0,
            restaurant=restaurant,
            items=lines,
            pricing=pricing,
            budget=budget,
            eta_minutes=eta,
            constraints=constraints,
        ),
        profile,
        address,
        versions,
        restaurant_version,
        opening_start,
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
    return (await snapshot(db, user, cart, plan, address_id, clock, speed)).view


@dataclass(frozen=True, slots=True)
class CartOperation:
    item_id: UUID | None = None
    dish_id: str | None = None
    quantity: int | None = None
    remove: bool = False
    clear: bool = False
    switch_from: tuple[UUID, int] | None = None
    require_empty: bool = False
    max_eta_minutes: int | None = None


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
    constraints: RequestConstraints | None = None,
) -> CartView:
    switch = operation.switch_from
    cart = await owner_cart(db, user, lock=True, create=switch is None)
    if switch is not None and (
        cart is None or (cart.id, cart.version) != switch or cart.restaurant_id is None
    ):
        raise CommerceError(
            409,
            "cart_changed",
            "Your cart changed. Review it before switching restaurants.",
            required_action="refresh_cart",
        )
    assert cart is not None
    original = await items_in_cart(db, cart)
    if operation.require_empty and original:
        raise CommerceError(409, "cart_changed", "Review the existing cart before adding a meal.")
    plan = {} if switch is not None else item_plan(original)
    apply_edit(plan, operation)
    proposed = (
        RequestConstraints()
        if operation.clear
        else RequestConstraints.model_validate(cart.policy_constraints).narrowed(constraints)
    )
    if operation.clear or switch is not None:
        cart.budget_revision = None
    view = (
        await snapshot(
            db,
            user,
            cart,
            plan,
            address_id,
            clock,
            speed,
            operation=None if operation.remove or operation.clear else "edit_cart",
            constraints=proposed,
        )
    ).view
    if operation.max_eta_minutes is not None and (
        view.eta_minutes is None or view.eta_minutes > operation.max_eta_minutes
    ):
        raise CommerceError(409, "delivery_time_unavailable", "The requested ETA is unavailable.")
    if switch is not None and view.restaurant and view.restaurant.id == cart.restaurant_id:
        raise CommerceError(409, "same_restaurant", "Add the dish to your existing cart.")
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
    cart.policy_constraints = proposed.model_dump(mode="json", exclude_defaults=True)
    cart.version += 1
    await invalidate_previews(db, cart, clock())
    await db.commit()
    return view.model_copy(update={"version": cart.version})


async def revise_budget(
    db: AsyncSession, user: UserContext, data: BudgetRevisionRequest, clock: Clock, speed: float
) -> CartView:
    """Apply a budget revision after explicit approval at the browser boundary."""
    cart = await owner_cart(db, user, lock=True, create=True)
    assert cart is not None
    plan = item_plan(await items_in_cart(db, cart))
    current = await snapshot(
        db, user, cart, plan, data.address_id, clock, speed, lock_catalogue=True
    )
    if (
        cart.version != data.cart_version
        or current.view.pricing.total_paise != data.expected_total_paise
    ):
        PolicyDecision(
            "budget",
            "cart_changed",
            "Review the current cart before revising the budget.",
            "refresh_cart",
        ).enforce("revise_budget")
    saved = current.profile.budget
    revision = BudgetRevision(
        limit=data.approved_limit,
        profile_budget_paise=to_paise(saved) if saved is not None else None,
    )
    proposed = RequestConstraints.model_validate(cart.policy_constraints).model_copy(
        update={"order_budget": None}
    )
    cart.policy_constraints = proposed.model_dump(mode="json", exclude_defaults=True)
    cart.budget_revision = revision.model_dump(mode="json")
    cart.version += 1
    await invalidate_previews(db, cart, clock())
    view = (await snapshot(db, user, cart, plan, data.address_id, clock, speed)).view
    PolicyDecision("budget").enforce("revise_budget")
    await db.commit()
    return view


async def constrain_cart(
    db: AsyncSession,
    user: UserContext,
    constraints: RequestConstraints,
    address_id: UUID | None,
    clock: Clock,
    speed: float,
) -> CartView:
    cart = await owner_cart(db, user, lock=True, create=True)
    assert cart is not None
    previous = RequestConstraints.model_validate(cart.policy_constraints)
    proposed = previous.narrowed(constraints)
    if proposed != previous:
        cart.policy_constraints = proposed.model_dump(mode="json", exclude_defaults=True)
        cart.version += 1
        await invalidate_previews(db, cart, clock())
    plan = item_plan(await items_in_cart(db, cart))
    view = (await snapshot(db, user, cart, plan, address_id, clock, speed)).view
    await db.commit()
    return view
