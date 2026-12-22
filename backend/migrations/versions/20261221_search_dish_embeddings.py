"""Store versioned 384-dimensional dish embeddings."""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR

revision = "20261221_search"
down_revision = "20261221_guardrails"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
    op.create_table(
        "dish_embeddings",
        sa.Column(
            "dish_id",
            sa.String(24),
            sa.ForeignKey("dishes.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("model", sa.String(150), primary_key=True),
        sa.Column("revision", sa.String(100), primary_key=True),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("embedding", VECTOR(384), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("length(source_hash) = 64", name="ck_embedding_source_hash"),
        sa.CheckConstraint("vector_norm(embedding) > 0", name="ck_embedding_nonzero"),
    )


def downgrade() -> None:
    op.drop_table("dish_embeddings")
