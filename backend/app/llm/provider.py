from collections.abc import AsyncIterator
from typing import Protocol

from langchain_core.messages import AIMessage, BaseMessage

from app.core.config import Settings


class Model(Protocol):
    provider: str
    name: str

    async def invoke(self, messages: list[BaseMessage], tools: list[dict]) -> AIMessage: ...

    def stream(self, messages: list[BaseMessage]) -> AsyncIterator[AIMessage]: ...


def configured_model(settings: Settings) -> Model | None:
    if settings.llm_provider != "gemini" or settings.gemini_api_key is None:
        return None
    from app.llm.gemini import Gemini

    return Gemini(settings)
