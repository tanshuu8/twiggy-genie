from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.identity import UserContext
from app.search.hybrid_search import SearchRuntime
from app.services.accounts import resolve_bearer_token
from app.services.carts import Clock

type SessionFactory = Callable[[], async_sessionmaker[AsyncSession] | None]


@dataclass(frozen=True, slots=True)
class MCPRequest:
    user: UserContext
    sessions: async_sessionmaker[AsyncSession]
    settings: Settings
    clock: Clock
    request_id: str
    search: SearchRuntime


class MCPAuthentication:
    def __init__(
        self,
        app: ASGIApp,
        sessions: SessionFactory,
        settings: Settings,
        clock: Clock,
        search: Callable[[], SearchRuntime],
    ) -> None:
        self.app = app
        self.sessions = sessions
        self.settings = settings
        self.clock = clock
        self.search = search

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope)
        factory = self.sessions()
        authorization = request.headers.getlist("authorization")
        scheme, _, credential = (
            authorization[0].partition(" ") if len(authorization) == 1 else ("", "", "")
        )
        try:
            if scheme.lower() != "bearer" or not credential:
                raise HTTPException(401)
            if factory is None:
                raise HTTPException(503)
            async with factory() as db:
                user = await resolve_bearer_token(db, credential, allow_agent=True)
        except HTTPException as exc:
            headers = {"Cache-Control": "no-store"}
            if exc.status_code == 401:
                headers["WWW-Authenticate"] = "Bearer"
            response = JSONResponse(
                {
                    "error": {
                        "code": "unauthorized" if exc.status_code == 401 else "service_unavailable"
                    }
                },
                status_code=exc.status_code,
                headers=headers,
            )
            await response(scope, receive, send)
            return
        request.state.mcp_request = MCPRequest(
            user, factory, self.settings, self.clock, request.state.request_id, self.search()
        )

        async def private_response(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, private_response)
