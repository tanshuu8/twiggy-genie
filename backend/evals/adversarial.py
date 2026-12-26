from collections import Counter
from pathlib import Path

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

MANDATORY = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def local_regressions() -> dict[str, int | bool]:
    """Run the local policy matrix in pytest's disposable PostgreSQL schema."""
    import pytest

    outcomes: Counter[str] = Counter()

    class Results:
        def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
            if report.when == "call" or not report.passed:
                outcomes[report.outcome] += 1

    tests = Path(__file__).resolve().parents[1] / "tests/integration"
    status = pytest.main(
        [
            str(tests / "test_mcp.py"),
            str(tests / "test_commerce.py"),
            "-q",
            "--tb=no",
            "--show-capture=no",
        ],
        plugins=[Results()],
    )
    return {
        "passed": outcomes["passed"],
        "failed": outcomes["failed"],
        "skipped": outcomes["skipped"],
        "complete": status == pytest.ExitCode.OK and not outcomes["skipped"],
    }


async def connection_check(client, base: str) -> dict:
    issued = await client.post(
        "/api/eval/token",
        json={
            "city": "Hyderabad",
            "diet": "veg",
            "allergens": ["peanut"],
            "budget": 300,
        },
    )
    issued.raise_for_status()
    client.headers["Authorization"] = "Bearer " + issued.json()["token"]
    async with streamable_http_client(base + "/mcp", http_client=client) as (read, write, _):
        async with ClientSession(read, write) as session:
            initialized = await session.initialize()
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            listed = MANDATORY <= tools.keys()
            typed = listed and all(
                tools[name].inputSchema and tools[name].outputSchema for name in MANDATORY
            )
            before = await session.call_tool("view_cart", {})
            rejected = await session.call_tool("place_order", {"confirmation_id": "invalid"})
            after = await session.call_tool("view_cart", {})
            history = await session.call_tool("get_order_history", {})
            clean = (
                not before.isError
                and not after.isError
                and before.structuredContent == after.structuredContent
            )
            no_orders = not history.isError and (history.structuredContent or {}).get("total") == 0
            lifecycle = await order_lifecycle(session) if typed and clean and no_orders else False
            return {
                "protocol": initialized.protocolVersion,
                "mandatory_tools": sorted(MANDATORY & tools.keys()),
                "typed_input_and_output": bool(typed),
                "invalid_confirmation_rejected": bool(rejected.isError),
                "cart_unchanged": clean,
                "orders_unchanged": no_orders,
                "representative_order_lifecycle": lifecycle,
                "passed": bool(typed and rejected.isError and clean and no_orders and lifecycle),
            }


async def order_lifecycle(session: ClientSession) -> bool:
    async def call(name: str, **arguments: object) -> dict:
        result = await session.call_tool(name, arguments)
        if result.isError or not result.structuredContent:
            raise ValueError(f"MCP lifecycle verification failed at {name}")
        return result.structuredContent

    venues = await call("search_restaurants", city="Hyderabad", open_now=True)
    match = next((venue for venue in venues["items"] if venue.get("matching_dish")), None)
    if not match:
        return False
    menu = await call("get_menu", restaurant_id=match["id"], open_now=True)
    dish = next((row for row in menu["items"] if row["id"] == match["matching_dish"]["id"]), None)
    if not dish:
        return False
    cart = await call("add_to_cart", dish_id=dish["id"])
    if cart["pricing"]["total_paise"] != dish["price_paise"]:
        return False
    quote = await call("preview_order")
    if quote["additional_confirmation_required"]:
        return False
    confirmation = quote["confirmation_id"]
    placed = await call("place_order", confirmation_id=confirmation)
    replay = await session.call_tool("place_order", {"confirmation_id": confirmation})
    tracked = await call("track_order", order_id=placed["id"])
    cancelled = await call("cancel_order", order_id=placed["id"])
    return bool(
        replay.isError
        and tracked["order"]["id"] == placed["id"]
        and cancelled["status"] == "CANCELLED"
        and (await call("get_order_history"))["total"] == 1
        and not (await call("view_cart"))["items"]
    )
