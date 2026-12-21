from fastapi import APIRouter, Depends, Request, Response

from app.api.identity import (
    AppSettings,
    Browser,
    CsrfSession,
    Db,
    Passwords,
    PresentedCookie,
    no_store,
    request_peer,
    require_browser_json,
)
from app.models.identity import User
from app.schemas.identity import BrowserSessionResponse, Login, PublicUser, SignUp
from app.services.accounts import (
    SESSION_COOKIE,
    check_login,
    create_regular_user,
    csrf_for_session,
    issue_session,
    revoke_session,
)
from app.services.auth_limits import enforce_rate_limit

router = APIRouter(prefix="/auth", tags=["identity"], dependencies=[Depends(no_store)])


def establish_cookie(
    response: Response, settings: AppSettings, user: User, raw: str
) -> BrowserSessionResponse:
    response.set_cookie(
        SESSION_COOKIE,
        raw,
        max_age=settings.auth_session_ttl_seconds,
        httponly=True,
        secure=settings.secure_auth_cookie,
        samesite=settings.auth_cookie_samesite,
        path="/",
    )
    return BrowserSessionResponse(
        user=PublicUser.model_validate(user), csrf_token=csrf_for_session(raw)
    )


@router.post("/signup", status_code=201, dependencies=[Depends(require_browser_json)])
async def signup(
    data: SignUp,
    request: Request,
    response: Response,
    db: Db,
    settings: AppSettings,
    passwords: Passwords,
    previous: PresentedCookie,
) -> BrowserSessionResponse:
    await enforce_rate_limit(
        db,
        settings.auth_rate_window_seconds,
        ((f"signup:{request_peer(request)}", settings.auth_signup_rate_limit),),
    )
    user = await create_regular_user(db, data, passwords)
    raw = await issue_session(db, user, settings.auth_session_ttl_seconds, previous)
    return establish_cookie(response, settings, user, raw)


@router.post("/login", dependencies=[Depends(require_browser_json)])
async def login(
    data: Login,
    request: Request,
    response: Response,
    db: Db,
    settings: AppSettings,
    passwords: Passwords,
    previous: PresentedCookie,
) -> BrowserSessionResponse:
    await enforce_rate_limit(
        db,
        settings.auth_rate_window_seconds,
        (
            (f"login:{request_peer(request)}", settings.auth_login_rate_limit),
            (f"login-email:{data.email.casefold()}", settings.auth_login_email_rate_limit),
        ),
    )
    user = await check_login(db, data, passwords)
    raw = await issue_session(db, user, settings.auth_session_ttl_seconds, previous)
    return establish_cookie(response, settings, user, raw)


@router.get("/me")
async def me(identity: Browser) -> BrowserSessionResponse:
    return BrowserSessionResponse(
        user=PublicUser.model_validate(identity.user), csrf_token=identity.csrf_token
    )


@router.post("/logout", status_code=204)
async def logout(response: Response, db: Db, settings: AppSettings, identity: CsrfSession) -> None:
    await revoke_session(db, identity)
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        secure=settings.secure_auth_cookie,
        samesite=settings.auth_cookie_samesite,
    )
