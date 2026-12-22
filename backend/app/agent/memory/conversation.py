from hashlib import sha256
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app.agent.mcp_client import safe_text
from app.agent.schemas import ChatInput, ConversationDetail, ConversationInfo, TurnInfo
from app.core.identity import UserContext
from app.models.chat import ChatTurn, Conversation


def advisory_key(identifier: UUID) -> int:
    return int.from_bytes(sha256(b"twiggy-chat:" + identifier.bytes).digest()[:8], signed=True)


async def owned(db: AsyncSession, user: UserContext, conversation_id: UUID) -> Conversation:
    row = await db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user.user_id,
        )
    )
    if row is None:
        raise HTTPException(404)
    return row


async def create(db: AsyncSession, user: UserContext, title: str) -> ConversationInfo:
    row = Conversation(user_id=user.user_id, title=safe_text(title) or "New chat")
    db.add(row)
    await db.commit()
    return ConversationInfo.model_validate(row)


async def conversations(db: AsyncSession, user: UserContext) -> list[ConversationInfo]:
    rows = await db.scalars(
        select(Conversation)
        .where(Conversation.user_id == user.user_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id)
        .limit(100)
    )
    return [ConversationInfo.model_validate(row) for row in rows]


async def detail(db: AsyncSession, user: UserContext, conversation_id: UUID) -> ConversationDetail:
    row = await owned(db, user, conversation_id)
    turns = list(
        await db.scalars(
            select(ChatTurn)
            .where(ChatTurn.conversation_id == row.id)
            .order_by(ChatTurn.created_at.desc(), ChatTurn.id)
            .limit(100)
        )
    )
    return ConversationDetail(
        **ConversationInfo.model_validate(row).model_dump(),
        turns=[TurnInfo.model_validate(turn) for turn in reversed(turns)],
    )


def fingerprint(data: ChatInput) -> str:
    return sha256(data.model_dump_json().encode()).hexdigest()
