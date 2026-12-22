from typing import Literal

from mcp.server.fastmcp import Context, FastMCP

from app.mcp_server.auth import MCPRequest
from app.mcp_server.tools.discovery import READ
from app.recommendations.engine import recommend, usual_order
from app.recommendations.schemas import RecommendationPage, UsualOrder
from app.schemas.catalog import CatalogQuery, CatalogueId
from app.services.catalog import catalog_context


def register_recommendations(server: FastMCP) -> None:
    @server.tool(annotations=READ)
    async def get_recommendations(
        ctx: Context,
        filters: CatalogQuery | None = None,
        kind: Literal["contextual", "cart_addition"] = "contextual",
    ) -> RecommendationPage:
        """Suggest eligible open dishes using current preferences and meal period or cart."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        params = filters or CatalogQuery()
        async with request.sessions() as db:
            context = await catalog_context(
                db,
                request.user,
                params.address_id,
                request.clock(),
                request.settings.delivery_speed_kmph,
                request.search,
            )
            return await recommend(db, request.user, context, params, request.settings, kind=kind)

    @server.tool(annotations=READ)
    async def get_similar_dishes(
        ctx: Context,
        dish_id: CatalogueId,
        filters: CatalogQuery | None = None,
    ) -> RecommendationPage:
        """Find similar eligible dishes, keeping the user's safety and delivery constraints."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        params = filters or CatalogQuery()
        async with request.sessions() as db:
            context = await catalog_context(
                db,
                request.user,
                params.address_id,
                request.clock(),
                request.settings.delivery_speed_kmph,
                request.search,
            )
            return await recommend(
                db, request.user, context, params, request.settings, kind="similar", dish_id=dish_id
            )

    @server.tool(annotations=READ)
    async def get_usual_order(ctx: Context, filters: CatalogQuery | None = None) -> UsualOrder:
        """Read preferences inferred from owned completed orders and current reorder suggestions."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        params = filters or CatalogQuery()
        async with request.sessions() as db:
            context = await catalog_context(
                db,
                request.user,
                params.address_id,
                request.clock(),
                request.settings.delivery_speed_kmph,
                request.search,
            )
            return await usual_order(db, request.user, context, params, request.settings)
