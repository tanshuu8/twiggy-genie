"""Exercise a deployed service using a disposable identity and simulated order."""

import argparse
import asyncio
import secrets
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from evals.adversarial import connection_check
from evals.runner import chat_turn


def require(condition: bool, stage: str) -> None:
    if not condition:
        raise SystemExit(f"Verification failed at {stage}.")


def probe(client: httpx.Client) -> None:
    start = monotonic()
    response = client.get("/api/health")
    require(response.status_code == 200 and response.json().get("status") == "ok", "health")
    print(f"First health response {monotonic() - start:.2f}s")
    start = monotonic()
    ready = client.get("/api/ready").raise_for_status().json()
    print(f"Readiness {monotonic() - start:.2f}s", ready["dependencies"], ready["search"]["mode"])
    require(ready["status"] == "ready" and ready["search"]["mode"] == "postgres", "readiness")
    page = client.get("/chat").raise_for_status()
    require("text/html" in page.headers["content-type"] and "/assets/" in page.text, "React")
    require(client.get("/api/missing").status_code == 404, "API route isolation")
    require(client.get("/mcp").status_code == 401, "MCP authentication")


def browser_and_chat(client: httpx.Client, local: bool, live: bool, restart: bool) -> None:
    email = f"hosting-{uuid4().hex}@example.com"
    password = secrets.token_urlsafe(32)
    credentials = {"email": email, "password": password}
    signup = client.post("/api/auth/signup", json=credentials | {"full_name": "Hosting check"})
    signup.raise_for_status()
    cookie = signup.headers["set-cookie"].lower()
    require(all(flag in cookie for flag in ("secure", "httponly", "samesite=lax")), "cookies")
    if local:
        # Loopback-only HTTP rehearsal. Public verification uses the browser cookie unchanged.
        next(iter(client.cookies.jar)).secure = False
    client.headers["X-CSRF-Token"] = signup.json()["csrf_token"]
    require(client.get("/api/auth/me").status_code == 200, "session")
    client.patch(
        "/api/profile", json={"city": "Hyderabad", "diet": "veg", "budget": 500}
    ).raise_for_status()
    client.post(
        "/api/addresses",
        json={
            "city": "Hyderabad",
            "label": "Test",
            "details": "Synthetic test destination",
            "latitude": 17.39,
            "longitude": 78.48,
        },
    ).raise_for_status()
    thread = client.post("/api/chat/conversations", json={}).raise_for_status().json()["id"]
    message = "Find vegetarian food under 500" if live else "Show my cart"
    events = chat_turn(client, thread, message)
    require(
        events[-1]["event"] == "message_end" and events[-1]["data"]["status"] == "complete", "SSE"
    )
    usage = events[-1]["data"]["usage"]
    require(
        any(e["event"] == "tool_result" and e["data"]["status"] == "ok" for e in events),
        "MCP trace",
    )
    if live:
        require(
            usage["provider"] == "groq"
            and usage["model"] == "openai/gpt-oss-120b"
            and usage["model_replies_with_usage"] == 1
            and "search_restaurants" in usage["native_tool_calls"],
            "live Groq",
        )
        print(
            "Groq native search", usage["input_tokens"], "input", usage["output_tokens"], "output"
        )
    print("Secure session, CSRF, chat SSE and MCP trace passed.")
    if restart:
        input("Restart the same service, wait until it is healthy, then press Enter: ")
        require(client.get("/api/auth/me").status_code == 200, "persistent session")
        detail = client.get(f"/api/chat/conversations/{thread}").raise_for_status().json()
        require(bool(detail["turns"]), "persistent history")
        print("Session and conversation survived restart.")
    client.post("/api/auth/logout").raise_for_status()
    require(client.get("/api/auth/me").status_code == 401, "logout")
    client.post("/api/auth/login", json=credentials).raise_for_status()
    print("Login after logout passed.")


async def mcp(base: str) -> None:
    async with httpx.AsyncClient(base_url=base, timeout=60, trust_env=False) as client:
        result = await connection_check(client, base)
        require(result["passed"], "MCP simulated order lifecycle")
        print("Eight MCP tools, confirmation, replay rejection, tracking and cancellation passed.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--live", action="store_true", help="Allow one live discovery turn")
    parser.add_argument("--restart-check", action="store_true")
    args = parser.parse_args()
    base = args.origin.rstrip("/")
    url = urlsplit(base)
    local = base in {"http://127.0.0.1:18080", "http://127.0.0.1:18082"}
    if not local and (
        not url.hostname
        or not url.hostname.endswith(".onrender.com")
        or base != f"https://{url.hostname}"
    ):
        parser.error("Use the HTTPS Render origin or the isolated local rehearsal endpoint.")
    try:
        with httpx.Client(
            base_url=base, trust_env=False, timeout=150, headers={"Origin": base}
        ) as client:
            probe(client)
            browser_and_chat(client, local, args.live, args.restart_check)
        asyncio.run(mcp(base))
    except Exception as exc:
        raise SystemExit(f"Verification stopped ({type(exc).__name__}).") from None


if __name__ == "__main__":
    main()
