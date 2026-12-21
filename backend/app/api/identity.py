import secrets
from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi.security import APIKeyCookie, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app.core.config import Settings
from app.core.identity import UserContext
from app.database.session import get_session
from app.services.accounts import (
    SESSION_COOKIE,
    BrowserIdentity,
    PasswordService,
    resolve_bearer_token,
    resolve_browser_session,
)

Db = Annotated[AsyncSession, Depends(get_session)]
session_cookie = APIKeyCookie(name=SESSION_COOKIE, auto_error=False)
bearer_scheme = HTTPBearer(auto_error=False)


def settings_for(request: Request) -> Settings:
    return request.app.state.settings


def password_service(request: Request) -> PasswordService:
    return request.app.state.passwords


AppSettings = Annotated[Settings, Depends(settings_for)]
Passwords = Annotated[PasswordService, Depends(password_service)]
PresentedCookie = Annotated[str | None, Depends(session_cookie)]


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def request_peer(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def check_browser_origin(request: Request, settings: AppSettings) -> None:
    origin = request.headers.get("Origin")
    if origin is not None and origin not in settings.cors_origins:
        raise HTTPException(403)


def require_browser_json(
    request: Request, _origin: Annotated[None, Depends(check_browser_origin)]
) -> None:
    media_type = request.headers.get("Content-Type", "").partition(";")[0].strip().lower()
    if media_type != "application/json":
        raise HTTPException(415)


async def get_browser_identity(db: Db, raw: PresentedCookie) -> BrowserIdentity:
    return await resolve_browser_session(db, raw)


Browser = Annotated[BrowserIdentity, Depends(get_browser_identity)]


def cookie_user(identity: Browser) -> UserContext:
    return identity.context


def require_csrf(
    request: Request, identity: Browser, _origin: Annotated[None, Depends(check_browser_origin)]
) -> BrowserIdentity:
    supplied = request.headers.get("X-CSRF-Token", "")
    if len(supplied) != len(identity.csrf_token) or not secrets.compare_digest(
        supplied.encode("utf-8"), identity.csrf_token.encode("ascii")
    ):
        raise HTTPException(403)
    return identity


def csrf_user(identity: Annotated[BrowserIdentity, Depends(require_csrf)]) -> UserContext:
    return identity.context


async def bearer_user(
    db: Db,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> UserContext:
    """Reusable security dependency for the planned MCP transport."""
    return await resolve_bearer_token(db, credentials.credentials if credentials else None)


async def commerce_user(
    request: Request,
    db: Db,
    cookie: PresentedCookie,
    settings: AppSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> UserContext:
    if "Authorization" in request.headers:
        return await resolve_bearer_token(db, credentials.credentials if credentials else None)
    identity = await resolve_browser_session(db, cookie)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        check_browser_origin(request, settings)
        require_csrf(request, identity, None)
    return identity.context


CookieUser = Annotated[UserContext, Depends(cookie_user)]
CookieMutation = Annotated[UserContext, Depends(csrf_user)]
CsrfSession = Annotated[BrowserIdentity, Depends(require_csrf)]
