"""Opt-in smoke test for the configured local live model and real MCP server."""

import argparse
import json
from time import perf_counter
from uuid import uuid4

import httpx
from groq import APIError, Groq

from app.core.config import Settings


def probe(model: str) -> None:
    key = Settings().groq_api_key
    if key is None:
        raise SystemExit("Configure GROQ_API_KEY in the ignored root .env first.")
    with Groq(api_key=key.get_secret_value(), max_retries=0, timeout=20) as client:
        listed = {entry.id for entry in client.models.list().data}
        visible = sorted(listed & {"openai/gpt-oss-120b", "openai/gpt-oss-20b"})
        print(json.dumps({"models_visible_to_key": visible}), flush=True)
        if model not in listed:
            raise SystemExit("The selected model is absent from the authenticated model list.")
        tool = {
            "type": "function",
            "function": {
                "name": "catalogue_probe",
                "parameters": {
                    "type": "object",
                    "properties": {"dish": {"type": "string"}},
                    "required": ["dish"],
                },
            },
        }
        for purpose in ("text", "function"):
            extra = {"tools": [tool], "tool_choice": "required"} if purpose == "function" else {}
            started = perf_counter()
            raw = client.chat.completions.with_raw_response.create(
                model=model,
                messages=[
                    {
                        "role": "user",
                        "content": "Call catalogue_probe with dish set to dosa."
                        if extra
                        else "Reply with the word Ready.",
                    }
                ],
                max_completion_tokens=256,
                temperature=0.2,
                reasoning_effort="low",
                include_reasoning=False,
                **extra,
            )
            result = raw.parse()
            message = result.choices[0].message
            calls = message.tool_calls or []
            if purpose == "function" and (
                len(calls) != 1
                or calls[0].function.name != "catalogue_probe"
                or json.loads(calls[0].function.arguments) != {"dish": "dosa"}
                or not calls[0].id
            ):
                raise SystemExit("Groq did not return the expected native function call.")
            if purpose == "text" and not message.content:
                raise SystemExit("Groq did not return a visible text completion.")
            limits = {
                key: value for key, value in raw.headers.items() if key.startswith("x-ratelimit-")
            }
            print(
                json.dumps(
                    {
                        "probe": purpose,
                        "model": result.model,
                        "success": True,
                        "tool_calls": [call.function.name for call in calls],
                        "usage": result.usage.model_dump() if result.usage else None,
                        "latency_ms": round((perf_counter() - started) * 1000),
                        "limits": limits,
                    }
                ),
                flush=True,
            )
            if purpose == "text" and any(
                value == "0" for name, value in limits.items() if "remaining" in name
            ):
                raise SystemExit("Groq reports no remaining quota in one window.")


def send(client: httpx.Client, conversation: str, message: str) -> list[dict]:
    events = []
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={
            "conversation_id": conversation,
            "client_message_id": str(uuid4()),
            "message": message,
            "input_mode": "text",
        },
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    print(", ".join(event["event"] for event in events))
    return events


def require(events: list[dict], name: str) -> dict:
    result = next((event["data"] for event in events if event["event"] == name), None)
    if result is None:
        raise SystemExit(f"Expected {name}; verify local catalogue, model and MCP configuration.")
    return result


def representative(client: httpx.Client, *, place: bool) -> None:
    client.headers["Origin"] = "http://127.0.0.1:5173"
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": f"groq-audit-{uuid4().hex}@example.com",
            "full_name": "Groq Audit",
            "password": f"{uuid4()}-qa!",
        },
    )
    signup.raise_for_status()
    client.headers["X-CSRF-Token"] = signup.json()["csrf_token"]
    client.patch(
        "/api/profile", json={"city": "Hyderabad", "diet": "veg", "budget": 300}
    ).raise_for_status()
    client.post(
        "/api/addresses",
        json={
            "city": "Hyderabad",
            "label": "QA",
            "details": "Synthetic delivery address",
            "latitude": 17.39,
            "longitude": 78.48,
        },
    ).raise_for_status()
    created = client.post("/api/chat/conversations", json={"title": "Groq representative audit"})
    created.raise_for_status()
    thread = created.json()["id"]

    def step(message: str, event: str) -> dict:
        result = send(client, thread, message)
        usage = require(result, "message_end").get("usage") or {}
        tools = [row["data"]["name"] for row in result if row["event"] == "tool_result"]
        print(json.dumps({"step": message, "usage": usage, "mcp_tools": tools}), flush=True)
        if usage.get("model_requests") and not usage.get("model_replies_with_usage"):
            raise SystemExit(
                "Groq did not complete this turn with usage. Stopping live evaluation."
            )
        if event == "recommendations" and (
            usage.get("provider") != "groq"
            or "search_restaurants" not in (usage.get("native_tool_calls") or [])
            or not usage.get("model_replies_with_usage")
        ):
            raise SystemExit("Discovery did not produce a native Groq search call with usage.")
        return require(result, event)

    try:
        for prompt in (
            "Find spicy vegetarian food under Rs 300",
            "Exclude peanuts",
            "Deliver within 30 minutes",
        ):
            dishes = step(prompt, "recommendations")["dishes"]
            assert len(dishes) >= 2 and all(dish["veg_type"] == "veg" for dish in dishes)
            assert all(dish["price_paise"] < 30000 and dish["spice_level"] >= 3 for dish in dishes)
            if prompt != "Find spicy vegetarian food under Rs 300":
                assert all(
                    "peanut" not in (dish.get("declared_allergens") or []) for dish in dishes
                )
        assert all(dish["eta_minutes"] is not None and dish["eta_minutes"] <= 30 for dish in dishes)
        item = step("Add the second option", "cart_updated")["cart"]["items"][0]
        assert item["dish_id"] == dishes[1]["id"]
        assert step("Make it two", "cart_updated")["cart"]["items"][0]["quantity"] == 2
        replacement = step("Replace it with something less spicy", "cart_updated")["cart"]["items"][
            0
        ]
        assert replacement["dish_id"] != item["dish_id"] and replacement["quantity"] == 2
        first = step("Checkout", "order_preview")["preview"]
        second = step("Yes, but remove one item first", "order_preview")["preview"]
        assert (
            second["cart_version"] > first["cart_version"] and second["items"][0]["quantity"] == 1
        )
        assert client.get("/api/orders").json()["total"] == 0
        if place:
            step("Confirm", "order_placed")
            assert client.get("/api/orders").json()["total"] == 1
        else:
            send(client, thread, "No")
    finally:
        client.delete(f"/api/chat/conversations/{thread}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-live-model", action="store_true")
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--representative", action="store_true")
    parser.add_argument(
        "--model",
        default="openai/gpt-oss-120b",
        choices=(
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
        ),
    )
    parser.add_argument("--place-simulated-order", action="store_true")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--city", default="Pune")
    args = parser.parse_args()
    if not args.allow_live_model:
        parser.error("--allow-live-model requires authorization and confirmed quota")
    if args.preflight:
        try:
            probe(args.model)
        except APIError as exc:
            raise SystemExit(
                f"Groq request failed: {type(exc).__name__} {getattr(exc, 'status_code', '')}"
            ) from None
        return

    with httpx.Client(base_url=args.url, timeout=90, trust_env=False) as client:
        if args.representative:
            representative(client, place=args.place_simulated_order)
            return
        token = client.post(
            "/api/eval/token",
            json={"city": args.city, "diet": "veg", "allergens": [], "budget": 500},
        )
        token.raise_for_status()
        client.headers["Authorization"] = "Bearer " + token.json()["token"]
        created = client.post("/api/chat/conversations", json={"title": "Live agent smoke test"})
        created.raise_for_status()
        thread = created.json()["id"]
        discovery = send(client, thread, "Can you find me vegetarian food up to 500?")
        usage = require(discovery, "message_end").get("usage") or {}
        print(json.dumps({"discovery_usage": usage}), flush=True)
        if usage.get("provider") != "groq" or not usage.get("native_tool_calls"):
            raise SystemExit("The turn did not record a Groq native function call.")
        require(discovery, "recommendations")
        require(send(client, thread, "Add the first one"), "cart_updated")
        preview = send(client, thread, "Checkout")
        require(preview, "order_preview")
        require(preview, "confirmation_required")
        if any(event["event"] == "order_placed" for event in preview):
            raise SystemExit("An order was placed before approval.")
        if args.place_simulated_order:
            require(send(client, thread, "Yes"), "order_placed")
        else:
            send(client, thread, "No")
        print(f"Live model {usage['model']} reported usage and checkout requested approval.")


if __name__ == "__main__":
    main()
