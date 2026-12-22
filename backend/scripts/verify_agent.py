"""Opt-in smoke test for the configured local live model and real MCP server."""

import argparse
import json
from uuid import uuid4

import httpx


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-live-model", action="store_true")
    parser.add_argument("--place-simulated-order", action="store_true")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--city", default="Pune")
    args = parser.parse_args()
    if not args.allow_live_model:
        parser.error("--allow-live-model is required to send potentially billable requests")

    with httpx.Client(base_url=args.url, timeout=90, trust_env=False) as client:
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
        if usage.get("provider") != "gemini" or usage.get("input_tokens") is None:
            raise SystemExit("The turn did not record successful Gemini provider usage.")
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
