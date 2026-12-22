"""Persist consent receipts and conversation metadata."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261222_agent"
down_revision = "20261221_search"
branch_labels = None
depends_on = None

CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")


def create_langgraph_schema() -> None:
    # Final schema for langgraph-checkpoint-postgres 3.3.0 through migration v9.
    # Materialize it in the application migration before any chat requests can run.
    op.execute("CREATE TABLE checkpoint_migrations (v INTEGER PRIMARY KEY)")
    op.execute("""
        CREATE TABLE checkpoints (
            thread_id TEXT NOT NULL,
            checkpoint_ns TEXT NOT NULL DEFAULT '',
            checkpoint_id TEXT NOT NULL,
            parent_checkpoint_id TEXT,
            type TEXT,
            checkpoint JSONB NOT NULL,
            metadata JSONB NOT NULL DEFAULT '{}',
            PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
        )
    """)
    op.execute("""
        CREATE TABLE checkpoint_blobs (
            thread_id TEXT NOT NULL,
            checkpoint_ns TEXT NOT NULL DEFAULT '',
            channel TEXT NOT NULL,
            version TEXT NOT NULL,
            type TEXT NOT NULL,
            blob BYTEA,
            PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
        )
    """)
    op.execute("""
        CREATE TABLE checkpoint_writes (
            thread_id TEXT NOT NULL,
            checkpoint_ns TEXT NOT NULL DEFAULT '',
            checkpoint_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            idx INTEGER NOT NULL,
            channel TEXT NOT NULL,
            type TEXT,
            blob BYTEA NOT NULL,
            task_path TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
        )
    """)
    for table in CHECKPOINT_TABLES:
        op.create_index(f"{table}_thread_id_idx", table, ["thread_id"])
    op.execute("INSERT INTO checkpoint_migrations (v) SELECT generate_series(0, 9)")


def timestamps() -> tuple[sa.Column, sa.Column]:
    return tuple(
        sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)
        for name in ("created_at", "updated_at")
    )


def upgrade() -> None:
    op.drop_constraint("ck_api_tokens_purpose", "api_tokens", type_="check")
    op.create_check_constraint(
        "ck_api_tokens_purpose", "api_tokens", "purpose IN ('mcp', 'evaluation', 'agent')"
    )
    op.create_table(
        "chat_conversations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("title", sa.String(100), nullable=False),
        *timestamps(),
    )
    op.create_index("ix_chat_conversations_user_id", "chat_conversations", ["user_id"])
    op.create_table(
        "chat_turns",
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("chat_conversations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("input_mode", sa.String(10), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("events", JSONB(), nullable=False),
        sa.Column("effects", JSONB(), nullable=False),
        *timestamps(),
    )
    op.create_table(
        "chat_approvals",
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("chat_conversations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("issuing_turn", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmation_id", sa.String(100), nullable=False),
        sa.Column("warning_id", sa.String(100)),
    )
    op.create_index("ix_chat_approvals_expires_at", "chat_approvals", ["expires_at"])
    create_langgraph_schema()


def downgrade() -> None:
    for table in (*CHECKPOINT_TABLES, "checkpoint_migrations"):
        op.drop_table(table)
    for table in ("chat_approvals", "chat_turns", "chat_conversations"):
        op.drop_table(table)
    op.execute("DELETE FROM api_tokens WHERE purpose = 'agent'")
    op.drop_constraint("ck_api_tokens_purpose", "api_tokens", type_="check")
    op.create_check_constraint(
        "ck_api_tokens_purpose", "api_tokens", "purpose IN ('mcp', 'evaluation')"
    )
