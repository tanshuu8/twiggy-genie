import json

import httpx
import pytest
from groq import AsyncGroq
from langchain_core.messages import HumanMessage
from pydantic import SecretStr

from app.core.config import Settings
from app.llm.groq import Groq
from app.llm.provider import ModelUnavailable, configured_model

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "test_lookup",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    }
]


def test_provider_defaults_to_groq_without_requiring_a_key_for_startup() -> None:
    settings = Settings(_env_file=None)
    assert settings.llm_model == "openai/gpt-oss-120b"
    assert configured_model(settings) is None


@pytest.mark.asyncio
async def test_native_tool_arguments_and_rate_limit_cooldown() -> None:
    bodies = []

    def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        if len(bodies) > 1:
            return httpx.Response(
                429, headers={"Retry-After": "5"}, json={"error": {"message": "quota"}}
            )
        return httpx.Response(
            200,
            json={
                "id": "test",
                "object": "chat.completion",
                "created": 1,
                "model": "openai/gpt-oss-120b",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_test",
                                    "type": "function",
                                    "function": {
                                        "name": "test_lookup",
                                        "arguments": '{"query":"dosa"}',
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 25, "completion_tokens": 8, "total_tokens": 33},
            },
        )

    adapter = Groq(Settings(_env_file=None, groq_api_key=SecretStr("synthetic")))
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        sdk = AsyncGroq(api_key="synthetic", http_client=http, max_retries=0)
        adapter.client.async_client = sdk.chat.completions
        result = await adapter.invoke([HumanMessage(content="Find dosa")], TOOLS)
        assert result.tool_calls[0]["id"] == "call_test"
        assert result.tool_calls[0]["args"] == {"query": "dosa"}
        assert result.usage_metadata is not None
        assert result.usage_metadata["total_tokens"] == 33
        assert bodies[0]["tool_choice"] == "required"
        assert bodies[0]["include_reasoning"] is False
        assert bodies[0]["reasoning_effort"] == "low"
        for _ in range(2):
            with pytest.raises(ModelUnavailable):
                await adapter.invoke([HumanMessage(content="Find dosa")], TOOLS)
        assert len(bodies) == 2
