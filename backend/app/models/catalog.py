from datetime import time
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class Cuisine(Base):
    __tablename__ = "cuisines"

    name: Mapped[str] = mapped_column(String(32), primary_key=True)


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint(
            "city IN ('Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune')",
            name="ck_restaurants_city",
        ),
        CheckConstraint(
            "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180",
            name="ck_restaurants_coordinates",
        ),
        CheckConstraint("rating BETWEEN 0 AND 5", name="ck_restaurants_rating"),
        CheckConstraint("price_band BETWEEN 1 AND 4", name="ck_restaurants_price_band"),
        CheckConstraint(
            "(opens_at IS NULL AND closes_at IS NULL) OR "
            "(opens_at IS NOT NULL AND closes_at IS NOT NULL AND opens_at <> closes_at)",
            name="ck_restaurants_hours",
        ),
        Index("ix_restaurants_city_cuisine", "city", "cuisine"),
    )

    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    city: Mapped[str] = mapped_column(String(12))
    cuisine: Mapped[str] = mapped_column(ForeignKey("cuisines.name"), index=True)
    rating: Mapped[Decimal] = mapped_column(Numeric(3, 2))
    latitude: Mapped[float]
    longitude: Mapped[float]
    price_band: Mapped[int] = mapped_column(SmallInteger)
    source_is_open: Mapped[bool]
    opens_at: Mapped[time | None]
    closes_at: Mapped[time | None]
    policy_version: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    source: Mapped[str | None] = mapped_column(String(40))


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (
        CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name="ck_dishes_veg_type"),
        CheckConstraint("NOT jain_friendly OR veg_type = 'veg'", name="ck_dishes_jain"),
        CheckConstraint("spice_level BETWEEN 0 AND 5", name="ck_dishes_spice"),
        CheckConstraint("price_paise >= 0", name="ck_dishes_price"),
        CheckConstraint("prep_minutes > 0", name="ck_dishes_prep"),
        CheckConstraint("rating BETWEEN 0 AND 5", name="ck_dishes_rating"),
        Index("ix_dishes_restaurant_diet_price", "restaurant_id", "veg_type", "price_paise"),
        Index("ix_dishes_price", "price_paise"),
    )

    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    name: Mapped[str] = mapped_column(String(150))
    veg_type: Mapped[str] = mapped_column(String(8))
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int] = mapped_column(SmallInteger)
    price_paise: Mapped[int] = mapped_column(BigInteger)
    prep_minutes: Mapped[int] = mapped_column(SmallInteger)
    rating: Mapped[Decimal] = mapped_column(Numeric(3, 2))
    allergen_metadata_known: Mapped[bool] = mapped_column(server_default=false())
    is_available: Mapped[bool] = mapped_column(server_default=true())
    policy_version: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    source: Mapped[str | None] = mapped_column(String(40))


class DishAllergen(Base):
    __tablename__ = "dish_allergens"
    __table_args__ = (Index("ix_dish_allergens_allergen_dish", "allergen_id", "dish_id"),)

    dish_id: Mapped[str] = mapped_column(
        ForeignKey("dishes.id", ondelete="CASCADE"), primary_key=True
    )
    allergen_id: Mapped[int] = mapped_column(ForeignKey("allergens.id"), primary_key=True)
