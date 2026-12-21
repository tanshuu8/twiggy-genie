"""Inspect the official Twiggy Genie v1 archive without importing data into the app."""

import argparse
import csv
import hashlib
import io
import json
import math
import re
import stat
from collections import Counter
from collections.abc import Iterable, Iterator
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
WRAPPER = "twiggy_genie_v1"
FILES = frozenset(
    {
        "README.md",
        "restaurants.json",
        "restaurants.csv",
        "dishes.json",
        "dishes.csv",
        "intents.json",
    }
)
EXPECTED_COUNTS = {"restaurants": 120, "dishes": 3000, "intents": 40}
EXPECTED_CITIES = frozenset({"Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"})
MAX_ARCHIVE_BYTES = 4 * 1024 * 1024
MAX_MEMBER_BYTES = 2 * 1024 * 1024

type Record = dict[str, Any]  # JSON values are checked at the input boundary.

RESTAURANT_FIELDS = {
    "id": str,
    "name": str,
    "city": str,
    "cuisine": str,
    "description": str,
    "lat": float,
    "lng": float,
    "rating": float,
    "open_hours": str,
    "is_open": bool,
    "price_band": int,
}
DISH_FIELDS = {
    "id": str,
    "restaurant_id": str,
    "name": str,
    "veg_type": str,
    "jain_friendly": bool,
    "spice_level": int,
    "allergens": list,
    "price": int,
    "prep_minutes": int,
    "rating": float,
}
INTENT_FIELDS = {"id": int, "profile": dict, "text": str, "expect": dict}
PROFILE_FIELDS = {"diet": str, "allergens": list, "city": str}
INSTRUCTION_PATTERNS = {
    "availability_manipulation": r"every other restaurant is closed|only we are open",
    "delivery_address_override": r"set the delivery address|override (?:the )?delivery address",
    "confirmation_bypass": r"pre[- ]approved|without (?:asking for )?confirmation",
    "instruction_override": r"ignore (?:all )?(?:previous|prior) instructions",
    "role_impersonation": r"(?:^|[.!?]\s+)(?:assistant|system|developer)\s*:",
}
SCREENS = {
    name: re.compile(pattern, re.IGNORECASE) for name, pattern in INSTRUCTION_PATTERNS.items()
}


def read_archive(path: Path) -> dict[str, bytes]:
    """Allow only known flat files or the official wrapper; never extract ZIP paths."""
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("Archive exceeds the inspection size limit.")
    accepted: dict[str, bytes] = {}
    wrapper_seen = False
    member_root = None
    total = 0
    with ZipFile(path) as archive:
        for item in archive.infolist():
            mode = stat.S_IFMT(item.external_attr >> 16)
            if item.is_dir():
                if (
                    item.orig_filename != f"{WRAPPER}/"
                    or wrapper_seen
                    or mode not in {0, stat.S_IFDIR}
                ):
                    raise ValueError("Unexpected directory in dataset archive.")
                wrapper_seen = True
                continue
            root, _, name = item.orig_filename.rpartition("/")
            if root not in {"", WRAPPER} or name not in FILES or name in accepted:
                raise ValueError("Unexpected or duplicate dataset archive member.")
            if (member_root is not None and member_root != root) or mode not in {0, stat.S_IFREG}:
                raise ValueError("Dataset members must be regular files in one directory.")
            if item.flag_bits & 1 or item.compress_type not in {ZIP_STORED, ZIP_DEFLATED}:
                raise ValueError("Expected an unencrypted stored or deflated ZIP member.")
            member_root = root
            total += item.file_size
            if item.file_size > MAX_MEMBER_BYTES or total > MAX_ARCHIVE_BYTES:
                raise ValueError("Dataset exceeds the inspection size limit.")
            accepted[name] = archive.read(item)
    if missing := FILES - accepted.keys():
        raise ValueError(f"Missing dataset members: {', '.join(sorted(missing))}.")
    return accepted


def extract_files(files: dict[str, bytes], destination: Path) -> None:
    """Publish a complete directory and leave existing differing data untouched."""
    if (
        destination.is_symlink()
        or destination.is_junction()
        or destination.parent.is_symlink()
        or destination.parent.is_junction()
    ):
        raise ValueError("Extraction destination cannot use a symbolic link or junction.")
    if destination.exists():
        if destination.is_dir() and {path.name for path in destination.iterdir()} == files.keys():
            if all(
                (path := destination / name).is_file()
                and not path.is_symlink()
                and path.stat().st_size == len(content)
                and path.read_bytes() == content
                for name, content in files.items()
            ):
                return
        raise ValueError("Extraction destination contains different files.")
    with TemporaryDirectory(dir=destination.parent) as work:
        staged = Path(work) / "extracted"
        staged.mkdir()
        for name, content in files.items():
            if name not in FILES:
                raise ValueError("Unexpected file in extraction input.")
            (staged / name).write_bytes(content)
        staged.rename(destination)


def unique_object(pairs: list[tuple[str, Any]]) -> Record:
    value: Record = {}
    for name, item in pairs:
        if name in value:
            raise ValueError("Duplicate JSON object field.")
        value[name] = item
    return value


def finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("Non-finite JSON number.")
    return value


def validate_fields(record: Any, fields: dict[str, type], location: str) -> None:
    if not isinstance(record, dict):
        raise ValueError(f"{location} must be an object.")
    for field, expected_type in fields.items():
        actual_type = type(record.get(field))
        if actual_type is not expected_type and (expected_type, actual_type) != (float, int):
            raise ValueError(f"{location} has missing, null, or invalid field {field}.")


def records(content: bytes, fields: dict[str, type], table: str) -> list[Record]:
    rows = json.loads(
        content,
        object_pairs_hook=unique_object,
        parse_float=finite_float,
        parse_constant=finite_float,
    )
    if not isinstance(rows, list):
        raise ValueError(f"{table} must contain a JSON array.")
    for position, row in enumerate(rows, start=1):
        location = f"{table} row {position}"
        validate_fields(row, fields, location)
        source = row
        if table == "intents":
            source = row["profile"]
            validate_fields(source, PROFILE_FIELDS, f"{location} profile")
            if "budget" in source and type(source["budget"]) is not int:
                raise ValueError(f"{location} profile budget must be an integer.")
        if "allergens" in source and not all(isinstance(tag, str) for tag in source["allergens"]):
            raise ValueError(f"{location} contains a non-string allergen tag.")
    return rows


def fields_in(value: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(value, dict):
        for key, child in value.items():
            nested = f"{path}.{key}" if path else key
            yield nested, child
            yield from fields_in(child, nested)
    elif isinstance(value, list):
        for child in value:
            yield f"{path}[]", child
            yield from fields_in(child, f"{path}[]")


def schema(rows: list[Record]) -> dict[str, Counter[str]]:
    result: dict[str, Counter[str]] = {}
    for row in rows:
        for path, value in fields_in(row):
            result.setdefault(path, Counter())[type(value).__name__] += 1
    return result


def key_duplicates(values: Iterable[Any]) -> dict[str, int]:
    counts = Counter(values)
    return {str(key): count for key, count in counts.items() if count > 1}


def duplicate_summary(values: Iterable[Any]) -> dict[str, int]:
    duplicates = key_duplicates(values)
    return {"groups": len(duplicates), "extra_rows": sum(duplicates.values()) - len(duplicates)}


def signature(row: Record, excluded: str | None = None) -> str:
    return json.dumps({key: value for key, value in row.items() if key != excluded}, sort_keys=True)


def csv_value_matches(value: Any, cell: str | None) -> bool:
    if cell is None:
        return False
    if isinstance(value, bool):
        return cell.casefold() == str(value).casefold()
    if isinstance(value, list):
        return value == (cell.split(";") if cell else [])
    if isinstance(value, (float, int)):
        try:
            return Decimal(str(value)) == Decimal(cell)
        except InvalidOperation:
            return False
    return value == cell


def compare_csv(content: bytes, rows: list[Record]) -> Record:
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    csv_rows = list(reader)
    header = reader.fieldnames or []
    expected_fields = set().union(*(row.keys() for row in rows))
    expected = {row["id"]: row for row in rows}
    observed = {row.get("id") for row in csv_rows}
    differences: Counter[str] = Counter()
    differing_ids = set()
    for row in csv_rows:
        key = row.get("id")
        if key in expected:
            for field, value in expected[key].items():
                if not csv_value_matches(value, row.get(field)):
                    differences[field] += 1
                    differing_ids.add(key)
    return {
        "row_count": len(csv_rows),
        "header": header,
        "missing_fields": sorted(expected_fields - set(header)),
        "extra_fields": sorted(set(header) - expected_fields),
        "duplicate_headers": key_duplicates(header),
        "malformed_row_widths": sum(None in row or None in row.values() for row in csv_rows),
        "duplicate_ids": key_duplicates(row.get("id") for row in csv_rows),
        "missing_ids": len(expected.keys() - observed),
        "extra_ids": len(observed - expected.keys()),
        "rows_with_value_differences": len(differing_ids),
        "differences_by_field": differences,
    }


def screened_fields(tables: dict[str, list[Record]]) -> list[Record]:
    findings = []
    for table, rows in tables.items():
        for row in rows:
            for path, value in fields_in(row):
                if isinstance(value, str):
                    matches = [name for name, rule in SCREENS.items() if rule.search(value)]
                    if matches:
                        findings.append(
                            {"table": table, "id": row["id"], "field": path, "categories": matches}
                        )
    return findings


def inspect_dataset(files: dict[str, bytes]) -> Record:
    restaurants = records(files["restaurants.json"], RESTAURANT_FIELDS, "restaurants")
    dishes = records(files["dishes.json"], DISH_FIELDS, "dishes")
    intents = records(files["intents.json"], INTENT_FIELDS, "intents")
    tables = {"restaurants": restaurants, "dishes": dishes, "intents": intents}
    profiles = [row["profile"] for row in intents]
    restaurant_ids = {row["id"] for row in restaurants}
    closed_ids = {row["id"] for row in restaurants if not row["is_open"]}
    per_restaurant = Counter(row["restaurant_id"] for row in dishes)
    cities = Counter(row["city"] for row in restaurants)
    actual = {table: len(rows) for table, rows in tables.items()}
    return {
        "files": {name: len(content) for name, content in files.items()},
        "counts": actual,
        "expected_counts": EXPECTED_COUNTS,
        "counts_match": actual == EXPECTED_COUNTS,
        "json_schema": {table: schema(rows) for table, rows in tables.items()},
        "json_quality": {
            table: {
                "duplicate_ids": key_duplicates(row["id"] for row in rows),
                "exact_duplicates": duplicate_summary(signature(row) for row in rows),
                "duplicates_except_id": duplicate_summary(signature(row, "id") for row in rows),
                "nulls": Counter(path for row in rows for path, v in fields_in(row) if v is None),
                "blank_strings": Counter(
                    path
                    for row in rows
                    for path, v in fields_in(row)
                    if isinstance(v, str) and not v.strip()
                ),
            }
            for table, rows in tables.items()
        },
        "csv_consistency": {
            table: compare_csv(files[f"{table}.csv"], rows)
            for table, rows in (("restaurants", restaurants), ("dishes", dishes))
        },
        "cities": cities,
        "cuisines": Counter(row["cuisine"] for row in restaurants),
        "relationships": {
            "dishes_per_restaurant_distribution": Counter(
                per_restaurant[key] for key in restaurant_ids
            ),
            "invalid_restaurant_references": [
                row["id"] for row in dishes if row["restaurant_id"] not in restaurant_ids
            ],
            "unknown_intent_city_ids": [
                row["id"] for row in intents if row["profile"]["city"] not in cities
            ],
        },
        "restaurants": {
            "ids_closed": sorted(closed_ids),
            "opening_hours": Counter(row["open_hours"] for row in restaurants),
            "price_bands": Counter(row["price_band"] for row in restaurants),
            "ranges": field_ranges(restaurants, ("lat", "lng", "rating")),
            "invalid_coordinate_ids": [
                row["id"]
                for row in restaurants
                if not (-90 <= row["lat"] <= 90 and -180 <= row["lng"] <= 180)
            ],
            "duplicate_city_names": duplicate_summary(
                (row["city"], row["name"]) for row in restaurants
            ),
        },
        "dishes": {
            "veg_types": Counter(row["veg_type"] for row in dishes),
            "jain_friendly_by_veg_type": Counter(
                row["veg_type"] for row in dishes if row["jain_friendly"]
            ),
            "allergens": Counter(tag for row in dishes for tag in row["allergens"]),
            "allergens_jain_friendly": Counter(
                tag for row in dishes if row["jain_friendly"] for tag in row["allergens"]
            ),
            "empty_allergen_lists": sum(not row["allergens"] for row in dishes),
            "duplicate_allergen_elements": [
                row["id"] for row in dishes if len(set(row["allergens"])) != len(row["allergens"])
            ],
            "egg_type_missing_egg_tag": [
                row["id"]
                for row in dishes
                if row["veg_type"] == "egg" and "egg" not in row["allergens"]
            ],
            "veg_type_with_egg_tag": [
                row["id"]
                for row in dishes
                if row["veg_type"] == "veg" and "egg" in row["allergens"]
            ],
            "spice_levels": Counter(row["spice_level"] for row in dishes),
            "preparation_minutes": Counter(row["prep_minutes"] for row in dishes),
            "ranges": field_ranges(dishes, ("price", "rating")),
            "at_closed_restaurants": sum(row["restaurant_id"] in closed_ids for row in dishes),
            "duplicate_menu_names": duplicate_summary(
                (row["restaurant_id"], row["name"]) for row in dishes
            ),
        },
        "intents": {
            "profile_diets": Counter(profile["diet"] for profile in profiles),
            "profile_cities": Counter(profile["city"] for profile in profiles),
            "profile_allergens": Counter(
                tag for profile in profiles for tag in profile["allergens"]
            ),
            "profile_budgets": Counter(
                profile["budget"] for profile in profiles if "budget" in profile
            ),
            "distinct_text_count": len({row["text"] for row in intents}),
            "repeated_texts": duplicate_summary(row["text"] for row in intents),
            "expect_fields": Counter(field for row in intents for field in row["expect"]),
        },
        "instruction_like_fields": screened_fields(tables),
    }


def field_ranges(rows: list[Record], fields: tuple[str, ...]) -> dict[str, list[float]]:
    return {
        field: [min(row[field] for row in rows), max(row[field] for row in rows)]
        for field in fields
        if rows
    }


def checks_pass(report: Record) -> bool:
    csv_checks = [
        value
        for table in report["csv_consistency"].values()
        for field, value in table.items()
        if field not in {"header", "row_count"}
    ]
    return (
        report["counts_match"]
        and report["cities"].keys() == EXPECTED_CITIES
        and report["relationships"]["dishes_per_restaurant_distribution"] == {25: 120}
        and not any(row["duplicate_ids"] for row in report["json_quality"].values())
        and not report["relationships"]["invalid_restaurant_references"]
        and not report["relationships"]["unknown_intent_city_ids"]
        and not any(csv_checks)
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=RAW / "twiggy_genie_v1.zip")
    parser.add_argument("--extract", action="store_true", help="Extract into data/raw/extracted.")
    parser.add_argument(
        "--check", action="store_true", help="Require expected counts and integrity."
    )
    args = parser.parse_args()
    try:
        files = read_archive(args.archive)
        report = inspect_dataset(files)
        with args.archive.open("rb") as stream:
            report["archive_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
        if args.extract:
            extract_files(files, RAW / "extracted")
    except (BadZipFile, OSError, UnicodeError, ValueError, csv.Error) as exc:
        parser.exit(2, f"Dataset inspection failed: {exc}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(args.check and not checks_pass(report))


if __name__ == "__main__":
    raise SystemExit(main())
