from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.identity import Timestamps


class OrderStatus(StrEnum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


STATUS_CHECK = (
    "status IN ('PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED','CANCELLED')"
)


class Cart(Timestamps, Base):
    __tablename__ = "carts"
    __table_args__ = (CheckConstraint("version >= 0", name="ck_carts_version"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"))
    version: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    policy_constraints: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    budget_revision: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),
        CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_cart_items_quantity"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    cart_id: Mapped[UUID] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"))
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int] = mapped_column(SmallInteger)


class OrderConfirmation(Base):
    __tablename__ = "order_confirmations"
    __table_args__ = (
        CheckConstraint(
            "octet_length(token_digest) = 32 AND octet_length(quote_digest) = 32",
            name="ck_order_confirmations_digests",
        ),
        CheckConstraint(
            "(approval_digest IS NULL) = (approved_at IS NULL) "
            "AND (approval_digest IS NULL OR octet_length(approval_digest) = 32)",
            name="ck_order_confirmations_approval",
        ),
        CheckConstraint("cart_version >= 0", name="ck_order_confirmations_version"),
        CheckConstraint(
            "(warning_digest IS NULL) = (initial_confirmed_at IS NULL) "
            "AND (warning_digest IS NULL OR octet_length(warning_digest) = 32)",
            name="ck_order_confirmations_warning",
        ),
        Index(
            "ix_order_confirmations_active_cart",
            "cart_id",
            postgresql_where=text("invalidated_at IS NULL AND consumed_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    cart_id: Mapped[UUID] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"))
    cart_version: Mapped[int] = mapped_column(BigInteger)
    address_id: Mapped[UUID | None] = mapped_column(ForeignKey("addresses.id", ondelete="SET NULL"))
    uses_default_address: Mapped[bool]
    token_digest: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True)
    quote_digest: Mapped[bytes] = mapped_column(LargeBinary(32))
    approval_digest: Mapped[bytes | None] = mapped_column(LargeBinary(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    initial_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    warning_digest: Mapped[bytes | None] = mapped_column(LargeBinary(32))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Order(Timestamps, Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("cart_id", "cart_version", name="uq_orders_cart_version"),
        CheckConstraint(STATUS_CHECK, name="ck_orders_status"),
        CheckConstraint(
            "(next_transition_at IS NULL) = (status IN ('DELIVERED', 'CANCELLED'))",
            name="ck_orders_transition_due",
        ),
        CheckConstraint(
            "subtotal_paise >= 0 AND delivery_paise >= 0 AND additional_paise >= 0 "
            "AND total_paise = subtotal_paise + delivery_paise + additional_paise "
            "AND currency = 'INR'",
            name="ck_orders_totals",
        ),
        CheckConstraint("eta_minutes >= 0", name="ck_orders_eta"),
        CheckConstraint(
            "budget_paise IS NULL OR total_paise <= budget_paise", name="ck_orders_budget"
        ),
        CheckConstraint(
            "budget_comparison IS NULL OR (budget_paise IS NOT NULL AND "
            "(budget_comparison = 'up_to' OR "
            "(budget_comparison = 'under' AND total_paise < budget_paise)))",
            name="ck_orders_budget_comparison",
        ),
        CheckConstraint(
            "cardinality(simulation_offsets) = 4 AND array_lower(simulation_offsets, 1) = 1 "
            "AND array_position(simulation_offsets, NULL) IS NULL "
            "AND simulation_offsets[1] > 0 AND simulation_offsets[1] < simulation_offsets[2] "
            "AND simulation_offsets[2] < simulation_offsets[3] "
            "AND simulation_offsets[3] < simulation_offsets[4]",
            name="ck_orders_simulation_offsets",
        ),
        Index("ix_orders_user_placed", "user_id", "placed_at", "id"),
        Index(
            "ix_orders_due",
            "next_transition_at",
            "id",
            postgresql_where=text("next_transition_at IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    cart_id: Mapped[UUID] = mapped_column(ForeignKey("carts.id"))
    cart_version: Mapped[int] = mapped_column(BigInteger)
    confirmation_id: Mapped[UUID] = mapped_column(ForeignKey("order_confirmations.id"), unique=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    restaurant_name: Mapped[str] = mapped_column(String(150))
    delivery_address: Mapped[dict] = mapped_column(JSONB)
    subtotal_paise: Mapped[int] = mapped_column(BigInteger)
    delivery_paise: Mapped[int] = mapped_column(BigInteger)
    additional_paise: Mapped[int] = mapped_column(BigInteger)
    total_paise: Mapped[int] = mapped_column(BigInteger)
    budget_paise: Mapped[int | None] = mapped_column(BigInteger)
    budget_comparison: Mapped[str | None] = mapped_column(String(5))
    currency: Mapped[str] = mapped_column(String(3), server_default=text("'INR'"))
    eta_minutes: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(20))
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_transition_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    simulation_offsets: Mapped[list[int]] = mapped_column(ARRAY(Integer))


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        UniqueConstraint("order_id", "dish_id", name="uq_order_items_order_dish"),
        CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_order_items_quantity"),
        CheckConstraint("unit_price_paise >= 0", name="ck_order_items_unit_price"),
        CheckConstraint("prep_minutes > 0", name="ck_order_items_prep"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"))
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    name: Mapped[str] = mapped_column(String(150))
    quantity: Mapped[int] = mapped_column(SmallInteger)
    unit_price_paise: Mapped[int] = mapped_column(BigInteger)
    prep_minutes: Mapped[int] = mapped_column(SmallInteger)


class OrderEvent(Base):
    __tablename__ = "order_events"
    __table_args__ = (
        CheckConstraint(STATUS_CHECK, name="ck_order_events_status"),
        UniqueConstraint("order_id", "status", name="uq_order_events_order_status"),
        Index("ix_order_events_order_id", "order_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"))
    status: Mapped[str] = mapped_column(String(20))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
