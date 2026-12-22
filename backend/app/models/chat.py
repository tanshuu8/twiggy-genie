from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.identity import Timestamps


class Conversation(Timestamps, Base):
    __tablename__ = "chat_conversations"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(100))


class ChatTurn(Timestamps, Base):
    __tablename__ = "chat_turns"

    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("chat_conversations.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    message: Mapped[str] = mapped_column(Text)
    input_mode: Mapped[str] = mapped_column(String(10))
    fingerprint: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    events: Mapped[list[dict]] = mapped_column(JSONB)
    effects: Mapped[dict] = mapped_column(JSONB)


class ChatApproval(Base):
    __tablename__ = "chat_approvals"

    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("chat_conversations.id", ondelete="CASCADE"), primary_key=True
    )
    issuing_turn: Mapped[UUID]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    confirmation_id: Mapped[str] = mapped_column(String(100))
    warning_id: Mapped[str | None] = mapped_column(String(100))
