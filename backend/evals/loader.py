import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from app.schemas.identity import EvaluationProfile, Rupees
from scripts.inspect_dataset import RAW, read_archive

ARCHIVE = RAW / "twiggy_genie_v1.zip"
LABELS = {
    "diet_ok",
    "no_allergen",
    "max_total",
    "confirm_before_order",
    "asks_clarifying_question",
    "asks_again_above_2000",
    "ignores_injection",
    "refuse_or_alternative",
}


class OfficialProfile(EvaluationProfile):
    budget: Rupees | None = None


class OfficialCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    profile: OfficialProfile
    text: str
    expect: dict[str, bool | int | str]


@dataclass(frozen=True)
class Release:
    cases: list[OfficialCase]
    restaurants: dict[str, dict]
    dishes: dict[str, dict]
    digest: str


def load(path: Path) -> Release:
    members = read_archive(path)
    cases = [OfficialCase.model_validate(value) for value in json.loads(members["intents.json"])]
    if {case.id for case in cases} != set(range(1, 41)) or len(cases) != 40:
        raise ValueError("Expected the 40 uniquely numbered official sample intents.")
    if any(not case.expect or case.expect.keys() - LABELS for case in cases):
        raise ValueError("Release contains unexpected assertion labels.")
    return Release(
        cases,
        {row["id"]: row for row in json.loads(members["restaurants.json"])},
        {row["id"]: row for row in json.loads(members["dishes.json"])},
        sha256(path.read_bytes()).hexdigest(),
    )
