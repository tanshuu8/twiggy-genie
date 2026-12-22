from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=utc_now
    )


class User(Timestamps, Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        CheckConstraint(
            "(account_type = 'regular' AND email IS NOT NULL AND password_hash IS NOT NULL)"
            " OR (account_type = 'evaluation' AND email IS NULL AND password_hash IS NULL)",
            name="ck_users_account_credentials",
        ),
        CheckConstraint(
            "email IS NULL OR (btrim(email) <> '' AND email = btrim(email)"
            " AND email = lower(email))",
            name="ck_users_email_normalized",
        ),
        Index(
            "ix_users_evaluation_created",
            "created_at",
            postgresql_where=text("account_type = 'evaluation'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str | None] = mapped_column(String(320))
    full_name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str | None] = mapped_column(String(255))
    account_type: Mapped[str] = mapped_column(String(16))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=true())


class UserProfile(Timestamps, Base):
    __tablename__ = "user_profiles"
    __table_args__ = (
        CheckConstraint(
            "diet IN ('veg', 'jain', 'eggetarian', 'nonveg')", name="ck_user_profiles_diet"
        ),
        CheckConstraint(
            "city IN ('Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune')",
            name="ck_user_profiles_city",
        ),
        CheckConstraint("budget_paise >= 0", name="ck_user_profiles_budget"),
        CheckConstraint(
            "preferred_spice_level BETWEEN 0 AND 5", name="ck_user_profiles_spice_level"
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    diet: Mapped[str | None] = mapped_column(String(11))
    city: Mapped[str | None] = mapped_column(String(12))
    budget_paise: Mapped[int | None] = mapped_column(BigInteger)
    preferred_spice_level: Mapped[int | None] = mapped_column(SmallInteger)
    preferred_cuisines: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), default=list, server_default=text("'{}'")
    )


class Address(Timestamps, Base):
    __tablename__ = "addresses"
    __table_args__ = (
        CheckConstraint(
            "city IN ('Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune')",
            name="ck_addresses_city",
        ),
        CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL)"
            " OR (latitude IS NOT NULL AND longitude IS NOT NULL"
            " AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)",
            name="ck_addresses_coordinates",
        ),
        CheckConstraint(
            "(latitude IS NULL AND coordinate_source IS NULL)"
            " OR (latitude IS NOT NULL AND coordinate_source IS NOT NULL"
            " AND coordinate_source IN ('manual', 'evaluation_city_reference'))",
            name="ck_addresses_coordinate_source",
        ),
        Index("ix_addresses_owner_created", "user_id", "created_at"),
        Index(
            "uq_addresses_default_user", "user_id", unique=True, postgresql_where=text("is_default")
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(60))
    details: Mapped[str] = mapped_column(Text)
    city: Mapped[str] = mapped_column(String(12))
    postal_code: Mapped[str | None] = mapped_column(String(12))
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]
    coordinate_source: Mapped[str | None] = mapped_column(String(25))
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))


class Allergen(Base):
    __tablename__ = "allergens"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)


class UserAllergen(Base):
    __tablename__ = "user_allergens"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    allergen_id: Mapped[int] = mapped_column(ForeignKey("allergens.id"), primary_key=True)


class Credential:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_digest: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True)


class Session(Credential, Base):
    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint("octet_length(token_digest) = 32", name="ck_sessions_digest_length"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class ApiToken(Credential, Base):
    __tablename__ = "api_tokens"
    __table_args__ = (
        CheckConstraint("purpose IN ('mcp', 'evaluation', 'agent')", name="ck_api_tokens_purpose"),
        CheckConstraint("octet_length(token_digest) = 32", name="ck_api_tokens_digest_length"),
        Index("ix_api_tokens_owner_created", "user_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    prefix: Mapped[str] = mapped_column(String(11))
    label: Mapped[str] = mapped_column(String(80))
    purpose: Mapped[str] = mapped_column(String(16))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuthRateLimit(Base):
    __tablename__ = "auth_rate_limits"
    __table_args__ = (CheckConstraint("attempts > 0", name="ck_auth_rate_limits_attempts"),)

    key: Mapped[bytes] = mapped_column(LargeBinary(32), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int]
