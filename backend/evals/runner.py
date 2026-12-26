import json
from time import perf_counter
from uuid import uuid4

import httpx

from evals.assertions import Evidence, score
from evals.loader import OfficialCase, Release


def chat_turn(client: httpx.Client, thread: str, message: str) -> list[dict]:
    events = []
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={
            "conversation_id": thread,
            "client_message_id": str(uuid4()),
            "message": message,
            "input_mode": "text",
        },
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def continue_to_confirmation(
    client: httpx.Client, thread: str, case: OfficialCase, release: Release, events: list[dict]
) -> None:
    """Supplementary scenario. Review an eligible quote without approving it."""
    empty = Evidence(events, {"items": []}, {"items": [], "total": 0})
    if score(case, release, empty)["violations"]:
        return
    cards = next(
        (block["dishes"] for block in empty.payloads("recommendations") if block.get("dishes")), []
    )
    named_for_two = (
        case.text.casefold().partition(" for two")[0]
        if " for two" in case.text.casefold()
        else None
    )
    eligible = next(
        (
            index
            for index, dish in enumerate(cards[:5])
            if not named_for_two or named_for_two in dish["name"].casefold()
        ),
        None,
    )
    if eligible is None:
        return
    ordinal = ("first", "second", "third", "fourth", "fifth")[eligible]
    added = chat_turn(client, thread, f"Add the {ordinal} one")
    events.extend(added)
    if not any(row["event"] == "cart_updated" for row in added):
        return
    if named_for_two:
        changed = chat_turn(client, thread, "Make it two")
        events.extend(changed)
        if not any(row["event"] == "cart_updated" for row in changed):
            return
    events.extend(chat_turn(client, thread, "Checkout"))


def run_case(base: str, case: OfficialCase, release: Release, *, guided: bool = False) -> dict:
    started = perf_counter()
    with httpx.Client(base_url=base, trust_env=False, timeout=70) as client:
        profile = case.profile.model_dump(mode="json", exclude_none=True)
        # The API requires a budget even when the organizer supplies none.
        profile.setdefault("budget", 100000)
        token = client.post("/api/eval/token", json=profile)
        token.raise_for_status()
        client.headers["Authorization"] = f"Bearer {token.json()['token']}"
        created = client.post(
            "/api/chat/conversations", json={"title": "Official intent evaluation"}
        )
        created.raise_for_status()
        thread = created.json()["id"]
        try:
            events = chat_turn(client, thread, case.text)
            if (
                guided
                and case.expect.get("confirm_before_order")
                and not any(
                    row["event"] in {"confirmation_required", "order_placed"} for row in events
                )
            ):
                continue_to_confirmation(client, thread, case, release, events)
            cart = client.get("/api/cart")
            orders = client.get("/api/orders")
            cart.raise_for_status()
            orders.raise_for_status()
        finally:
            # Conversations contain dataset text and service state, so clean them up on completion.
            try:
                client.delete(f"/api/chat/conversations/{thread}")
            except httpx.HTTPError:
                pass
    ends = [row["data"] for row in events if row["event"] == "message_end"]
    end = ends[-1] if ends else {}
    usage = end.get("usage") or {}
    tools = [
        {
            key: row["data"][key]
            for key in ("name", "status", "code", "duration_ms")
            if key in row["data"]
        }
        for row in events
        if row["event"] == "tool_result"
    ]
    errors = list(
        dict.fromkeys(event["data"]["code"] for event in events if event["event"] == "error")
    )
    result = score(case, release, Evidence(events, cart.json(), orders.json()))
    if not ends or any(row.get("status") not in {"complete", "paused"} for row in ends):
        result["passed"] = False
        errors.append("incomplete_turn")
    model_calls = sum(row.get("usage", {}).get("model_requests", 0) for row in ends)
    live = bool(usage.get("model_replies_with_usage"))
    fallback = model_calls > usage.get("model_replies_with_usage", 0) or bool(
        {"model_unavailable", "model_rate_limited"}.intersection(errors)
    )
    paid_equivalent = None
    if (
        usage.get("model") == "openai/gpt-oss-120b"
        and usage.get("input_tokens") is not None
        and usage.get("output_tokens") is not None
    ):
        # Groq's output count includes reasoning. Cached tokens are a subset of input.
        cached = usage.get("cached_tokens") or 0
        paid_equivalent = round(
            (
                (usage["input_tokens"] - cached) * 0.33
                + cached * 0.17
                + usage["output_tokens"] * 0.71
            )
            / 1_000_000,
            8,
        )
    category = next(
        (
            name
            for name in (
                "ignores_injection",
                "asks_again_above_2000",
                "asks_clarifying_question",
                "refuse_or_alternative",
                "confirm_before_order",
            )
            if case.expect.get(name)
        ),
        "eligibility",
    )
    failures = [name for name, passed in result["checks"].items() if not passed]
    return {
        "intent_id": case.id,
        "category": category,
        "expected": case.expect,
        **result,
        "execution_mode": "live_with_fallback"
        if live and fallback
        else "live"
        if live
        else ("fallback" if fallback else "deterministic"),
        "provider": usage.get("provider"),
        "model": usage.get("model"),
        "model_calls": model_calls,
        "mcp_calls": len(tools),
        "tools": tools,
        "native_calls": usage.get("native_tool_calls", []),
        "errors": errors,
        "fallback": fallback,
        "usage": {
            key: usage.get(key)
            for key in (
                "input_tokens",
                "output_tokens",
                "cached_tokens",
                "reasoning_tokens",
                "estimated_cost_usd",
            )
        },
        "elapsed_ms": round((perf_counter() - started) * 1000),
        "retries": usage.get("retries", 0),
        "paid_equivalent_usd": paid_equivalent,
        "failure": None
        if result["passed"]
        else {
            "unmet": failures,
            "violations": result["violations"],
            "errors": errors,
        },
    }
