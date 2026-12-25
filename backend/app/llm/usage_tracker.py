from dataclasses import dataclass, field
from time import perf_counter

from langchain_core.messages import AIMessage

from app.core.config import Settings


@dataclass(slots=True)
class Usage:
    started: float = field(default_factory=perf_counter)
    requests: int = 0
    replies: int = 0
    tools: int = 0
    retries: int = 0
    inputs: int = 0
    outputs: int = 0
    cached: int | None = None
    reasoning: int | None = None
    native_tools: list[str] = field(default_factory=list)

    def record(self, result: AIMessage) -> None:
        metadata = result.usage_metadata
        if metadata is None:
            return
        self.replies += 1
        self.inputs += metadata["input_tokens"]
        self.outputs += metadata["output_tokens"]
        cached = metadata.get("input_token_details", {}).get("cache_read")
        reasoning = metadata.get("output_token_details", {}).get("reasoning")
        if cached is not None:
            self.cached = (self.cached or 0) + cached
        if reasoning is not None:
            self.reasoning = (self.reasoning or 0) + reasoning

    def report(self, settings: Settings, provider: str | None, model: str | None) -> dict:
        known = self.requests > 0 and self.requests == self.replies
        pricing = (settings.llm_input_usd_per_million, settings.llm_output_usd_per_million)
        cost = None
        if known and pricing[0] is not None and pricing[1] is not None:
            cached = self.cached or 0
            discount = settings.llm_cached_input_usd_per_million
            if not cached or discount is not None:
                cost = round(
                    (
                        (self.inputs - cached) * pricing[0]
                        + self.outputs * pricing[1]
                        + cached * (discount or 0)
                    )
                    / 1_000_000,
                    8,
                )
        return {
            "provider": provider,
            "model": model,
            "model_requests": self.requests,
            "model_replies_with_usage": self.replies,
            "native_tool_calls": self.native_tools,
            "tool_calls": self.tools,
            "retries": self.retries,
            "input_tokens": self.inputs if known else None,
            "output_tokens": self.outputs if known else None,
            "cached_tokens": self.cached if known else None,
            "reasoning_tokens": self.reasoning if known else None,
            "estimated_cost_usd": cost,
            "duration_ms": round((perf_counter() - self.started) * 1000),
        }
