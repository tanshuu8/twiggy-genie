from datetime import datetime

from sqlalchemy import delete

from app.agent.execution import Execution
from app.agent.mcp_client import ToolFailure, public_data
from app.models.chat import ChatApproval
from app.models.identity import utc_now


async def clear_receipt(context: Execution) -> None:
    async with context.sessions() as db:
        await db.execute(
            delete(ChatApproval).where(ChatApproval.conversation_id == context.data.conversation_id)
        )
        await db.commit()


async def store_preview(context: Execution, preview: dict) -> dict:
    async with context.sessions() as db:
        await db.execute(
            delete(ChatApproval).where(
                (ChatApproval.conversation_id == context.data.conversation_id)
                | (ChatApproval.expires_at <= utc_now())
            )
        )
        db.add(
            ChatApproval(
                conversation_id=context.data.conversation_id,
                issuing_turn=context.data.client_message_id,
                expires_at=datetime.fromisoformat(preview["expires_at"]),
                confirmation_id=preview["confirmation_id"],
            )
        )
        await db.commit()
    return {
        "stage": "checkout",
        "quote": public_data(preview),
        "receipt_turn": str(context.data.client_message_id),
    }


async def receipt(context: Execution, receipt_turn: str) -> ChatApproval:
    async with context.sessions() as db:
        record = await db.get(ChatApproval, context.data.conversation_id)
        if record is None:
            raise ToolFailure("confirmation_required")
        if str(record.issuing_turn) != receipt_turn:
            raise ToolFailure("confirmation_stale")
        if record.issuing_turn == context.data.client_message_id:
            raise ToolFailure("separate_approval_required")
        if record.expires_at <= utc_now():
            raise ToolFailure("confirmation_expired")
        return record


async def store_warning(context: Execution, warning_id: str) -> None:
    async with context.sessions() as db:
        record = await db.get(ChatApproval, context.data.conversation_id)
        if record is None:
            raise ToolFailure("confirmation_required")
        record.warning_id = warning_id
        record.issuing_turn = context.data.client_message_id
        await db.commit()
