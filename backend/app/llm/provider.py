from collections.abc import AsyncIterator
from typing import Protocol

from langchain_core.messages import AIMessage, BaseMessage

from app.core.config import Settings


class Model(Protocol):
    provider: str
    name: str

    async def invoke(self, messages: list[BaseMessage], tools: list[dict]) -> AIMessage: ...

    def stream(self, messages: list[BaseMessage]) -> AsyncIterator[AIMessage]: ...


class ModelUnavailable(Exception):
    """Provider failure that should fall back without retrying."""


class ModelRateLimited(ModelUnavailable):
    """The provider rejected the call or an existing cooldown is active."""

    def __init__(self, message: str, *, request_sent: bool = True) -> None:
        super().__init__(message)
        self.request_sent = request_sent


def configured_model(settings: Settings) -> Model | None:
    if settings.llm_provider != "groq" or settings.groq_api_key is None:
        return None
    from app.llm.groq import Groq

    return Groq(settings)
