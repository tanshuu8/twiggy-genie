"""create carts checkout and order lifecycle

Revision ID: 20261221_commerce
Revises: 20261221_catalog
Create Date: 2026-12-21 18:30:08.137019
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261221_commerce"
down_revision: str | None = "20261221_catalog"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "carts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.String(length=24), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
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
        sa.CheckConstraint("version >= 0", name="ck_carts_version"),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_table(
        "cart_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.String(length=24), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_cart_items_quantity"),
        sa.ForeignKeyConstraint(["cart_id"], ["carts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["dish_id"],
            ["dishes.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),
    )
    op.create_table(
        "order_confirmations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("cart_version", sa.BigInteger(), nullable=False),
        sa.Column("address_id", sa.Uuid(), nullable=True),
        sa.Column("uses_default_address", sa.Boolean(), nullable=False),
        sa.Column("token_digest", sa.LargeBinary(length=32), nullable=False),
        sa.Column("quote_digest", sa.LargeBinary(length=32), nullable=False),
        sa.Column("approval_digest", sa.LargeBinary(length=32), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(approval_digest IS NULL) = (approved_at IS NULL) "
            "AND (approval_digest IS NULL OR octet_length(approval_digest) = 32)",
            name="ck_order_confirmations_approval",
        ),
        sa.CheckConstraint("cart_version >= 0", name="ck_order_confirmations_version"),
        sa.CheckConstraint(
            "octet_length(token_digest) = 32 AND octet_length(quote_digest) = 32",
            name="ck_order_confirmations_digests",
        ),
        sa.ForeignKeyConstraint(["address_id"], ["addresses.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["cart_id"], ["carts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_digest"),
    )
    op.create_index(
        "ix_order_confirmations_active_cart",
        "order_confirmations",
        ["cart_id"],
        unique=False,
        postgresql_where=sa.text("invalidated_at IS NULL AND consumed_at IS NULL"),
    )
    op.create_index(
        op.f("ix_order_confirmations_expires_at"),
        "order_confirmations",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_order_confirmations_user_id"), "order_confirmations", ["user_id"], unique=False
    )
    op.create_table(
        "orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("cart_version", sa.BigInteger(), nullable=False),
        sa.Column("confirmation_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.String(length=24), nullable=False),
        sa.Column("restaurant_name", sa.String(length=150), nullable=False),
        sa.Column("delivery_address", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("subtotal_paise", sa.BigInteger(), nullable=False),
        sa.Column("delivery_paise", sa.BigInteger(), nullable=False),
        sa.Column("additional_paise", sa.BigInteger(), nullable=False),
        sa.Column("total_paise", sa.BigInteger(), nullable=False),
        sa.Column("budget_paise", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(length=3), server_default=sa.text("'INR'"), nullable=False),
        sa.Column("eta_minutes", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_transition_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("simulation_offsets", postgresql.ARRAY(sa.Integer()), nullable=False),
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
            "status IN ('PLACED','ACCEPTED','PREPARING',"
            "'OUT_FOR_DELIVERY','DELIVERED','CANCELLED')",
            name="ck_orders_status",
        ),
        sa.CheckConstraint(
            "(next_transition_at IS NULL) = (status IN ('DELIVERED', 'CANCELLED'))",
            name="ck_orders_transition_due",
        ),
        sa.CheckConstraint(
            "subtotal_paise >= 0 AND delivery_paise >= 0 AND additional_paise >= 0 "
            "AND total_paise = subtotal_paise + delivery_paise + additional_paise "
            "AND currency = 'INR'",
            name="ck_orders_totals",
        ),
        sa.CheckConstraint(
            "budget_paise IS NULL OR total_paise <= budget_paise", name="ck_orders_budget"
        ),
        sa.CheckConstraint(
            "cardinality(simulation_offsets) = 4 AND array_lower(simulation_offsets, 1) = 1 "
            "AND array_position(simulation_offsets, NULL) IS NULL "
            "AND simulation_offsets[1] > 0 AND simulation_offsets[1] < simulation_offsets[2] "
            "AND simulation_offsets[2] < simulation_offsets[3] "
            "AND simulation_offsets[3] < simulation_offsets[4]",
            name="ck_orders_simulation_offsets",
        ),
        sa.CheckConstraint("eta_minutes >= 0", name="ck_orders_eta"),
        sa.ForeignKeyConstraint(
            ["cart_id"],
            ["carts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["confirmation_id"],
            ["order_confirmations.id"],
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cart_id", "cart_version", name="uq_orders_cart_version"),
        sa.UniqueConstraint("confirmation_id"),
    )
    op.create_index(
        "ix_orders_due",
        "orders",
        ["next_transition_at", "id"],
        unique=False,
        postgresql_where=sa.text("next_transition_at IS NOT NULL"),
    )
    op.create_index("ix_orders_user_placed", "orders", ["user_id", "placed_at", "id"], unique=False)
    op.create_table(
        "order_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('PLACED','ACCEPTED','PREPARING',"
            "'OUT_FOR_DELIVERY','DELIVERED','CANCELLED')",
            name="ck_order_events_status",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id", "status", name="uq_order_events_order_status"),
    )
    op.create_index("ix_order_events_order_id", "order_events", ["order_id", "id"], unique=False)
    op.create_table(
        "order_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.String(length=24), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.Column("unit_price_paise", sa.BigInteger(), nullable=False),
        sa.Column("prep_minutes", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint("prep_minutes > 0", name="ck_order_items_prep"),
        sa.CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_order_items_quantity"),
        sa.CheckConstraint("unit_price_paise >= 0", name="ck_order_items_unit_price"),
        sa.ForeignKeyConstraint(
            ["dish_id"],
            ["dishes.id"],
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id", "dish_id", name="uq_order_items_order_dish"),
    )
    op.execute(
        """
        CREATE FUNCTION protect_order_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Order snapshots and events are immutable' USING ERRCODE = '23514';
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER orders_immutable_snapshot BEFORE UPDATE OF user_id, cart_id, cart_version,
            confirmation_id, restaurant_id, restaurant_name, delivery_address, subtotal_paise,
            delivery_paise, additional_paise, total_paise, budget_paise, currency, eta_minutes,
            placed_at, simulation_offsets
        ON orders FOR EACH ROW EXECUTE FUNCTION protect_order_snapshot()
        """
    )
    for table in ("order_items", "order_events"):
        op.execute(
            f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION protect_order_snapshot()"
        )


def downgrade() -> None:
    op.drop_table("order_items")
    op.drop_index("ix_order_events_order_id", table_name="order_events")
    op.drop_table("order_events")
    op.drop_index("ix_orders_user_placed", table_name="orders")
    op.drop_index(
        "ix_orders_due",
        table_name="orders",
        postgresql_where=sa.text("next_transition_at IS NOT NULL"),
    )
    op.drop_table("orders")
    op.execute("DROP FUNCTION protect_order_snapshot()")
    op.drop_index(op.f("ix_order_confirmations_user_id"), table_name="order_confirmations")
    op.drop_index(op.f("ix_order_confirmations_expires_at"), table_name="order_confirmations")
    op.drop_index(
        "ix_order_confirmations_active_cart",
        table_name="order_confirmations",
        postgresql_where=sa.text("invalidated_at IS NULL AND consumed_at IS NULL"),
    )
    op.drop_table("order_confirmations")
    op.drop_table("cart_items")
    op.drop_table("carts")
