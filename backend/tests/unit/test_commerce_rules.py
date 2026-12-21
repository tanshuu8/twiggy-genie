from uuid import uuid4

import pytest

from app.core.exceptions import CommerceError
from app.guardrails.confirmation import high_value
from app.guardrails.context import SpendingLimit
from app.services.carts import CartOperation, apply_edit, summarize_price


def test_high_value_threshold_and_paise_arithmetic() -> None:
    assert not high_value(200_000)
    assert high_value(200_001)
    pricing, budget = summarize_price(200_001, SpendingLimit(limit_paise=200_000))
    assert pricing.total_paise == 200_001
    assert budget.status == "over_budget" and budget.remaining_paise == -1


def test_replace_into_existing_line_merges_quantities() -> None:
    first, second = uuid4(), uuid4()
    plan = {first: ("D0010", 2), second: ("D0020", 3)}
    apply_edit(plan, CartOperation(item_id=first, dish_id="D0020"))
    assert plan == {second: ("D0020", 5)}


def test_cart_quantity_cannot_grow_past_limit() -> None:
    plan = {uuid4(): ("D0010", 99)}
    with pytest.raises(CommerceError, match="99"):
        apply_edit(plan, CartOperation(dish_id="D0010", quantity=1))
