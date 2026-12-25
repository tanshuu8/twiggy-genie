from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.identity import Cuisine
from app.guardrails.context import RequestConstraints
from app.schemas.identity import CityInput, Input

type Action = Literal[
    "discover",
    "recommend",
    "menu",
    "similar",
    "add",
    "quantity",
    "remove",
    "replace",
    "clear",
    "cart",
    "checkout",
    "track",
    "cancel",
    "history",
    "usual",
    "reorder",
    "question",
]
type EventName = Literal[
    "message_start",
    "tool_start",
    "tool_result",
    "text_delta",
    "recommendations",
    "cart_updated",
    "cart_switch_required",
    "order_preview",
    "confirmation_required",
    "clarification_required",
    "order_placed",
    "order_status",
    "error",
    "message_end",
]


class Intent(Input):
    action: Action
    constraints: RequestConstraints = Field(default_factory=RequestConstraints)
    city: CityInput | None = None
    cuisine: Cuisine | None = None
    query: Annotated[str, StringConstraints(max_length=100)] | None = None
    reference: Annotated[str, StringConstraints(max_length=100)] | None = None
    quantity: Annotated[int, Field(strict=True, ge=1, le=99)] | None = None
    min_spice: int | None = Field(default=None, ge=0, le=5)
    max_spice: int | None = Field(default=None, ge=0, le=5)
    max_eta_minutes: int | None = Field(default=None, ge=0, le=1440)
    min_rating: float | None = Field(default=None, ge=0, le=5)
    excluded_ingredients: list[str] = Field(default_factory=list, max_length=10)
    checkout_after: bool = False


class ToolCall(Input):
    name: str
    arguments: dict


class ChatInput(Input):
    conversation_id: UUID
    client_message_id: UUID
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    input_mode: Literal["text", "voice"] = "text"
    address_id: UUID | None = None


class ConversationCreate(Input):
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = "New chat"


class ConversationInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ChatEvent(BaseModel):
    event: EventName
    data: dict


class TurnInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    message: str
    input_mode: Literal["text", "voice"]
    status: str
    events: list[ChatEvent]
    created_at: datetime


class ConversationDetail(ConversationInfo):
    turns: list[TurnInfo]
