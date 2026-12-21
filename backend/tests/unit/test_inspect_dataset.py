import json
import stat
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest

from scripts.inspect_dataset import (
    FILES,
    RAW,
    WRAPPER,
    checks_pass,
    compare_csv,
    extract_files,
    inspect_dataset,
    read_archive,
    records,
)


def write_test_archive(path: Path, additions: tuple[tuple[str | ZipInfo, bytes], ...] = ()) -> None:
    # These bytes test ZIP handling in isolation. They never represent catalogue data.
    with ZipFile(path, "w") as archive:
        for name in sorted(FILES):
            archive.writestr(f"{WRAPPER}/{name}", name)
        for name, content in additions:
            archive.writestr(name, content)


def test_allows_the_official_layout_and_extracts_idempotently(tmp_path: Path) -> None:
    archive = tmp_path / "fixture.zip"
    write_test_archive(archive)
    source = read_archive(archive)
    target = tmp_path / "extracted"

    extract_files(source, target)
    extract_files(source, target)

    assert set(source) == FILES
    assert {item.name: item.read_bytes() for item in target.iterdir()} == source
    (target / "README.md").write_text("local edit", encoding="utf-8")
    with pytest.raises(ValueError, match="different files"):
        extract_files(source, target)
    assert (target / "README.md").read_text(encoding="utf-8") == "local edit"


@pytest.mark.parametrize("name", ["../README.md", "/README.md", "C:/README.md", "README.md"])
def test_rejects_unsafe_paths_and_duplicate_names(tmp_path: Path, name: str) -> None:
    archive = tmp_path / "fixture.zip"
    write_test_archive(archive, ((name, b"extra"),))

    with pytest.raises(ValueError, match="Unexpected or duplicate"):
        read_archive(archive)


def test_rejects_archive_symlink_in_place_of_an_expected_file(tmp_path: Path) -> None:
    archive = tmp_path / "fixture.zip"
    link = ZipInfo(f"{WRAPPER}/README.md")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with ZipFile(archive, "w") as output:
        for name in sorted(FILES - {"README.md"}):
            output.writestr(f"{WRAPPER}/{name}", name)
        output.writestr(link, "target")

    with pytest.raises(ValueError, match="regular files"):
        read_archive(archive)


def test_compare_csv_normalizes_types_and_detects_changes() -> None:
    rows = [{"id": "test-only", "enabled": True, "price": 123, "tags": ["a", "b"]}]
    matching = compare_csv(b"id,enabled,price,tags\ntest-only,True,123.0,a;b\n", rows)
    modified = compare_csv(b"id,enabled,price,tags\ntest-only,False,124,b;a\n", rows)

    assert matching["rows_with_value_differences"] == 0
    assert modified["rows_with_value_differences"] == 1
    assert modified["differences_by_field"] == {"enabled": 1, "price": 1, "tags": 1}


def test_json_duplicate_fields_are_rejected() -> None:
    with pytest.raises(ValueError, match="Duplicate JSON"):
        records(b'[{"id":"first","id":"second"}]', {"id": str}, "fixture")


def test_official_archive_when_available() -> None:
    archive = RAW / "twiggy_genie_v1.zip"
    if not archive.is_file():
        pytest.skip("Official ZIP is local and excluded from Git")
    files = read_archive(archive)
    report = inspect_dataset(files)

    assert checks_pass(report)
    assert report["counts"] == {"restaurants": 120, "dishes": 3000, "intents": 40}
    assert report["relationships"]["dishes_per_restaurant_distribution"] == {25: 120}
    assert report["cities"].total() == 120
    assert len(report["cities"]) == 6
    assert len(report["instruction_like_fields"]) == 8
    assert set(report["dishes"]["allergens"]) == {
        "dairy",
        "egg",
        "gluten",
        "peanut",
        "shellfish",
        "soy",
        "tree_nut",
    }
    for comparison in report["csv_consistency"].values():
        assert comparison["rows_with_value_differences"] == 0

    # Change a temporary copy of one source record, leaving the archive intact.
    dishes = json.loads(files["dishes.json"])
    dishes[0]["restaurant_id"] = "missing-test-ref"
    altered = inspect_dataset({**files, "dishes.json": json.dumps(dishes).encode("utf-8")})
    assert altered["relationships"]["invalid_restaurant_references"] == [dishes[0]["id"]]
    assert not checks_pass(altered)
