from collections.abc import AsyncIterator
from time import monotonic

from groq import APIStatusError, RateLimitError
from langchain_core.messages import AIMessage, BaseMessage
from langchain_groq import ChatGroq
from langsmith import tracing_context

from app.core.config import Settings
from app.core.logging import logger
from app.llm.provider import ModelRateLimited, ModelUnavailable


class Groq:
    provider = "groq"

    def __init__(self, settings: Settings) -> None:
        self.name = settings.llm_model
        self.retry_at = 0.0
        gpt_oss = self.name.startswith("openai/gpt-oss-")
        self.client = ChatGroq(
            model=self.name,
            api_key=settings.groq_api_key,
            temperature=settings.llm_temperature,
            max_retries=0,
            max_tokens=512,
            timeout=settings.agent_tool_timeout_seconds,
            reasoning_effort="low" if gpt_oss else None,
            model_kwargs={"include_reasoning": False} if gpt_oss else {},
        )

    def check_available(self) -> None:
        if monotonic() < self.retry_at:
            raise ModelRateLimited("Groq rate-limit cooldown", request_sent=False)

    def classify(self, error: APIStatusError) -> None:
        logger.warning(
            "groq_request_failed",
            extra={"status": error.status_code, "error_type": type(error).__name__},
        )
        if isinstance(error, RateLimitError):
            value = error.response.headers.get("retry-after", "")
            seconds = int(value) if value.isascii() and value.isdecimal() else 60
            self.retry_at = monotonic() + max(1, seconds)
            raise ModelRateLimited("Groq rate limit") from error
        if error.status_code < 500:
            raise ModelUnavailable("Groq rejected the request") from error

    async def invoke(self, messages: list[BaseMessage], tools: list[dict]) -> AIMessage:
        self.check_available()
        try:
            with tracing_context(enabled=False):
                result = await self.client.bind_tools(tools, tool_choice="required").ainvoke(
                    messages, config={"callbacks": []}
                )
        except APIStatusError as exc:
            self.classify(exc)
            raise
        if not isinstance(result, AIMessage):
            raise ModelUnavailable("Invalid provider message")
        return result

    async def stream(self, messages: list[BaseMessage]) -> AsyncIterator[AIMessage]:
        self.check_available()
        try:
            with tracing_context(enabled=False):
                async for result in self.client.astream(messages, config={"callbacks": []}):
                    if isinstance(result, AIMessage):
                        yield result
        except APIStatusError as exc:
            self.classify(exc)
            raise
