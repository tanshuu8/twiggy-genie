from typing import Annotated, Literal, TypedDict


class Message(TypedDict):
    role: Literal["user", "assistant"]
    text: str


def retain_messages(previous: list[Message], new: list[Message]) -> list[Message]:
    return (previous + new)[-16:]


class AgentState(TypedDict, total=False):
    user_ref: str
    thread_id: str
    turn_id: str
    message: str
    messages: Annotated[list[Message], retain_messages]
    intent: dict
    constraints: dict
    discovery: dict
    displayed: list[dict]
    displayed_restaurants: list[dict]
    menu_restaurant: str | None
    selected_line: str | None
    selected_dish: str | None
    cart_version: int | None
    last_order: str | None
    pending: dict | None
    clarify: str | None
    answer: str
    hinges: bool
    tool_count: int
    model_count: int
    retries: int
    last_error: str | None
    pending_edit: bool
    prior_authorized: bool
    approval_reply: str | None
    next_step: Literal["preview", "approval", "respond", "understand"]
