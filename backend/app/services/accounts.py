import re
import secrets
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from hmac import digest
from uuid import UUID

from anyio import CapacityLimiter, to_thread
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app.core.identity import AccountType, TokenPurpose, UserContext
from app.models.identity import ApiToken, Session, User, UserProfile, utc_now
from app.schemas.identity import Login, SignUp

SESSION_COOKIE = "twiggy_session"
SESSION_FORMAT = re.compile(r"s_[A-Za-z0-9_-]{43}")
BEARER_FORMAT = re.compile(r"tg_[A-Za-z0-9_-]{43}")


class PasswordService:
    def __init__(self, concurrency: int = 4) -> None:
        self.hasher = PasswordHasher()
        self.limiter = CapacityLimiter(concurrency)
        self.dummy_hash = ""

    async def prepare(self) -> None:
        self.dummy_hash = await self.hash(secrets.token_urlsafe(32))

    async def hash(self, password: str) -> str:
        return await to_thread.run_sync(self.hasher.hash, password, limiter=self.limiter)

    async def verify(self, password: str, password_hash: str | None) -> bool:
        try:
            valid = await to_thread.run_sync(
                self.hasher.verify, password_hash or self.dummy_hash, password, limiter=self.limiter
            )
        except (VerificationError, InvalidHashError):
            return False
        return valid and password_hash is not None


@dataclass(frozen=True, slots=True)
class BrowserIdentity:
    user: User
    session_id: UUID
    csrf_token: str

    @property
    def context(self) -> UserContext:
        return UserContext(self.user.id, AccountType(self.user.account_type))


def token_digest(raw: str) -> bytes:
    return sha256(raw.encode("ascii")).digest()


def csrf_for_session(raw: str) -> str:
    return digest(raw.encode("ascii"), b"twiggy-genie/csrf/v1", "sha256").hex()


async def create_regular_user(db: AsyncSession, data: SignUp, passwords: PasswordService) -> User:
    password_hash = await passwords.hash(data.password.get_secret_value())
    user = await db.scalar(
        insert(User)
        .values(
            email=data.email.casefold(),
            full_name=data.full_name,
            password_hash=password_hash,
            account_type=AccountType.REGULAR,
        )
        .on_conflict_do_nothing(constraint="uq_users_email")
        .returning(User)
    )
    if user is None:
        raise HTTPException(409)
    db.add(UserProfile(user_id=user.id))
    return user


async def check_login(db: AsyncSession, data: Login, passwords: PasswordService) -> User:
    user = await db.scalar(select(User).where(User.email == data.email.casefold()))
    password = data.password.get_secret_value()
    stored_hash = user.password_hash if user else None
    valid = await passwords.verify(password, stored_hash)
    if not valid or user is None or not user.is_active or stored_hash is None:
        raise HTTPException(401)
    if passwords.hasher.check_needs_rehash(stored_hash):
        user.password_hash = await passwords.hash(password)
    return user


async def issue_session(db: AsyncSession, user: User, ttl: int, previous: str | None) -> str:
    now = utc_now()
    if previous and SESSION_FORMAT.fullmatch(previous):
        await db.execute(
            update(Session)
            .where(Session.token_digest == token_digest(previous), Session.revoked_at.is_(None))
            .values(revoked_at=now)
        )
    raw = "s_" + secrets.token_urlsafe(32)
    db.add(
        Session(
            user_id=user.id, token_digest=token_digest(raw), expires_at=now + timedelta(seconds=ttl)
        )
    )
    await db.commit()
    return raw


async def resolve_browser_session(db: AsyncSession, raw: str | None) -> BrowserIdentity:
    if raw and SESSION_FORMAT.fullmatch(raw):
        row = (
            await db.execute(
                select(Session.id, User)
                .join(User, User.id == Session.user_id)
                .where(
                    Session.token_digest == token_digest(raw),
                    Session.revoked_at.is_(None),
                    Session.expires_at > utc_now(),
                    User.is_active,
                    User.account_type == AccountType.REGULAR,
                )
            )
        ).one_or_none()
        if row is not None:
            return BrowserIdentity(row[1], row[0], csrf_for_session(raw))
    raise HTTPException(401)


async def revoke_session(db: AsyncSession, identity: BrowserIdentity) -> None:
    await db.execute(
        update(Session)
        .where(Session.id == identity.session_id, Session.revoked_at.is_(None))
        .values(revoked_at=utc_now())
    )
    await db.commit()


async def issue_api_token(
    db: AsyncSession, context: UserContext, purpose: TokenPurpose, label: str, ttl: int
) -> tuple[ApiToken, str]:
    raw = "tg_" + secrets.token_urlsafe(32)
    token = ApiToken(
        user_id=context.user_id,
        token_digest=token_digest(raw),
        prefix=raw[:11],
        label=label,
        purpose=purpose,
        expires_at=utc_now() + timedelta(seconds=ttl),
    )
    db.add(token)
    await db.flush()
    return token, raw


async def resolve_bearer_token(
    db: AsyncSession, raw: str | None, *, allow_agent: bool = False
) -> UserContext:
    denied = HTTPException(401, headers={"WWW-Authenticate": "Bearer"})
    if raw is None or not BEARER_FORMAT.fullmatch(raw):
        raise denied
    now = utc_now()
    row = (
        await db.execute(
            select(ApiToken.id, ApiToken.last_used_at, User.id, User.account_type)
            .join(User, User.id == ApiToken.user_id)
            .where(
                ApiToken.token_digest == token_digest(raw),
                ApiToken.revoked_at.is_(None),
                ApiToken.expires_at > now,
                User.is_active,
                or_(
                    (ApiToken.purpose == TokenPurpose.MCP)
                    & (User.account_type == AccountType.REGULAR),
                    (ApiToken.purpose == TokenPurpose.EVALUATION)
                    & (User.account_type == AccountType.EVALUATION),
                    (ApiToken.purpose == TokenPurpose.AGENT) & allow_agent,
                ),
            )
        )
    ).one_or_none()
    if row is None:
        raise denied
    token_id, last_used_at, user_id, account_type = row
    threshold = now - timedelta(minutes=5)
    if last_used_at is None or last_used_at < threshold:
        await db.execute(
            update(ApiToken)
            .where(
                ApiToken.id == token_id,
                ApiToken.revoked_at.is_(None),
                or_(ApiToken.last_used_at.is_(None), ApiToken.last_used_at < threshold),
            )
            .values(last_used_at=now)
        )
        await db.commit()
    return UserContext(user_id, AccountType(account_type))


async def list_api_tokens(db: AsyncSession, context: UserContext) -> list[ApiToken]:
    return list(
        await db.scalars(
            select(ApiToken)
            .where(ApiToken.user_id == context.user_id, ApiToken.purpose == TokenPurpose.MCP)
            .order_by(ApiToken.created_at.desc(), ApiToken.id)
        )
    )


async def revoke_api_token(db: AsyncSession, context: UserContext, token_id: UUID) -> None:
    token = await db.scalar(
        select(ApiToken)
        .where(
            ApiToken.id == token_id,
            ApiToken.user_id == context.user_id,
            ApiToken.purpose == TokenPurpose.MCP,
        )
        .with_for_update()
    )
    if token is None:
        raise HTTPException(404)
    if token.revoked_at is None:
        token.revoked_at = utc_now()
    await db.commit()
