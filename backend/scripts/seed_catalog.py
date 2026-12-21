"""Validate and import the local official archive without persisting its descriptions."""

import argparse
import asyncio
import json
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any
from zipfile import BadZipFile

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError
from sqlalchemy import Table, bindparam, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.identity import CATALOGUE_ALLERGENS, City, Cuisine
from app.database.session import create_engine
from app.models.catalog import Cuisine as CuisineRow
from app.models.catalog import Dish, DishAllergen, Restaurant
from app.models.identity import Allergen
from app.schemas.catalog import VegType
from app.services.catalog_rules import parse_hours
from scripts.inspect_dataset import RAW, checks_pass, inspect_dataset, read_archive

SOURCE = "twiggy_genie_v1"
IMPORT_LOCK = 60231271
type Values = dict[str, Any]
type Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
type Rating = Annotated[float, Field(ge=0, le=5, allow_inf_nan=False)]
type RestaurantId = Annotated[str, StringConstraints(pattern=r"^R[0-9]{3}$")]
type DishId = Annotated[str, StringConstraints(pattern=r"^D[0-9]{4}$")]


class SourceRestaurant(BaseModel):
    model_config = ConfigDict(strict=True)

    id: RestaurantId
    name: Label
    city: City
    cuisine: Cuisine
    rating: Rating
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lng: float = Field(ge=-180, le=180, allow_inf_nan=False)
    is_open: bool
    open_hours: str | None = None
    price_band: int = Field(ge=1, le=4)


class SourceDish(BaseModel):
    model_config = ConfigDict(strict=True)

    id: DishId
    restaurant_id: RestaurantId
    name: Label
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    price: int = Field(gt=0, le=10_000_000)
    prep_minutes: int = Field(gt=0, le=32767)
    rating: Rating
    allergens: list[str] | None


class ImportRejected(ValueError):
    pass


@dataclass(slots=True)
class Batch:
    restaurants: list[Values]
    dishes: list[Values]
    tags: dict[str, set[str]]


def exact_rating(value: float) -> Decimal:
    original = Decimal(str(value))
    rounded = original.quantize(Decimal(".01"))
    if rounded != original:
        raise ImportRejected("Catalogue ratings may have at most two decimal places.")
    return rounded


def prepare(restaurants: object, dishes: object) -> Batch:
    venues = TypeAdapter(list[SourceRestaurant]).validate_python(restaurants)
    items = TypeAdapter(list[SourceDish]).validate_python(dishes)
    ids = {row.id for row in venues}
    if len(ids) != len(venues) or len({row.id for row in items}) != len(items):
        raise ImportRejected("Duplicate source identifiers.")
    prepared_restaurants: list[Values] = []
    for venue in venues:
        opens, closes = parse_hours(venue.open_hours)
        prepared_restaurants.append(
            {
                **venue.model_dump(exclude={"lat", "lng", "is_open", "open_hours", "rating"}),
                "latitude": venue.lat,
                "longitude": venue.lng,
                "source_is_open": venue.is_open,
                "opens_at": opens,
                "closes_at": closes,
                "source": SOURCE,
                "rating": exact_rating(venue.rating),
            }
        )
    prepared_dishes: list[Values] = []
    tags: dict[str, set[str]] = {}
    for item in items:
        if item.restaurant_id not in ids:
            raise ImportRejected(f"Missing restaurant relationship for {item.id}.")
        names = set(item.allergens or ())
        if names - set(CATALOGUE_ALLERGENS):
            raise ImportRejected(f"Unrecognized allergen declarations for {item.id}.")
        if item.jain_friendly and item.veg_type != "veg":
            raise ImportRejected(f"Conflicting Jain classification for {item.id}.")
        if item.allergens is not None and (
            (item.veg_type == "egg" and "egg" not in names)
            or (item.veg_type == "veg" and "egg" in names)
        ):
            raise ImportRejected(f"Conflicting egg declaration for {item.id}.")
        prepared_dishes.append(
            {
                **item.model_dump(exclude={"price", "allergens", "rating"}),
                "price_paise": item.price * 100,
                "allergen_metadata_known": item.allergens is not None,
                "source": SOURCE,
                "rating": exact_rating(item.rating),
            }
        )
        tags[item.id] = names
    return Batch(prepared_restaurants, prepared_dishes, tags)


def official_batch(path: Path) -> Batch:
    files = read_archive(path)
    if not checks_pass(inspect_dataset(files)):
        raise ImportRejected("Official counts, keys, relationships, or JSON/CSV parity failed.")
    batch = prepare(json.loads(files["restaurants.json"]), json.loads(files["dishes.json"]))
    if Counter(row["city"] for row in batch.restaurants) != dict.fromkeys(
        ("Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"), 20
    ):
        raise ImportRejected("The archive must include 20 restaurants in each official city.")
    return batch


async def apply_rows(
    db: AsyncSession, table: Table, rows: list[Values], tags_changed: set[str]
) -> dict[str, int]:
    ids = [row["id"] for row in rows]
    existing = {
        row["id"]: row
        for row in (
            await db.execute(select(table).where(table.c.id.in_(ids)).with_for_update())
        ).mappings()
    }
    if any(row["source"] != SOURCE for row in existing.values()):
        raise ImportRejected("A source ID overlaps with an unrelated existing row.")
    counts = dict(inserted=0, updated=0, unchanged=0, rejected=0)
    added = []
    changed = []
    for row in rows:
        previous = existing.get(row["id"])
        if previous is None:
            counts["inserted"] += 1
            added.append(row)
        elif row["id"] in tags_changed or any(previous[key] != value for key, value in row.items()):
            counts["updated"] += 1
            changed.append(row)
        else:
            counts["unchanged"] += 1
    if added:
        await db.execute(insert(table), added)
    if changed:
        fields = changed[0].keys() - {"id"}
        await db.execute(
            update(table)
            .where(table.c.id == bindparam("match_id"))
            .values({key: bindparam(key) for key in sorted(fields)}),
            [{"match_id": row["id"], **{key: row[key] for key in fields}} for row in changed],
        )
    return counts


async def seed(db: AsyncSession, batch: Batch) -> dict[str, dict[str, int]]:
    async with db.begin():
        await db.execute(select(func.pg_advisory_xact_lock(IMPORT_LOCK)))
        allergen_ids = dict(
            (
                await db.execute(
                    select(Allergen.name, Allergen.id).where(Allergen.name.in_(CATALOGUE_ALLERGENS))
                )
            ).all()
        )
        if set(allergen_ids) != set(CATALOGUE_ALLERGENS):
            raise ImportRejected("Migrate the identity schema to install the canonical allergens.")
        cuisines = sorted({row["cuisine"] for row in batch.restaurants})
        if cuisines:
            await db.execute(
                insert(CuisineRow.__table__).on_conflict_do_nothing(),
                [{"name": name} for name in cuisines],
            )
        desired = {
            dish_id: {allergen_ids[name] for name in names} for dish_id, names in batch.tags.items()
        }
        current: dict[str, set[int]] = {}
        for dish_id, allergen_id in await db.execute(
            select(DishAllergen.dish_id, DishAllergen.allergen_id).where(
                DishAllergen.dish_id.in_(list(desired))
            )
        ):
            current.setdefault(dish_id, set()).add(allergen_id)
        changed = {
            dish_id for dish_id, ids in desired.items() if ids != current.get(dish_id, set())
        }
        counts = {
            "restaurants": await apply_rows(db, Restaurant.__table__, batch.restaurants, set()),
            "dishes": await apply_rows(db, Dish.__table__, batch.dishes, changed),
        }
        if changed:
            await db.execute(delete(DishAllergen).where(DishAllergen.dish_id.in_(changed)))
            associations = [
                {"dish_id": dish_id, "allergen_id": allergen_id}
                for dish_id in sorted(changed)
                for allergen_id in sorted(desired[dish_id])
            ]
            if associations:
                await db.execute(insert(DishAllergen.__table__), associations)
        return counts


async def import_archive(path: Path) -> dict[str, dict[str, int]]:
    batch = official_batch(path)
    settings = Settings()
    url = settings.database_url
    if url is None:
        raise ImportRejected("Configure PostgreSQL before importing the catalogue.")
    engine = create_engine(url, settings.probe_timeout_seconds)
    try:
        async with async_sessionmaker(engine)() as db:
            return await seed(db, batch)
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=RAW / "twiggy_genie_v1.zip")
    args = parser.parse_args()
    try:
        result = asyncio.run(import_archive(args.archive))
    except ValidationError as exc:
        issues = [
            {"field": ".".join(map(str, issue["loc"])), "type": issue["type"]}
            for issue in exc.errors(include_input=False, include_context=False)[:10]
        ]
        print(json.dumps({"status": "rejected", "rejected": exc.error_count(), "issues": issues}))
        return 1
    except ImportRejected as exc:
        print(json.dumps({"status": "rejected", "rejected": 1, "reason": str(exc)}))
        return 1
    except (BadZipFile, OSError, SQLAlchemyError, ValueError) as exc:
        print(json.dumps({"status": "rejected", "rejected": 1, "reason": type(exc).__name__}))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
