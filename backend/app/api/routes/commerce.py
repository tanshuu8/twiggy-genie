from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse

from app.api.identity import AppSettings, CookieMutation, Db, commerce_user, no_store
from app.core.identity import UserContext
from app.guardrails.context import RequestConstraints
from app.models.identity import utc_now
from app.schemas.catalog import Page
from app.schemas.commerce import (
    AddItem,
    BudgetRevisionRequest,
    CartRequest,
    CartView,
    Destination,
    HighValueApproval,
    HighValueApprovalRequest,
    HighValueRequest,
    HighValueWarning,
    HistoryQuery,
    OrderPreview,
    OrderView,
    PlaceOrderRequest,
    ReplaceItem,
    SwitchRestaurant,
    Tracking,
    UpdateItem,
)
from app.services import carts, checkout, order_history, order_stream
from app.services.carts import CartOperation, Clock

router = APIRouter(tags=["cart and orders"], dependencies=[Depends(no_store)])
Owner = Annotated[UserContext, Depends(commerce_user)]


def commerce_clock() -> Clock:
    return utc_now


Now = Annotated[Clock, Depends(commerce_clock)]


@router.get("/cart")
async def cart(
    query: Annotated[Destination, Query()], db: Db, user: Owner, clock: Now, settings: AppSettings
) -> CartView:
    return await carts.view_cart(db, user, query.address_id, clock, settings.delivery_speed_kmph)


@router.post("/cart/items", status_code=201)
async def add(data: AddItem, db: Db, user: Owner, clock: Now, settings: AppSettings) -> CartView:
    return await carts.edit_cart(
        db,
        user,
        CartOperation(dish_id=data.dish_id, quantity=data.quantity),
        data.address_id,
        clock,
        settings.delivery_speed_kmph,
        data.constraints,
    )


@router.patch("/cart/items/{item_id}")
async def set_quantity(
    item_id: UUID, data: UpdateItem, db: Db, user: Owner, clock: Now, settings: AppSettings
) -> CartView:
    return await carts.edit_cart(
        db,
        user,
        CartOperation(item_id=item_id, quantity=data.quantity),
        data.address_id,
        clock,
        settings.delivery_speed_kmph,
        data.constraints,
    )


@router.post("/cart/switch-restaurant")
async def switch_restaurant(
    data: SwitchRestaurant, db: Db, user: CookieMutation, clock: Now, settings: AppSettings
) -> CartView:
    operation = CartOperation(
        dish_id=data.dish_id, quantity=data.quantity, switch_from=(data.cart_id, data.cart_version)
    )
    return await carts.edit_cart(
        db, user, operation, data.address_id, clock, settings.delivery_speed_kmph, data.constraints
    )


@router.delete("/cart/items/{item_id}")
async def remove(item_id: UUID, db: Db, user: Owner, clock: Now, settings: AppSettings) -> CartView:
    return await carts.edit_cart(
        db,
        user,
        CartOperation(item_id=item_id, remove=True),
        None,
        clock,
        settings.delivery_speed_kmph,
    )


@router.post("/cart/items/{item_id}/replace")
async def replace(
    item_id: UUID, data: ReplaceItem, db: Db, user: Owner, clock: Now, settings: AppSettings
) -> CartView:
    operation = CartOperation(item_id=item_id, dish_id=data.dish_id, quantity=data.quantity)
    return await carts.edit_cart(
        db, user, operation, data.address_id, clock, settings.delivery_speed_kmph, data.constraints
    )


@router.delete("/cart")
async def clear(db: Db, user: Owner, clock: Now, settings: AppSettings) -> CartView:
    return await carts.edit_cart(
        db, user, CartOperation(clear=True), None, clock, settings.delivery_speed_kmph
    )


@router.post("/orders/preview")
async def preview(
    db: Db, user: Owner, clock: Now, settings: AppSettings, data: CartRequest | None = None
) -> OrderPreview:
    return await checkout.preview_order(
        db,
        user,
        data.address_id if data else None,
        clock,
        settings,
        data.constraints if data else None,
    )


@router.post("/cart/approve-budget")
async def approve_budget(
    data: BudgetRevisionRequest, db: Db, user: CookieMutation, clock: Now, settings: AppSettings
) -> CartView:
    return await carts.revise_budget(db, user, data, clock, settings.delivery_speed_kmph)


@router.patch("/cart/constraints")
async def constrain(
    data: CartRequest, db: Db, user: Owner, clock: Now, settings: AppSettings
) -> CartView:
    return await carts.constrain_cart(
        db,
        user,
        data.constraints or RequestConstraints(),
        data.address_id,
        clock,
        settings.delivery_speed_kmph,
    )


@router.post("/orders/confirm")
async def confirm(
    data: HighValueRequest, db: Db, user: Owner, clock: Now, settings: AppSettings
) -> HighValueWarning:
    return await checkout.confirm_initial(
        db, user, data.confirmation_id, data.expected_total_paise, clock, settings
    )


@router.post("/orders/confirm-high-value")
async def approve(
    data: HighValueApprovalRequest, db: Db, user: Owner, clock: Now, settings: AppSettings
) -> HighValueApproval:
    return await checkout.approve_high_value(
        db, user, data.confirmation_id, data.expected_total_paise, data.warning_id, clock, settings
    )


@router.post("/orders", status_code=201)
async def place(
    data: PlaceOrderRequest, db: Db, user: Owner, clock: Now, settings: AppSettings
) -> OrderView:
    return await checkout.place_order(
        db, user, data.confirmation_id, data.approval_id, clock, settings
    )


@router.get("/orders")
async def history(query: Annotated[HistoryQuery, Query()], db: Db, user: Owner) -> Page[OrderView]:
    return await order_history.orders(db, user, query)


@router.get("/orders/{order_id}")
async def order(order_id: UUID, db: Db, user: Owner) -> OrderView:
    return await order_history.get_order(db, user, order_id)


@router.get("/orders/{order_id}/track")
async def track(order_id: UUID, db: Db, user: Owner) -> Tracking:
    return await order_history.tracking(db, user, order_id)


@router.get("/orders/{order_id}/events")
async def order_events(
    order_id: UUID,
    request: Request,
    db: Db,
    user: Owner,
    last_event_id: Annotated[str | None, Header(max_length=32)] = None,
) -> StreamingResponse:
    initial = await order_history.tracking(db, user, order_id)
    await db.close()
    return StreamingResponse(
        order_stream.stream(
            request.app.state.session_factory, user, order_id, initial, last_event_id
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/orders/{order_id}/cancel")
async def cancel(order_id: UUID, db: Db, user: Owner, clock: Now) -> OrderView:
    return await order_history.cancel(db, user, order_id, clock)
