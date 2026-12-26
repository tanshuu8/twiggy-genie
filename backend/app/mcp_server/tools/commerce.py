from typing import Annotated, Literal
from uuid import UUID

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field, StringConstraints

from app.guardrails.context import RequestConstraints
from app.mcp_server.auth import MCPRequest
from app.mcp_server.schemas import AddressId, TrackedOrder
from app.mcp_server.tools.discovery import READ, PageNumber, PageSize
from app.schemas.catalog import CatalogueId, Page
from app.schemas.commerce import (
    ApprovalSecret,
    CartView,
    HighValueApproval,
    HighValueWarning,
    HistoryQuery,
    OrderPreview,
    OrderView,
    Quantity,
)
from app.services import carts, checkout, order_history
from app.services.carts import CartOperation

WRITE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False
)
DESTRUCTIVE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False
)
type Total = Annotated[int, Field(strict=True, ge=0, description="Exact displayed total in paise.")]


async def edit(
    ctx: Context,
    operation: CartOperation,
    address_id: AddressId = None,
    constraints: RequestConstraints | None = None,
) -> CartView:
    request: MCPRequest = ctx.request_context.request.state.mcp_request
    async with request.sessions() as db:
        return await carts.edit_cart(
            db,
            request.user,
            operation,
            address_id,
            request.clock,
            request.settings.delivery_speed_kmph,
            constraints,
        )


def register_commerce(server: FastMCP) -> None:
    @server.tool(annotations=WRITE)
    async def add_to_cart(
        ctx: Context,
        dish_id: CatalogueId,
        quantity: Quantity = 1,
        address_id: AddressId = None,
        constraints: RequestConstraints | None = None,
        require_empty: bool = False,
        max_eta_minutes: Annotated[int, Field(ge=0, le=1440)] | None = None,
    ) -> CartView:
        """Add an eligible dish or increase its quantity. Pass any user-requested restrictions."""
        return await edit(
            ctx,
            CartOperation(
                dish_id=dish_id,
                quantity=quantity,
                require_empty=require_empty,
                max_eta_minutes=max_eta_minutes,
            ),
            address_id,
            constraints,
        )

    @server.tool(annotations=READ)
    async def view_cart(ctx: Context, address_id: AddressId = None) -> CartView:
        """Read the caller's cart and current totals. An empty items list means an empty cart."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        async with request.sessions() as db:
            return await carts.view_cart(
                db, request.user, address_id, request.clock, request.settings.delivery_speed_kmph
            )

    @server.tool(annotations=DESTRUCTIVE)
    async def update_cart_item(
        ctx: Context,
        item_id: UUID,
        quantity: Quantity,
        address_id: AddressId = None,
        constraints: RequestConstraints | None = None,
    ) -> CartView:
        """Set the quantity of a cart line using its item ID from view_cart."""
        return await edit(
            ctx, CartOperation(item_id=item_id, quantity=quantity), address_id, constraints
        )

    @server.tool(annotations=DESTRUCTIVE)
    async def remove_from_cart(ctx: Context, item_id: UUID) -> CartView:
        """Remove one specified cart line after the user requests removal."""
        return await edit(ctx, CartOperation(item_id=item_id, remove=True))

    @server.tool(annotations=DESTRUCTIVE)
    async def replace_cart_item(
        ctx: Context,
        item_id: UUID,
        dish_id: CatalogueId,
        quantity: Quantity | None = None,
        address_id: AddressId = None,
        constraints: RequestConstraints | None = None,
    ) -> CartView:
        """Atomically replace a cart line. Omit quantity to retain the current quantity."""
        return await edit(
            ctx,
            CartOperation(item_id=item_id, dish_id=dish_id, quantity=quantity),
            address_id,
            constraints,
        )

    @server.tool(annotations=DESTRUCTIVE)
    async def clear_cart(ctx: Context, confirm_clear: Literal[True]) -> CartView:
        """Clear the cart only when the user explicitly requests clearing every item."""
        return await edit(ctx, CartOperation(clear=confirm_clear))

    @server.tool(annotations=WRITE)
    async def set_cart_constraints(
        ctx: Context, constraints: RequestConstraints, address_id: AddressId = None
    ) -> CartView:
        """Persist narrower user-requested restrictions for this cart."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        async with request.sessions() as db:
            return await carts.constrain_cart(
                db,
                request.user,
                constraints,
                address_id,
                request.clock,
                request.settings.delivery_speed_kmph,
            )

    @server.tool(annotations=WRITE)
    async def preview_order(
        ctx: Context, address_id: AddressId = None, constraints: RequestConstraints | None = None
    ) -> OrderPreview:
        """Validate the cart and issue an expiring quote. Present it to the user for approval."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        async with request.sessions() as db:
            return await checkout.preview_order(
                db, request.user, address_id, request.clock, request.settings, constraints
            )

    @server.tool(annotations=WRITE)
    async def confirm_order(
        ctx: Context,
        confirmation_id: ApprovalSecret,
        expected_total_paise: Total,
    ) -> HighValueWarning:
        """For quotes above INR 2000, record initial human approval and return a fresh warning."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        async with request.sessions() as db:
            return await checkout.confirm_initial(
                db,
                request.user,
                confirmation_id,
                expected_total_paise,
                request.clock,
                request.settings,
            )

    @server.tool(annotations=WRITE)
    async def confirm_high_value(
        ctx: Context,
        confirmation_id: ApprovalSecret,
        expected_total_paise: Total,
        warning_id: ApprovalSecret,
    ) -> HighValueApproval:
        """Obtain the receipt after the user separately approves the high-value warning."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        async with request.sessions() as db:
            return await checkout.approve_high_value(
                db,
                request.user,
                confirmation_id,
                expected_total_paise,
                warning_id,
                request.clock,
                request.settings,
            )

    @server.tool(annotations=DESTRUCTIVE)
    async def place_order(
        ctx: Context,
        confirmation_id: ApprovalSecret,
        approval_id: ApprovalSecret | None = None,
    ) -> OrderView:
        """Place after human approval. Above INR 2000, supply the separate approval receipt."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        async with request.sessions() as db:
            return await checkout.place_order(
                db, request.user, confirmation_id, approval_id, request.clock, request.settings
            )

    @server.tool(annotations=READ)
    async def track_order(ctx: Context, order_id: UUID) -> TrackedOrder:
        """Read an owned order, its estimated delivery information and persisted timeline."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        async with request.sessions() as db:
            order = await order_history.get_order(db, request.user, order_id)
            timeline = await order_history.tracking(db, request.user, order_id)
        return TrackedOrder(
            **timeline.model_dump(), order=order.model_copy(update={"status": timeline.status})
        )

    @server.tool(annotations=DESTRUCTIVE)
    async def cancel_order(
        ctx: Context,
        order_id: UUID,
        reason: Annotated[str, StringConstraints(max_length=300)] | None = None,
    ) -> OrderView:
        """Cancel an owned order before preparation starts. Optional reason is informational."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        async with request.sessions() as db:
            return await order_history.cancel(db, request.user, order_id, request.clock)

    @server.tool(annotations=READ)
    async def get_order_history(
        ctx: Context, page: PageNumber = 1, page_size: PageSize = 20
    ) -> Page[OrderView]:
        """List the caller's persisted orders with pagination."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        async with request.sessions() as db:
            return await order_history.orders(
                db, request.user, HistoryQuery(page=page, page_size=page_size)
            )
