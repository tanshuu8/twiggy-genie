import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from jsonschema import Draft202012Validator
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import Tool
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.identity import TokenPurpose, UserContext
from app.models.identity import ApiToken, utc_now
from app.services.accounts import issue_api_token

READS = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "view_cart",
        "track_order",
        "get_order_history",
        "get_recommendations",
        "get_similar_dishes",
        "get_usual_order",
    }
)
MUTATIONS = frozenset(
    {
        "add_to_cart",
        "update_cart_item",
        "remove_from_cart",
        "replace_cart_item",
        "clear_cart",
        "cancel_order",
        "set_cart_constraints",
    }
)
CHECKOUT = frozenset({"preview_order", "confirm_order", "confirm_high_value", "place_order"})
REQUIRED = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "view_cart",
        "track_order",
        "add_to_cart",
        "cancel_order",
        "preview_order",
        "place_order",
    }
)
PRIVATE = frozenset(
    {
        "confirmation_id",
        "approval_id",
        "warning_id",
        "authorization",
        "password",
        "token",
        "csrf_token",
        "api_key",
        "user_id",
        "latitude",
        "longitude",
        "postal_code",
    }
)
SECRETS = re.compile(
    r"(?i)\b(?:tg_|o[acw]_|s_)[a-z0-9_-]{43}(?![a-z0-9_-])"
    r"|\b(?:AIza|sk-|gh[pousr]_|github_pat_)[a-z0-9_-]{18,}"
    r"|\b[0-9a-f]{64}\b"
    r"|\beyJ[a-z0-9_-]+\.[a-z0-9_-]+\.[a-z0-9_-]+"
)


def safe_text(value: str) -> str:
    return SECRETS.sub("[redacted]", value)


def public_data(value):
    if isinstance(value, str):
        return safe_text(value)
    if isinstance(value, list):
        return [public_data(item) for item in value]
    if isinstance(value, dict):
        return {
            key: (
                {field: public_data(item[field]) for field in ("label", "city") if field in item}
                if key == "delivery_address" and isinstance(item, dict)
                else public_data(item)
            )
            for key, item in value.items()
            if key.lower() not in PRIVATE
        }
    return value


class ToolFailure(Exception):
    def __init__(self, code: str, *, required_action: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.required_action = required_action


class MCPClient:
    def __init__(self, session: ClientSession, tools: list[Tool], timeout: float) -> None:
        self.session = session
        self.tools = {
            tool.name: tool for tool in tools if tool.name in READS | MUTATIONS | CHECKOUT
        }
        self.timeout = timeout

    def declarations(self, allowed: set[str]) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": tool.description or name,
                    "parameters": tool.inputSchema,
                },
            }
            for name, tool in self.tools.items()
            if name in allowed and name not in CHECKOUT
        ]

    def validate(self, name: str, args: dict) -> None:
        tool = self.tools.get(name)
        if tool is None or not Draft202012Validator(tool.inputSchema).is_valid(args):
            raise ToolFailure("invalid_tool_arguments")

    async def call(self, name: str, args: dict) -> dict:
        tool = self.tools[name]
        async with asyncio.timeout(self.timeout):
            result = await self.session.call_tool(name, args)
        data = result.structuredContent or {}
        if result.isError:
            error = data.get("error") or {}
            code = error.get("code") or "tool_failed"
            if not isinstance(code, str) or not re.fullmatch(r"[a-z_]{1,60}", code):
                code = "tool_failed"
            action = error.get("required_action")
            if not isinstance(action, str) or not re.fullmatch(r"[a-z_]{1,60}", action):
                action = None
            raise ToolFailure(code, required_action=action)
        if tool.outputSchema and not Draft202012Validator(tool.outputSchema).is_valid(data):
            raise ToolFailure("invalid_tool_output")
        return data


@asynccontextmanager
async def delegated_client(
    sessions: async_sessionmaker[AsyncSession],
    user: UserContext,
    settings: Settings,
) -> AsyncIterator[MCPClient]:
    async with sessions() as db:
        await db.execute(
            delete(ApiToken).where(
                ApiToken.user_id == user.user_id,
                ApiToken.purpose == TokenPurpose.AGENT,
                ApiToken.expires_at <= utc_now(),
            )
        )
        token, raw = await issue_api_token(
            db,
            user,
            TokenPurpose.AGENT,
            "Genie conversation",
            int(settings.agent_timeout_seconds) + 15,
        )
        token_id = token.id
        await db.commit()
    try:
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {raw}"},
            timeout=settings.agent_tool_timeout_seconds,
            follow_redirects=False,
            trust_env=False,
        ) as http:
            async with streamable_http_client(settings.mcp_server_url, http_client=http) as streams:
                async with ClientSession(streams[0], streams[1]) as connection:
                    async with asyncio.timeout(settings.agent_tool_timeout_seconds):
                        await connection.initialize()
                        tools = await connection.list_tools()
                    client = MCPClient(connection, tools.tools, settings.agent_tool_timeout_seconds)
                    if not REQUIRED <= client.tools.keys():
                        raise ToolFailure("mcp_contract_unavailable")
                    yield client
    finally:
        async with sessions() as db:
            await db.execute(delete(ApiToken).where(ApiToken.id == token_id))
            await db.commit()
