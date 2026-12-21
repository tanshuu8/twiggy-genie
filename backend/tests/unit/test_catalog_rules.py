from datetime import time

import pytest

from app.services.catalog_rules import parse_hours


@pytest.mark.parametrize("source", [None, "", "24:00-02:00", "07:00-07:00", "9:00-23:00"])
def test_missing_or_malformed_opening_intervals(source: str | None) -> None:
    assert parse_hours(source) == (None, None)


def test_parse_overnight_interval() -> None:
    assert parse_hours("18:00-02:00") == (time(18), time(2))
