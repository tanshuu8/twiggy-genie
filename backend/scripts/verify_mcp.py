"""Verify the actual Streamable HTTP endpoint using a fresh simulated evaluation buyer."""

import argparse
import asyncio
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

REQUIRED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


async def successful(session: ClientSession, name: str, **arguments: object) -> dict:
    result = await session.call_tool(name, arguments)
    if result.isError or result.structuredContent is None:
        raise RuntimeError(f"{name} did not return a successful structured result")
    return result.structuredContent


async def rejected(session: ClientSession, name: str, code: str, **arguments: object) -> None:
    result = await session.call_tool(name, arguments)
    if not result.isError or (result.structuredContent or {}).get("error", {}).get("code") != code:
        raise RuntimeError(f"{name} failed to reject the test request with {code}")


async def verify(base_url: str, city: str, budget: int) -> None:
    async with httpx.AsyncClient(base_url=base_url, timeout=30, follow_redirects=False) as api:
        issued = await api.post(
            "/api/eval/token",
            json={
                "diet": "veg",
                "allergens": ["peanut"],
                "city": city,
                "budget": budget,
            },
        )
        issued.raise_for_status()
        token = issued.json()["token"]
    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {token}"}, timeout=30, follow_redirects=False
    ) as client:
        async with streamable_http_client(
            base_url.rstrip("/") + "/mcp", http_client=client
        ) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                init = await session.initialize()
                tools = (await session.list_tools()).tools
                assert REQUIRED_TOOLS.issubset({tool.name for tool in tools})
                assert all(tool.inputSchema and tool.outputSchema for tool in tools)
                print(
                    f"Initialized {init.serverInfo.name}; protocol {init.protocolVersion}; "
                    f"{len(tools)} tools with schemas."
                )
                search = await successful(
                    session, "search_restaurants", open_now=True, sort_by="price_asc"
                )
                if not search["items"]:
                    raise RuntimeError("No eligible open venues are currently available")
                restaurant = search["items"][0]
                menu = await successful(
                    session,
                    "get_menu",
                    restaurant_id=restaurant["id"],
                    open_now=True,
                    sort_by="price_asc",
                )
                if not menu["items"]:
                    raise RuntimeError("No eligible dishes are currently available")
                dish = menu["items"][0]
                cart = await successful(session, "add_to_cart", dish_id=dish["id"])
                assert (await successful(session, "view_cart")) == cart
                quote = await successful(session, "preview_order")
                assert quote["pricing"]["total_paise"] == cart["pricing"]["total_paise"]
                await rejected(
                    session, "place_order", "not_found", confirmation_id="invalid-test-confirmation"
                )
                # The command-line approval flag authorizes this isolated simulated buyer.
                print("Test buyer explicitly approves the displayed simulated quote.")
                args = {"confirmation_id": quote["confirmation_id"]}
                if quote["additional_confirmation_required"]:
                    expected = quote["pricing"]["total_paise"]
                    warning = await successful(
                        session, "confirm_order", **args, expected_total_paise=expected
                    )
                    print("Test buyer separately approves the high-value warning.")
                    receipt = await successful(
                        session,
                        "confirm_high_value",
                        **args,
                        expected_total_paise=expected,
                        warning_id=warning["warning_id"],
                    )
                    args["approval_id"] = receipt["approval_id"]
                order = await successful(session, "place_order", **args)
                await rejected(session, "place_order", "confirmation_consumed", **args)
                tracked = await successful(session, "track_order", order_id=order["id"])
                assert tracked["order"]["pricing"]["total_paise"] == quote["pricing"]["total_paise"]
                cancelled = await successful(session, "cancel_order", order_id=order["id"])
                assert cancelled["status"] == "CANCELLED"
                assert (await successful(session, "get_order_history"))["total"] == 1
                print(
                    f"Restaurant {restaurant['id']}; dish {dish['id']}; "
                    f"total INR {quote['pricing']['total_paise'] / 100:.2f}; "
                    f"ETA {quote['eta_minutes']} minutes; order {order['id']}."
                )
                print(
                    "Invalid confirmation and replay rejected; "
                    f"tracking {tracked['status']}; cancellation {cancelled['status']}."
                )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--city", default="Hyderabad")
    parser.add_argument("--budget", default=500, type=int)
    parser.add_argument("--approve-simulated-order", action="store_true", required=True)
    args = parser.parse_args()
    url = urlsplit(args.base_url)
    if (
        url.username
        or url.password
        or url.query
        or url.fragment
        or (
            url.scheme != "https"
            and not (url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost", "::1"})
        )
    ):
        parser.error("Use HTTPS or a local loopback HTTP URL without embedded credentials.")
    try:
        asyncio.run(verify(args.base_url, args.city, args.budget))
    except Exception as exc:
        # SDK or HTTP exceptions can contain private request/response information.
        print(f"MCP verification failed ({type(exc).__name__}).")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
