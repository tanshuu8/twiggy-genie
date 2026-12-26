from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from starlette.exceptions import HTTPException
from starlette.responses import StreamingResponse

from app.agent.memory import conversation
from app.agent.runtime import ChatRuntime
from app.agent.schemas import ChatInput, ConversationCreate, ConversationDetail, ConversationInfo
from app.api.identity import Db, commerce_user, no_store
from app.core.identity import UserContext

router = APIRouter(prefix="/chat", tags=["chat"], dependencies=[Depends(no_store)])
ChatUser = Annotated[UserContext, Depends(commerce_user)]


def chat_runtime(request: Request) -> ChatRuntime:
    runtime = request.app.state.chat
    if runtime is None:
        raise HTTPException(503)
    return runtime


Chat = Annotated[ChatRuntime, Depends(chat_runtime)]


@router.post("/conversations", status_code=201)
async def create(db: Db, user: ChatUser, data: ConversationCreate) -> ConversationInfo:
    return await conversation.create(db, user, data.title)


@router.get("/conversations")
async def list_conversations(db: Db, user: ChatUser) -> list[ConversationInfo]:
    return await conversation.conversations(db, user)


@router.get("/conversations/{conversation_id}")
async def detail(conversation_id: UUID, db: Db, user: ChatUser) -> ConversationDetail:
    return await conversation.detail(db, user, conversation_id)


@router.delete("/conversations/{conversation_id}", status_code=204)
async def remove(conversation_id: UUID, user: ChatUser, runtime: Chat) -> Response:
    await runtime.remove(user, conversation_id)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/stream")
async def stream(data: ChatInput, user: ChatUser, runtime: Chat, db: Db) -> StreamingResponse:
    # Authentication is complete. Don't hold a pooled connection during the SSE response.
    await db.close()
    await runtime.start(user, data)
    return StreamingResponse(
        runtime.events(data),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )
