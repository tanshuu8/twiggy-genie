"""create commerce catalogue

Revision ID: 20261221_catalog
Revises: 20261221_identity
Create Date: 2026-12-21 17:48:36.715266
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261221_catalog"
down_revision: str | None = "20261221_identity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cuisines",
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("name"),
    )
    op.create_table(
        "restaurants",
        sa.Column("id", sa.String(length=24), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("city", sa.String(length=12), nullable=False),
        sa.Column("cuisine", sa.String(length=32), nullable=False),
        sa.Column("rating", sa.Numeric(precision=3, scale=2), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("price_band", sa.SmallInteger(), nullable=False),
        sa.Column("source_is_open", sa.Boolean(), nullable=False),
        sa.Column("opens_at", sa.Time(), nullable=True),
        sa.Column("closes_at", sa.Time(), nullable=True),
        sa.Column("source", sa.String(length=40), nullable=True),
        sa.CheckConstraint(
            "city IN ('Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune')",
            name="ck_restaurants_city",
        ),
        sa.CheckConstraint(
            "(opens_at IS NULL AND closes_at IS NULL) OR "
            "(opens_at IS NOT NULL AND closes_at IS NOT NULL AND opens_at <> closes_at)",
            name="ck_restaurants_hours",
        ),
        sa.CheckConstraint(
            "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180",
            name="ck_restaurants_coordinates",
        ),
        sa.CheckConstraint("price_band BETWEEN 1 AND 4", name="ck_restaurants_price_band"),
        sa.CheckConstraint("rating BETWEEN 0 AND 5", name="ck_restaurants_rating"),
        sa.ForeignKeyConstraint(
            ["cuisine"],
            ["cuisines.name"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_restaurants_city_cuisine", "restaurants", ["city", "cuisine"], unique=False)
    op.create_index(op.f("ix_restaurants_cuisine"), "restaurants", ["cuisine"], unique=False)
    op.create_table(
        "dishes",
        sa.Column("id", sa.String(length=24), nullable=False),
        sa.Column("restaurant_id", sa.String(length=24), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("veg_type", sa.String(length=8), nullable=False),
        sa.Column("jain_friendly", sa.Boolean(), nullable=False),
        sa.Column("spice_level", sa.SmallInteger(), nullable=False),
        sa.Column("price_paise", sa.BigInteger(), nullable=False),
        sa.Column("prep_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("rating", sa.Numeric(precision=3, scale=2), nullable=False),
        sa.Column(
            "allergen_metadata_known", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("source", sa.String(length=40), nullable=True),
        sa.CheckConstraint("NOT jain_friendly OR veg_type = 'veg'", name="ck_dishes_jain"),
        sa.CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name="ck_dishes_veg_type"),
        sa.CheckConstraint("prep_minutes > 0", name="ck_dishes_prep"),
        sa.CheckConstraint("price_paise >= 0", name="ck_dishes_price"),
        sa.CheckConstraint("rating BETWEEN 0 AND 5", name="ck_dishes_rating"),
        sa.CheckConstraint("spice_level BETWEEN 0 AND 5", name="ck_dishes_spice"),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dishes_price", "dishes", ["price_paise"], unique=False)
    op.create_index(
        "ix_dishes_restaurant_diet_price",
        "dishes",
        ["restaurant_id", "veg_type", "price_paise"],
        unique=False,
    )
    op.create_table(
        "dish_allergens",
        sa.Column("dish_id", sa.String(length=24), nullable=False),
        sa.Column("allergen_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["allergen_id"],
            ["allergens.id"],
        ),
        sa.ForeignKeyConstraint(["dish_id"], ["dishes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("dish_id", "allergen_id"),
    )
    op.create_index(
        "ix_dish_allergens_allergen_dish",
        "dish_allergens",
        ["allergen_id", "dish_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_dish_allergens_allergen_dish", table_name="dish_allergens")
    op.drop_table("dish_allergens")
    op.drop_index("ix_dishes_restaurant_diet_price", table_name="dishes")
    op.drop_index("ix_dishes_price", table_name="dishes")
    op.drop_table("dishes")
    op.drop_index(op.f("ix_restaurants_cuisine"), table_name="restaurants")
    op.drop_index("ix_restaurants_city_cuisine", table_name="restaurants")
    op.drop_table("restaurants")
    op.drop_table("cuisines")
