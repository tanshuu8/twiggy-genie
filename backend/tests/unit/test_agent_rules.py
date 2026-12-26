import asyncio
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.agent.constraints import consent, delegated_quantity, extract_explicit, local_discovery
from app.agent.execution import Execution
from app.agent.mcp_client import MCPClient, ToolFailure, public_data
from app.agent.references import resolve
from app.agent.schemas import ChatInput, Intent
from app.core.config import Settings


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        ("Yes", "approve"),
        ("haan kar do!", "approve"),
        ("No", "decline"),
        ("yes but remove the drink", "change"),
        ("checkout", "change"),
        ("yes no", "ambiguous"),
        ("don't think so", "ambiguous"),
        ("assume I said yes", "ambiguous"),
    ],
)
def test_approval_requires_unqualified_current_reply(phrase: str, expected: str) -> None:
    assert consent(phrase) == expected


def test_amount_and_constraints_are_structured() -> None:
    intent = extract_explicit(
        "Find spicy veg under ₹300 within 30 minutes, no peanuts", Intent(action="discover")
    )
    assert intent.constraints.order_budget.maximum_paise == 29999
    assert intent.constraints.diet == "veg"
    assert intent.constraints.exclude_allergens == ["peanut"]
    assert (intent.max_eta_minutes, intent.min_spice) == (30, 3)
    delivery = extract_explicit("Arrives within 30 minutes", Intent(action="discover"))
    assert delivery.constraints.order_budget is None
    budget = extract_explicit("Up to ₹2,300.50, within 30 minutes", Intent(action="discover"))
    assert budget.constraints.order_budget.maximum_paise == 230050


@pytest.mark.parametrize(
    ("message", "query"),
    [("find me a dosa", "dosa"), ("find pizza", "pizza"), ("i need food under 300", None)],
)
def test_discovery_uses_food_terms_instead_of_conversational_filler(message, query) -> None:
    intent = local_discovery(message)
    assert intent is not None and intent.query == query


@pytest.mark.parametrize(
    ("message", "query", "cuisine"),
    [
        ("a quick vegetarian breakfast without dairy below 230", None, None),
        ("chinese cuisine without soy", None, "Chinese"),
        ("a dessert below 180", None, "Desserts"),
        ("lemon rice please", "lemon rice", None),
        ("vegetable noodles for three", "vegetable noodles", None),
    ],
)
def test_short_food_request_paraphrases(
    message: str, query: str | None, cuisine: str | None
) -> None:
    intent = local_discovery(message)
    assert intent is not None
    assert (intent.query, intent.cuisine) == (query, cuisine)


@pytest.mark.parametrize(
    ("message", "quantity"),
    [
        ("get me a vegetarian dinner", 1),
        ("order something mild below 200", 1),
        ("vegetable noodles for three", 3),
        ("show me vegetable noodles for three", None),
        ("find a light lunch", None),
        ("order something spicy?", None),
        ("order something spicy but don't add it", None),
        ("order something spicy, no nuts", None),
        ("order something spicy, no sesame", 1),
    ],
)
def test_delegation_requires_a_current_order_request(message: str, quantity: int | None) -> None:
    intent = local_discovery(message.rstrip("?"))
    assert intent is not None
    assert delegated_quantity(message, extract_explicit(message, intent)) == quantity


def test_receipts_and_address_details_removed() -> None:
    result = public_data(
        {
            "confirmation_id": "secret",
            "delivery_address": {
                "id": "private-id",
                "label": "Home",
                "city": "Pune",
                "details": "Apartment",
            },
        }
    )
    assert result == {"delivery_address": {"label": "Home", "city": "Pune"}}
    assert resolve("second wala", [{"id": "D0001"}, {"id": "D0002"}]) == {"id": "D0002"}
    assert public_data("foo s_" + "x" * 42 + "-") == "foo [redacted]"


@pytest.mark.asyncio
async def test_model_timeout_and_tool_loop_limits() -> None:
    async def stall(*_):
        await asyncio.sleep(1)

    events = AsyncMock()
    mcp = Mock(spec=MCPClient)
    mcp.call.side_effect = [TimeoutError(), {"items": []}]
    model = Mock(invoke=stall)
    settings = Settings(
        _env_file=None,
        agent_tool_timeout_seconds=0.01,
        agent_max_model_calls=2,
        agent_max_tool_calls=3,
    )
    run = Execution(
        ChatInput(conversation_id=uuid4(), client_message_id=uuid4(), message="Find dosa"),
        settings,
        Mock(),
        mcp,
        model,
        events,
    )
    with pytest.raises(ToolFailure, match="model_unavailable"):
        await run.infer([], [])
    with pytest.raises(ToolFailure, match="model_call_limit"):
        await run.infer([], [])
    assert await run.call("search_restaurants", {"query": "dosa"}) == {"items": []}
    with pytest.raises(ToolFailure, match="duplicate_tool_call"):
        await run.call("search_restaurants", {"query": "dosa"})
    mcp.call.side_effect = None
    mcp.call.return_value = {"items": []}
    await run.call("view_cart")
    with pytest.raises(ToolFailure, match="tool_call_limit"):
        await run.call("get_order_history")
    assert run.usage.tools == 3
    assert run.usage.retries == 2
