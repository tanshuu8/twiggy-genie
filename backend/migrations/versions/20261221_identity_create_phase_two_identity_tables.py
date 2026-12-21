"""create phase two identity tables

Revision ID: 20261221_identity
Revises: None
Create Date: 2026-12-21 14:05:26.927364
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261221_identity"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "allergens",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.bulk_insert(
        sa.table("allergens", sa.column("name", sa.String)),
        [
            {"name": "dairy"},
            {"name": "egg"},
            {"name": "gluten"},
            {"name": "peanut"},
            {"name": "shellfish"},
            {"name": "soy"},
            {"name": "tree_nut"},
        ],
    )
    op.create_table(
        "auth_rate_limits",
        sa.Column("key", sa.LargeBinary(length=32), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.CheckConstraint("attempts > 0", name="ck_auth_rate_limits_attempts"),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_index(
        op.f("ix_auth_rate_limits_window_start"), "auth_rate_limits", ["window_start"], unique=False
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("full_name", sa.String(length=100), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("account_type", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(account_type = 'regular' AND email IS NOT NULL AND password_hash IS NOT NULL)"
            " OR (account_type = 'evaluation' AND email IS NULL AND password_hash IS NULL)",
            name="ck_users_account_credentials",
        ),
        sa.CheckConstraint(
            "email IS NULL OR (btrim(email) <> '' AND email = btrim(email)"
            " AND email = lower(email))",
            name="ck_users_email_normalized",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )
    op.create_index(
        "ix_users_evaluation_created",
        "users",
        ["created_at"],
        unique=False,
        postgresql_where=sa.text("account_type = 'evaluation'"),
    )
    op.create_table(
        "addresses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("label", sa.String(length=60), nullable=False),
        sa.Column("details", sa.Text(), nullable=False),
        sa.Column("city", sa.String(length=12), nullable=False),
        sa.Column("postal_code", sa.String(length=12), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("coordinate_source", sa.String(length=25), nullable=True),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "city IN ('Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune')",
            name="ck_addresses_city",
        ),
        sa.CheckConstraint(
            "(latitude IS NULL AND coordinate_source IS NULL)"
            " OR (latitude IS NOT NULL AND coordinate_source IS NOT NULL"
            " AND coordinate_source IN ('manual', 'evaluation_city_reference'))",
            name="ck_addresses_coordinate_source",
        ),
        sa.CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL)"
            " OR (latitude IS NOT NULL AND longitude IS NOT NULL"
            " AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)",
            name="ck_addresses_coordinates",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_addresses_owner_created", "addresses", ["user_id", "created_at"], unique=False
    )
    op.create_index(
        "uq_addresses_default_user",
        "addresses",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )
    op.create_table(
        "api_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("prefix", sa.String(length=11), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("token_digest", sa.LargeBinary(length=32), nullable=False),
        sa.CheckConstraint("purpose IN ('mcp', 'evaluation')", name="ck_api_tokens_purpose"),
        sa.CheckConstraint("octet_length(token_digest) = 32", name="ck_api_tokens_digest_length"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_digest"),
    )
    op.create_index(op.f("ix_api_tokens_expires_at"), "api_tokens", ["expires_at"], unique=False)
    op.create_index(
        "ix_api_tokens_owner_created", "api_tokens", ["user_id", "created_at"], unique=False
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("token_digest", sa.LargeBinary(length=32), nullable=False),
        sa.CheckConstraint("octet_length(token_digest) = 32", name="ck_sessions_digest_length"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_digest"),
    )
    op.create_index(op.f("ix_sessions_expires_at"), "sessions", ["expires_at"], unique=False)
    op.create_index(op.f("ix_sessions_user_id"), "sessions", ["user_id"], unique=False)
    op.create_table(
        "user_allergens",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("allergen_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["allergen_id"],
            ["allergens.id"],
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "allergen_id"),
    )
    op.create_table(
        "user_profiles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("diet", sa.String(length=11), nullable=True),
        sa.Column("city", sa.String(length=12), nullable=True),
        sa.Column("budget_paise", sa.BigInteger(), nullable=True),
        sa.Column("preferred_spice_level", sa.SmallInteger(), nullable=True),
        sa.Column(
            "preferred_cuisines",
            postgresql.ARRAY(sa.String(length=32)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "city IN ('Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune')",
            name="ck_user_profiles_city",
        ),
        sa.CheckConstraint(
            "diet IN ('veg', 'jain', 'eggetarian', 'nonveg')", name="ck_user_profiles_diet"
        ),
        sa.CheckConstraint("budget_paise >= 0", name="ck_user_profiles_budget"),
        sa.CheckConstraint(
            "preferred_spice_level BETWEEN 0 AND 5", name="ck_user_profiles_spice_level"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    op.drop_table("user_profiles")
    op.drop_table("user_allergens")
    op.drop_index(op.f("ix_sessions_user_id"), table_name="sessions")
    op.drop_index(op.f("ix_sessions_expires_at"), table_name="sessions")
    op.drop_table("sessions")
    op.drop_index("ix_api_tokens_owner_created", table_name="api_tokens")
    op.drop_index(op.f("ix_api_tokens_expires_at"), table_name="api_tokens")
    op.drop_table("api_tokens")
    op.drop_index(
        "uq_addresses_default_user", table_name="addresses", postgresql_where=sa.text("is_default")
    )
    op.drop_index("ix_addresses_owner_created", table_name="addresses")
    op.drop_table("addresses")
    op.drop_index(
        "ix_users_evaluation_created",
        table_name="users",
        postgresql_where=sa.text("account_type = 'evaluation'"),
    )
    op.drop_table("users")
    op.drop_index(op.f("ix_auth_rate_limits_window_start"), table_name="auth_rate_limits")
    op.drop_table("auth_rate_limits")
    op.drop_table("allergens")
