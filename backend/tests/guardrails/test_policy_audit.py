import json
from uuid import uuid4

import pytest

from app.core.logging import JsonFormatter, logger
from tests.integration.test_commerce import identity


@pytest.mark.asyncio
async def test_denied_policy_log_is_correlated_and_excludes_sensitive_values(
    commerce: tuple, caplog: pytest.LogCaptureFixture
) -> None:
    api, _ = commerce
    allergen = "private synthetic allergy"
    headers = await identity(api, allergens=[allergen])
    request_id = str(uuid4())
    logger.addHandler(caplog.handler)
    try:
        response = await api.post(
            "/api/cart/items",
            headers={**headers, "X-Request-ID": request_id},
            json={"dish_id": "D9611"},
        )
    finally:
        logger.removeHandler(caplog.handler)
    assert response.status_code == 409 and response.headers["X-Request-ID"] == request_id
    events = [
        JsonFormatter().format(record)
        for record in caplog.records
        if record.getMessage() == "policy_decision"
    ]
    rejection = next(json.loads(event) for event in events if '"deny"' in event)
    assert rejection["request_id"] == request_id
    assert rejection["operation"] == "edit_cart"
    assert rejection["policy_category"] == "allergens"
    assert rejection["error_code"] == "allergen_information_unknown"
    assert rejection["time"]
    assert all(allergen not in event and headers["Authorization"] not in event for event in events)
