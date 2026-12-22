from collections.abc import AsyncIterator

from langchain_core.messages import AIMessage, BaseMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langsmith import tracing_context

from app.core.config import Settings


class Gemini:
    provider = "gemini"

    def __init__(self, settings: Settings) -> None:
        self.name = settings.llm_model
        self.client = ChatGoogleGenerativeAI(
            model=self.name,
            api_key=settings.gemini_api_key,
            vertexai=False,
            temperature=settings.llm_temperature,
            max_retries=0,
            max_output_tokens=1024,
            timeout=settings.agent_tool_timeout_seconds,
        )

    async def invoke(self, messages: list[BaseMessage], tools: list[dict]) -> AIMessage:
        with tracing_context(enabled=False):
            result = await self.client.bind_tools(tools, tool_choice="any").ainvoke(
                messages, config={"callbacks": []}
            )
        if not isinstance(result, AIMessage):
            raise ValueError("Invalid Gemini message")
        return result

    async def stream(self, messages: list[BaseMessage]) -> AsyncIterator[AIMessage]:
        with tracing_context(enabled=False):
            async for message in self.client.astream(messages, config={"callbacks": []}):
                if isinstance(message, AIMessage):
                    yield message
