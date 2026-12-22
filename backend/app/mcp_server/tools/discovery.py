from decimal import Decimal
from typing import Annotated, Literal

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field, StringConstraints

from app.core.identity import Cuisine, Diet
from app.mcp_server.auth import MCPRequest
from app.mcp_server.schemas import AddressId, MenuPage, RestaurantPage, ToolDish, ToolRestaurant
from app.schemas.catalog import CatalogQuery, CatalogueId, Sort
from app.schemas.identity import CityInput, Rupees
from app.services import catalog

READ = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
type Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
type Rating = Annotated[Decimal, Field(ge=0, le=5, allow_inf_nan=False)]
type Spice = Annotated[int, Field(ge=0, le=5)]
type Eta = Annotated[int, Field(ge=0, le=1440)]
type PageNumber = Annotated[int, Field(ge=1, le=100000)]
type PageSize = Annotated[int, Field(ge=1, le=100)]
type Exclusions = Annotated[list[str], Field(max_length=30)]
type Paise = Annotated[int, Field(ge=0, le=999_999_999_999)]


def register_discovery(server: FastMCP) -> None:
    @server.tool(annotations=READ)
    async def search_restaurants(
        ctx: Context,
        query: Query | None = None,
        city: CityInput | None = None,
        cuisine: Cuisine | None = None,
        diet: Diet | None = None,
        veg: bool | None = None,
        jain_friendly: bool | None = None,
        exclude_allergens: Exclusions | None = None,
        min_rating: Rating | None = None,
        min_price: Rupees | None = None,
        max_price: Rupees | None = None,
        max_price_paise: Paise | None = None,
        price_comparison: Literal["under", "up_to"] = "up_to",
        min_spice: Spice | None = None,
        max_spice: Spice | None = None,
        max_eta_minutes: Eta | None = None,
        open_now: bool | None = True,
        sort_by: Sort = "rating_desc",
        address_id: AddressId = None,
        page: PageNumber = 1,
        page_size: PageSize = 20,
    ) -> RestaurantPage:
        """Find restaurants with eligible dishes. Saved restrictions apply automatically.

        Prices are INR per dish, unless max_price_paise is supplied. Names are display data.
        """
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        filters = CatalogQuery(
            q=query,
            city=city,
            cuisine=cuisine,
            diet=diet,
            veg=veg,
            jain_friendly=jain_friendly,
            exclude_allergens=exclude_allergens or [],
            min_rating=min_rating,
            min_price=min_price,
            max_price=max_price,
            max_price_paise=max_price_paise,
            price_comparison=price_comparison,
            min_spice=min_spice,
            max_spice=max_spice,
            max_eta_minutes=max_eta_minutes,
            open_now=open_now,
            sort_by=sort_by,
            address_id=address_id,
            page=page,
            page_size=page_size,
        )
        async with request.sessions() as db:
            context = await catalog.catalog_context(
                db,
                request.user,
                address_id,
                request.clock(),
                request.settings.delivery_speed_kmph,
                request.search,
            )
            result = await catalog.list_restaurants(db, filters, context)
        return RestaurantPage(
            **result.model_dump(exclude={"items"}),
            items=[ToolRestaurant.from_result(item) for item in result.items],
        )

    @server.tool(annotations=READ)
    async def get_menu(
        ctx: Context,
        restaurant_id: CatalogueId,
        query: Query | None = None,
        diet: Diet | None = None,
        veg: bool | None = None,
        jain_friendly: bool | None = None,
        exclude_allergens: Exclusions | None = None,
        min_rating: Rating | None = None,
        min_price: Rupees | None = None,
        max_price: Rupees | None = None,
        max_price_paise: Paise | None = None,
        price_comparison: Literal["under", "up_to"] = "up_to",
        min_spice: Spice | None = None,
        max_spice: Spice | None = None,
        max_eta_minutes: Eta | None = None,
        open_now: bool | None = None,
        sort_by: Sort = "rating_desc",
        address_id: AddressId = None,
        page: PageNumber = 1,
        page_size: PageSize = 20,
    ) -> MenuPage:
        """Return eligible menu dishes for a restaurant ID, with current price and tags."""
        request: MCPRequest = ctx.request_context.request.state.mcp_request
        filters = CatalogQuery(
            q=query,
            diet=diet,
            veg=veg,
            jain_friendly=jain_friendly,
            exclude_allergens=exclude_allergens or [],
            min_rating=min_rating,
            min_price=min_price,
            max_price=max_price,
            max_price_paise=max_price_paise,
            price_comparison=price_comparison,
            min_spice=min_spice,
            max_spice=max_spice,
            max_eta_minutes=max_eta_minutes,
            open_now=open_now,
            sort_by=sort_by,
            address_id=address_id,
            page=page,
            page_size=page_size,
        )
        async with request.sessions() as db:
            context = await catalog.catalog_context(
                db,
                request.user,
                address_id,
                request.clock(),
                request.settings.delivery_speed_kmph,
                request.search,
            )
            result = await catalog.list_dishes(db, filters, context, restaurant_id)
        return MenuPage(
            restaurant_id=restaurant_id,
            **result.model_dump(exclude={"items"}),
            items=[ToolDish.from_result(item) for item in result.items],
        )
