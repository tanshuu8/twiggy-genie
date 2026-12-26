import asyncio
from collections.abc import AsyncIterator
from contextlib import nullcontext
from datetime import timedelta
from uuid import UUID

from langgraph.types import Command
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.exceptions import HTTPException

from app.agent.checkpoints import checkpoints
from app.agent.execution import Execution
from app.agent.graph import approval_decision, compile_graph
from app.agent.mcp_client import ToolFailure, delegated_client, safe_text
from app.agent.memory.conversation import advisory_key, fingerprint, owned
from app.agent.schemas import ChatEvent, ChatInput
from app.core.config import Settings
from app.core.exceptions import CommerceError
from app.core.identity import UserContext
from app.core.logging import logger
from app.llm.provider import Model
from app.llm.usage_tracker import Usage
from app.models.chat import ChatTurn
from app.models.identity import utc_now

ACTIVE = "running"


class ChatRuntime:
    def __init__(
        self, settings: Settings, sessions: async_sessionmaker[AsyncSession], model: Model | None
    ) -> None:
        self.settings = settings
        self.sessions = sessions
        self.model = model
        self.tasks: set[asyncio.Task[None]] = set()
        self.slots = (
            asyncio.Semaphore(2) if settings.app_environment == "production" else nullcontext()
        )

    async def close(self) -> None:
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def deadline(self):
        return utc_now() - timedelta(seconds=self.settings.agent_timeout_seconds + 10)

    async def start(self, user: UserContext, data: ChatInput) -> None:
        async with self.sessions() as db:
            await owned(db, user, data.conversation_id)
            previous = await db.get(ChatTurn, (data.conversation_id, data.client_message_id))
            digest = fingerprint(data)
            if previous is not None:
                if previous.fingerprint != digest:
                    raise CommerceError(
                        409, "message_id_conflict", "This message ID belongs to a different input."
                    )
                return
            if self.settings.app_environment == "production" and len(self.tasks) >= 4:
                raise HTTPException(503, headers={"Retry-After": "5"})
            locked = await db.scalar(
                text("SELECT pg_try_advisory_xact_lock(:key)"),
                {"key": advisory_key(data.conversation_id)},
            )
            if not locked:
                raise CommerceError(
                    409, "turn_in_progress", "Another turn is running in this conversation."
                )
            if await db.scalar(
                select(ChatTurn.id).where(
                    ChatTurn.conversation_id == data.conversation_id,
                    ChatTurn.status == ACTIVE,
                    ChatTurn.updated_at > self.deadline(),
                )
            ):
                raise CommerceError(
                    409, "turn_in_progress", "Another turn is running in this conversation."
                )
            db.add(
                ChatTurn(
                    conversation_id=data.conversation_id,
                    id=data.client_message_id,
                    fingerprint=digest,
                    message=safe_text(data.message),
                    input_mode=data.input_mode,
                    status=ACTIVE,
                    events=[
                        ChatEvent(
                            event="message_start",
                            data={
                                "conversation_id": str(data.conversation_id),
                                "client_message_id": str(data.client_message_id),
                            },
                        ).model_dump(mode="json")
                    ],
                    effects={},
                )
            )
            await db.commit()
        task = asyncio.create_task(self.run(user, data))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def append(self, data: ChatInput, event: ChatEvent, *, status: str | None = None) -> None:
        async with self.sessions() as db:
            turn = await db.get(ChatTurn, (data.conversation_id, data.client_message_id))
            if turn is not None:
                turn.events = [*turn.events, event.model_dump(mode="json")]
                if status:
                    turn.status = status
                await db.commit()

    async def run(self, user: UserContext, data: ChatInput) -> None:
        usage = Usage()
        status = "complete"
        try:
            async with asyncio.timeout(self.settings.agent_timeout_seconds), self.slots:
                async with self.sessions() as lock:
                    await lock.execute(
                        text("SELECT pg_advisory_xact_lock(:key)"),
                        {"key": advisory_key(data.conversation_id)},
                    )
                    conversation = await owned(lock, user, data.conversation_id)
                    conversation.updated_at = utc_now()
                    async with checkpoints(lock) as saver:
                        graph = compile_graph(saver)
                        config = {
                            "configurable": {"thread_id": str(data.conversation_id)},
                            "recursion_limit": 25,
                        }
                        snapshot = await graph.aget_state(config)
                        if snapshot.values and snapshot.values.get("user_ref") != str(user.user_id):
                            raise ToolFailure("thread_unavailable")
                        incoming = {
                            "user_ref": str(user.user_id),
                            "thread_id": str(data.conversation_id),
                            "turn_id": str(data.client_message_id),
                            "message": safe_text(data.message),
                            "next_step": "respond",
                            "approval_reply": None,
                            "pending_edit": False,
                        }
                        if snapshot.interrupts:
                            choice = approval_decision(snapshot.values, data.message)
                            if data.address_id is not None:
                                # Selecting an address invalidates the previous quote.
                                choice = "change"
                            incoming = Command(resume=choice)
                        async with delegated_client(self.sessions, user, self.settings) as mcp:
                            execution = Execution(
                                data,
                                self.settings,
                                self.sessions,
                                mcp,
                                self.model,
                                lambda event: self.append(data, event),
                                usage=usage,
                            )
                            result = await graph.ainvoke(
                                incoming, config, context=execution, durability="sync"
                            )
                            if result.get("__interrupt__"):
                                status = "paused"
                    await lock.commit()
        except asyncio.CancelledError:
            status = "interrupted"
        except (Exception, BaseExceptionGroup) as exc:
            status = "interrupted"
            error = "turn_timeout" if isinstance(exc, TimeoutError) else "chat_unavailable"
            if isinstance(exc, ToolFailure):
                error = exc.code
            logger.warning(
                "chat_turn_failed", extra={"error_code": error, "error_type": type(exc).__name__}
            )
            await self.append(
                data,
                ChatEvent(
                    event="error",
                    data={
                        "code": error,
                        "message": (
                            "The turn was interrupted. Check your cart or orders before retrying."
                        ),
                    },
                ),
            )
        finally:
            await self.append(
                data,
                ChatEvent(
                    event="message_end",
                    data={
                        "status": status,
                        "usage": usage.report(
                            self.settings,
                            self.model.provider if self.model else None,
                            self.model.name if self.model else None,
                        ),
                    },
                ),
                status=status,
            )

    async def events(self, data: ChatInput) -> AsyncIterator[str]:
        cursor = 0
        last_output = asyncio.get_running_loop().time()
        key = (data.conversation_id, data.client_message_id)
        while True:
            async with self.sessions() as db:
                row = await db.get(ChatTurn, key)
                if row is None:
                    return
                pending = row.events[cursor:]
                finished = row.status != ACTIVE
                if not finished and row.updated_at <= self.deadline():
                    abort = ChatEvent(event="error", data={"code": "turn_interrupted"})
                    end = ChatEvent(event="message_end", data={"status": "interrupted"})
                    # A restarted worker never reruns this message ID.
                    await db.execute(
                        update(ChatTurn)
                        .where(
                            ChatTurn.conversation_id == key[0],
                            ChatTurn.id == key[1],
                            ChatTurn.status == ACTIVE,
                            ChatTurn.updated_at <= self.deadline(),
                        )
                        .values(
                            status="interrupted",
                            events=[*row.events, abort.model_dump(), end.model_dump()],
                        )
                    )
                    await db.commit()
                    continue
            for event in pending:
                cursor += 1
                packet = ChatEvent.model_validate(event)
                yield f"id: {cursor}\nevent: {packet.event}\ndata: {packet.model_dump_json()}\n\n"
                last_output = asyncio.get_running_loop().time()
            if finished:
                return
            if asyncio.get_running_loop().time() - last_output >= 8:
                yield ": keep-alive\n\n"
                last_output = asyncio.get_running_loop().time()
            await asyncio.sleep(0.15)

    async def remove(self, user: UserContext, conversation_id: UUID) -> None:
        async with self.sessions() as db:
            conversation = await owned(db, user, conversation_id)
            locked = await db.scalar(
                text("SELECT pg_try_advisory_xact_lock(:key)"),
                {"key": advisory_key(conversation_id)},
            )
            if not locked or await db.scalar(
                select(ChatTurn.id).where(
                    ChatTurn.conversation_id == conversation_id,
                    ChatTurn.status == ACTIVE,
                    ChatTurn.updated_at > self.deadline(),
                )
            ):
                raise HTTPException(409)
            async with checkpoints(db) as saver:
                await saver.adelete_thread(str(conversation_id))
            await db.delete(conversation)
            await db.commit()
