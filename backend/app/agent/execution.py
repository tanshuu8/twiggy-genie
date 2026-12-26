import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from hashlib import sha256
from time import perf_counter

from langchain_core.messages import AIMessage, BaseMessage
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.mcp_client import READS, MCPClient, ToolFailure, public_data
from app.agent.schemas import ChatEvent, ChatInput, EventName
from app.core.config import Settings
from app.llm.provider import Model, ModelRateLimited, ModelUnavailable
from app.llm.usage_tracker import Usage
from app.models.chat import ChatTurn

TOOL_LABELS = {
    "search_restaurants": "Searching restaurants",
    "get_menu": "Checking menu availability",
    "view_cart": "Checking your cart",
    "preview_order": "Preparing an order preview",
    "place_order": "Placing the approved order",
    "track_order": "Tracking your order",
    "get_recommendations": "Checking recommendations",
    "get_usual_order": "Checking your completed orders",
}


@dataclass(slots=True)
class Execution:
    data: ChatInput
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    mcp: MCPClient
    model: Model | None
    emit_event: Callable[[ChatEvent], Awaitable[None]]
    usage: Usage = field(default_factory=Usage)
    seen: set[str] = field(default_factory=set)

    async def emit(self, event: EventName, **data: object) -> None:
        await self.emit_event(ChatEvent(event=event, data=public_data(data)))

    async def infer(self, messages: list[BaseMessage], declarations: list[dict]) -> AIMessage:
        if self.model is None:
            raise ToolFailure("model_unavailable")
        for attempt in range(self.settings.agent_max_retries + 1):
            if self.usage.requests >= self.settings.agent_max_model_calls:
                raise ToolFailure("model_call_limit")
            self.usage.requests += 1
            try:
                async with asyncio.timeout(self.settings.agent_tool_timeout_seconds):
                    response = await self.model.invoke(messages, declarations)
                self.usage.record(response)
                if not response.tool_calls:
                    raise ValueError("Missing native tool call")
                allowed = {tool["function"]["name"] for tool in declarations}
                self.usage.native_tools.extend(
                    call["name"] for call in response.tool_calls if call["name"] in allowed
                )
                return response
            except ModelRateLimited as exc:
                self.usage.requests -= int(not exc.request_sent)
                raise ToolFailure("model_rate_limited") from exc
            except ModelUnavailable as exc:
                raise ToolFailure("model_unavailable") from exc
            except Exception as exc:
                if attempt >= self.settings.agent_max_retries:
                    raise ToolFailure("model_unavailable") from exc
                self.usage.retries += 1
                await asyncio.sleep(0.15 * (2**attempt))
        raise AssertionError("Unreachable model retry state")

    async def reserve(self, key: str) -> None:
        # Persist before dispatch. A worker restart never blindly repeats a mutation.
        async with self.sessions() as db:
            turn = await db.get(ChatTurn, (self.data.conversation_id, self.data.client_message_id))
            if turn is None or key in turn.effects:
                raise ToolFailure("mutation_already_attempted")
            turn.effects = turn.effects | {key: "started"}
            await db.commit()

    async def call(self, name: str, args: dict | None = None) -> dict:
        params = args or {}
        self.mcp.validate(name, params)
        fingerprint = sha256(
            json.dumps([name, params], sort_keys=True, default=str).encode()
        ).hexdigest()
        if fingerprint in self.seen:
            raise ToolFailure("duplicate_tool_call")
        self.seen.add(fingerprint)
        write = name not in READS
        if self.usage.tools >= self.settings.agent_max_tool_calls:
            raise ToolFailure("tool_call_limit")
        if write:
            await self.reserve(fingerprint)
        for attempt in range(1 if write else self.settings.agent_max_retries + 1):
            if self.usage.tools >= self.settings.agent_max_tool_calls:
                raise ToolFailure("tool_call_limit")
            self.usage.tools += 1
            start = perf_counter()
            await self.emit(
                "tool_start", name=name, summary=TOOL_LABELS.get(name, "Updating your request")
            )
            try:
                result = await self.mcp.call(name, params)
            except ToolFailure as exc:
                if write and exc.code == "invalid_tool_output":
                    exc = ToolFailure("mutation_outcome_unknown")
                await self.emit(
                    "tool_result",
                    name=name,
                    status="error",
                    code=exc.code,
                    required_action=exc.required_action,
                    duration_ms=round((perf_counter() - start) * 1000),
                )
                raise exc
            except Exception as exc:
                code = "mutation_outcome_unknown" if write else "tool_unavailable"
                await self.emit(
                    "tool_result",
                    name=name,
                    status="error",
                    code=code,
                    duration_ms=round((perf_counter() - start) * 1000),
                )
                if write or attempt >= self.settings.agent_max_retries:
                    raise ToolFailure(code) from exc
                self.usage.retries += 1
                await asyncio.sleep(0.15 * (2**attempt))
            else:
                await self.emit(
                    "tool_result",
                    name=name,
                    status="ok",
                    count=len(result["items"]) if isinstance(result.get("items"), list) else None,
                    duration_ms=round((perf_counter() - start) * 1000),
                )
                return result
        raise AssertionError("Unreachable tool retry state")
